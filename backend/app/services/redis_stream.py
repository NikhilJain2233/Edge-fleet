
import json
import logging

from app.core.connections import redis_client
from app.models.telemetry import TelemetryModel

logger = logging.getLogger(__name__)

TELEMETRY_STREAM = "edgefleet:telemetry"


async def publish_telemetry(
    device_id: str,
    telemetry: TelemetryModel,
) -> str:
    """
    Publish validated telemetry to Redis Streams.
    """

    event = {
        "device_id": device_id,
        "distance": str(telemetry.distance),
        "unit": telemetry.unit,
    }

    message_id = await redis_client.xadd(
        TELEMETRY_STREAM,
        event,
    )

    logger.info(
        "Telemetry published to Redis | ID: %s | Device: %s",
        message_id,
        device_id,
    )

    return message_id
