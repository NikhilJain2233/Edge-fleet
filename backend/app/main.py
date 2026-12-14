import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.connections import database_engine, redis_client


logger = logging.getLogger("edgefleet")


async def _check_redis() -> None:
    await asyncio.wait_for(redis_client.ping(), timeout=3)


async def _check_postgres() -> None:
    async def check() -> None:
        async with database_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    await asyncio.wait_for(check(), timeout=3)


@asynccontextmanager
async def lifespan(app: FastAPI):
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
        yield
    finally:
        logger.info("Shutting down EdgeFleet backend")
        await redis_client.aclose()
        await database_engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)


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