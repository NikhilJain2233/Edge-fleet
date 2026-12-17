import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.connections import database_engine, redis_client
from app.api.routes import router as api_router
from app.api.auth_routes import router as auth_router
from app.api.command_routes import configure_gateway, router as command_router
from app.api.device_routes import router as device_router
from app.models.base import Base
from app.models.command import BulkOperation, CommandEvent, DeviceCommand
from app.models.device import Device
from app.models.device_assignment import DeviceAssignment
from app.models.operator import Operator
from app.models.telemetry_reading import TelemetryReading
from app.core.security import hash_secret
from app.services.command_processor import handle_mqtt_message
from app.services.command_timeout_worker import run_command_timeout_worker
from app.services.mqtt_control import DynamicSecurityManager, MqttGateway
from app.services.telemetry_worker import run_telemetry_worker


logger = logging.getLogger("edgefleet")

if (
    sys.platform == "win32"
    and sys.version_info < (3, 16)
    and hasattr(asyncio, "WindowsSelectorEventLoopPolicy")
):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


async def _check_redis() -> None:
    await asyncio.wait_for(redis_client.ping(), timeout=3)


async def _check_postgres() -> None:
    async def check() -> None:
        async with database_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    await asyncio.wait_for(check(), timeout=3)


async def _initialize_database() -> None:
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def _bootstrap_admin() -> None:
    if not settings.BOOTSTRAP_ADMIN_USERNAME and not settings.BOOTSTRAP_ADMIN_PASSWORD:
        return
    if not settings.BOOTSTRAP_ADMIN_USERNAME or len(settings.BOOTSTRAP_ADMIN_PASSWORD) < 12:
        raise RuntimeError(
            "Set both BOOTSTRAP_ADMIN_USERNAME and a 12+ character BOOTSTRAP_ADMIN_PASSWORD"
        )
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(database_engine) as session:
        existing = await session.scalar(
            select(Operator).where(
                Operator.username == settings.BOOTSTRAP_ADMIN_USERNAME
            )
        )
        if existing is None:
            session.add(
                Operator(
                    username=settings.BOOTSTRAP_ADMIN_USERNAME,
                    password_hash=hash_secret(settings.BOOTSTRAP_ADMIN_PASSWORD),
                    role="Admin",
                )
            )
            await session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker_task = None
    command_timeout_task = None
    mqtt_gateway_task = None
    worker_stop_event = asyncio.Event()
    try:
        logger.info("Starting EdgeFleet backend")

        try:
            await _check_redis()
        except Exception as exc:
            raise RuntimeError("Redis connection check failed") from exc

        logger.info("Redis connected successfully")

        try:
            await _check_postgres()
        except Exception as exc:
            raise RuntimeError("PostgreSQL connection check failed") from exc

        logger.info("PostgreSQL connected successfully")
        await _initialize_database()
        await _bootstrap_admin()
        security_manager = DynamicSecurityManager()
        await security_manager.ensure_backend_access()
        mqtt_gateway = MqttGateway(handle_mqtt_message)
        configure_gateway(mqtt_gateway)
        worker_task = asyncio.create_task(
            run_telemetry_worker(worker_stop_event),
            name="edgefleet-telemetry-worker",
        )
        command_timeout_task = asyncio.create_task(
            run_command_timeout_worker(worker_stop_event),
            name="edgefleet-command-timeout-worker",
        )
        mqtt_gateway_task = asyncio.create_task(
            mqtt_gateway.run(worker_stop_event),
            name="edgefleet-mqtt-command-gateway",
        )
        yield
    finally:
        logger.info("Shutting down EdgeFleet backend")
        worker_stop_event.set()
        if mqtt_gateway_task is not None:
            await mqtt_gateway_task
        if command_timeout_task is not None:
            await command_timeout_task
        if worker_task is not None:
            await worker_task
        await redis_client.aclose()
        await database_engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)
app.include_router(auth_router)
app.include_router(api_router)
app.include_router(device_router)
app.include_router(command_router)


@app.get("/")
async def root():
    return {"app": settings.APP_NAME, "version": settings.APP_VERSION}


@app.get("/health")
async def health():
    redis_healthy = False
    postgres_healthy = False

    try:
        await _check_redis()
        redis_healthy = True
    except Exception:
        logger.warning("Redis health check failed")

    try:
        await _check_postgres()
        postgres_healthy = True
    except Exception:
        logger.warning("PostgreSQL health check failed")

    status = "ok" if redis_healthy and postgres_healthy else "degraded"
    payload = {
        "status": status,
        "redis": "ok" if redis_healthy else "unavailable",
        "postgres": "ok" if postgres_healthy else "unavailable",
    }
    return JSONResponse(
        status_code=200 if status == "ok" else 503,
        content=payload,
    )