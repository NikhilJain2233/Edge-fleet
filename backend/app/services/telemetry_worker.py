import asyncio
import logging
import os
import socket
import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from redis.exceptions import ResponseError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.connections import database_engine, redis_client
from app.models.telemetry import TelemetryModel
from app.models.telemetry_reading import TelemetryReading


logger = logging.getLogger(__name__)

TELEMETRY_STREAM = "edgefleet:telemetry"
CONSUMER_GROUP = "edgefleet-workers"
READ_COUNT = 10
READ_BLOCK_MS = 1000
CLAIM_IDLE_MS = 5000


def _recorded_at(stream_id: str, fields: dict[str, Any]) -> datetime:
    value = fields.get("recorded_at")
    if value is not None:
        if not isinstance(value, str):
            raise ValueError("recorded_at must be an ISO-8601 string")
        try:
            recorded_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("recorded_at must be a valid ISO-8601 timestamp") from exc
        if recorded_at.tzinfo is None:
            recorded_at = recorded_at.replace(tzinfo=timezone.utc)
        return recorded_at

    try:
        timestamp_ms = int(stream_id.split("-", maxsplit=1)[0])
        return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("stream ID does not contain a valid timestamp") from exc


def _to_telemetry_reading(
    stream_id: str,
    fields: dict[str, Any],
) -> TelemetryReading:
    device_id = fields.get("device_id")
    if not isinstance(device_id, str) or not device_id.strip():
        raise ValueError("device_id must be a non-empty string")

    telemetry = TelemetryModel.model_validate(
        {
            "distance": fields.get("distance"),
            "unit": fields.get("unit"),
        }
    )
    return TelemetryReading(
        device_id=device_id,
        distance=telemetry.distance,
        unit=telemetry.unit,
        recorded_at=_recorded_at(stream_id, fields),
    )


async def process_telemetry_message(
    message_id: str,
    fields: dict[str, Any],
) -> bool:
    try:
        reading = _to_telemetry_reading(message_id, fields)
    except (ValidationError, TypeError, ValueError) as exc:
        logger.warning(
            "Malformed telemetry remains pending | ID: %s | Error: %s",
            message_id,
            exc,
        )
        return False

    device_id = reading.device_id
    try:
        async with AsyncSession(database_engine) as session:
            async with session.begin():
                session.add(reading)
    except Exception:
        logger.exception("Telemetry database write failed | ID: %s", message_id)
        return False

    try:
        await redis_client.xack(TELEMETRY_STREAM, CONSUMER_GROUP, message_id)
    except Exception:
        logger.exception("Telemetry acknowledgement failed | ID: %s", message_id)
        return False

    logger.info(
        "Telemetry persisted and acknowledged | ID: %s | Device: %s",
        message_id,
        device_id,
    )
    return True


async def _ensure_consumer_group() -> None:
    try:
        await redis_client.xgroup_create(
            TELEMETRY_STREAM,
            CONSUMER_GROUP,
            id="0-0",
            mkstream=True,
        )
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def _process_entries(entries: list[tuple[str, dict[str, Any]]]) -> None:
    for message_id, fields in entries:
        await process_telemetry_message(message_id, fields)


async def run_telemetry_worker(stop_event: asyncio.Event) -> None:
    consumer_name = (
        f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    )

    while not stop_event.is_set():
        try:
            await _ensure_consumer_group()
            break
        except Exception:
            logger.exception("Unable to initialize Redis telemetry consumer group")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=1)
            except asyncio.TimeoutError:
                continue
            return

    while not stop_event.is_set():
        try:
            _, claimed_entries, _ = await redis_client.xautoclaim(
                TELEMETRY_STREAM,
                CONSUMER_GROUP,
                consumer_name,
                min_idle_time=CLAIM_IDLE_MS,
                start_id="0-0",
                count=READ_COUNT,
            )
            await _process_entries(claimed_entries)

            response = await redis_client.xreadgroup(
                CONSUMER_GROUP,
                consumer_name,
                {TELEMETRY_STREAM: ">"},
                count=READ_COUNT,
                block=READ_BLOCK_MS,
            )
            for _, entries in response:
                await _process_entries(entries)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Redis telemetry consumer iteration failed")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=1)
            except asyncio.TimeoutError:
                continue
