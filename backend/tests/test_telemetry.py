import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from app.models.telemetry import TelemetryModel
from app.services.redis_stream import publish_telemetry


def test_valid_telemetry_is_accepted():
    telemetry = TelemetryModel.model_validate(
        {"distance": 12.5, "unit": "cm"}
    )

    assert telemetry.distance == 12.5
    assert telemetry.unit == "cm"


@pytest.mark.parametrize(
    "payload",
    [
        {"distance": 0, "unit": "cm"},
        {"distance": -1, "unit": "cm"},
        {"distance": "not-a-number", "unit": "cm"},
        {"distance": 12.5},
    ],
)
def test_invalid_telemetry_is_rejected(payload):
    with pytest.raises(ValidationError):
        TelemetryModel.model_validate(payload)


def test_publish_telemetry_uses_existing_redis_client():
    async def run():
        mock_redis = AsyncMock()
        mock_redis.xadd.return_value = "123-0"

        with patch("app.services.redis_stream.redis_client", mock_redis):
            message_id = await publish_telemetry(
                "device-1",
                TelemetryModel(distance=12.5, unit="cm"),
            )

        mock_redis.xadd.assert_awaited_once_with(
            "edgefleet:telemetry",
            {
                "device_id": "device-1",
                "distance": "12.5",
                "unit": "cm",
            },
        )
        assert message_id == "123-0"

    asyncio.run(run())
