
import asyncio
import json
import logging
import ssl

import aiomqtt
from pydantic import ValidationError
from app.core.config import settings
from app.services.redis_stream import publish_telemetry
from app.models.telemetry import TelemetryModel

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)

MQTT_TOPIC = "edgefleet/devices/+/telemetry"


async def start_mqtt_subscriber() -> None:
    logger.info("Connecting to MQTT broker")

    try:
        async with aiomqtt.Client(
            hostname=settings.MQTT_HOST,
            port=settings.MQTT_PORT,
            username=settings.MQTT_BACKEND_USERNAME or None,
            password=settings.MQTT_BACKEND_PASSWORD or None,
            tls_context=(
                ssl.create_default_context(cafile=settings.MQTT_CA_FILE or None)
                if settings.MQTT_TLS
                else None
            ),
        ) as client:
            logger.info("Connected to Mosquitto!")

            await client.subscribe(MQTT_TOPIC)
            logger.info("Subscribed to topic: %s", MQTT_TOPIC)

            async for message in client.messages:
                topic = str(message.topic)

                try:
                    # Extract device ID from MQTT topic
                    topic_parts = topic.split("/")
                    if (
                        len(topic_parts) != 4
                        or topic_parts[0] != "edgefleet"
                        or topic_parts[1] != "devices"
                        or topic_parts[3] != "telemetry"
                        or not topic_parts[2]
                    ):
                        raise ValueError("Unexpected telemetry topic")

                    device_id = topic_parts[2]

                    # Decode MQTT payload
                    payload = message.payload.decode("utf-8")

                    # Convert JSON string into Python dictionary
                    data = json.loads(payload)

                    # Validate using Pydantic
                    telemetry = TelemetryModel.model_validate(data)

                    logger.info("Valid telemetry received")
                    logger.info("Device ID: %s", device_id)
                    logger.info("Distance: %s", telemetry.distance)
                    logger.info("Unit: %s", telemetry.unit)

                    # Publish validated telemetry to Redis Stream
                    message_id = await publish_telemetry(
                        device_id=device_id,
                        telemetry=telemetry,
                    )

                    logger.info("Redis Stream message ID: %s", message_id)

                except (
                    json.JSONDecodeError,
                    UnicodeDecodeError,
                    ValidationError,
                    ValueError,
                ) as error:
                    logger.warning(
                        "Invalid telemetry message | Topic: %s | Error: %s",
                        topic,
                        error,
                    )
                except Exception as error:
                    logger.error(
                        "Unable to publish telemetry | Topic: %s | Error: %s",
                        topic,
                        error,
                    )

    except aiomqtt.MqttError as error:
        logger.error("MQTT connection error: %s", error)


if __name__ == "__main__":
    if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
        asyncio.set_event_loop_policy(
            asyncio.WindowsSelectorEventLoopPolicy()
        )

    asyncio.run(start_mqtt_subscriber())
