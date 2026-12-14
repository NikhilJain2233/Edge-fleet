
import asyncio
import json
import logging

import aiomqtt
from pydantic import ValidationError
from app.services.redis_stream import publish_telemetry
from app.models.telementary import TelemetryModel

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)

MQTT_HOST = "localhost"
MQTT_PORT = 1883

MQTT_TOPIC = "edgefleet/devices/+/telemetry"


async def start_mqtt_subscriber() -> None:
    logger.info("Connecting to MQTT broker")

    try:
        async with aiomqtt.Client(
            hostname=MQTT_HOST,
            port=MQTT_PORT,
        ) as client:
            logger.info("Connected to Mosquitto!")

            await client.subscribe(MQTT_TOPIC)
            logger.info("Subscribed to topic: %s", MQTT_TOPIC)

            async for message in client.messages:
                topic = str(message.topic)

                try:
                    # Extract device ID from MQTT topic
                    topic_parts = topic.split("/")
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
                    IndexError,
                ) as error:
                    logger.warning(
                        "Invalid telemetry message | Topic: %s | Error: %s",
                        topic,
                        error,
                    )

    except aiomqtt.MqttError as error:
        logger.error("MQTT connection error: %s", error)


if __name__ == "__main__":
    asyncio.set_event_loop_policy(
        asyncio.WindowsSelectorEventLoopPolicy()
    )

    asyncio.run(start_mqtt_subscriber())
