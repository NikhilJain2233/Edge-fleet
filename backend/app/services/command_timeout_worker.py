import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.core.connections import database_engine
from app.models.command import DeviceCommand
from app.models.device import Device


logger = logging.getLogger(__name__)
SessionFactory = async_sessionmaker(database_engine, expire_on_commit=False)


async def expire_commands(now: datetime | None = None) -> int:
    current_time = now or datetime.now(timezone.utc)
    async with SessionFactory() as session:
        async with session.begin():
            result = await session.execute(
                update(DeviceCommand)
                .where(
                    DeviceCommand.status.in_(("PUBLISHED", "RECEIVED", "EXECUTING")),
                    DeviceCommand.expires_at <= current_time,
                )
                .values(
                    status="TIMEOUT",
                    completed_at=current_time,
                    failure_reason="ACK_TIMEOUT",
                )
            )
            expired_count = result.rowcount or 0
            offline_before = current_time - timedelta(
                seconds=settings.DEVICE_OFFLINE_THRESHOLD_SECONDS
            )
            await session.execute(
                update(Device)
                .where(
                    Device.status == "ACTIVE",
                    Device.last_seen.is_not(None),
                    Device.last_seen < offline_before,
                )
                .values(wifi_status="disconnected")
            )
    if expired_count:
        logger.info("Expired pending commands | count=%s", expired_count)
    return expired_count


async def run_command_timeout_worker(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await expire_commands()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Command timeout worker iteration failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=1)
        except asyncio.TimeoutError:
            continue
