from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.config import settings
from app.schemas.control import (
    IntervalPayload,
    LedPayload,
    SensorConfigurationPayload,
    WifiConfigurationPayload,
)


class InvalidCommand(ValueError):
    pass


class RestartPayload(BaseModel):
    model_config = {"extra": "forbid"}


def validate_command(
    action: str,
    payload: dict[str, Any],
    *,
    allow_wifi: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        if action == "led":
            parsed = LedPayload.model_validate(payload)
        elif action == "set_interval":
            parsed = IntervalPayload.model_validate(payload)
        elif action == "configure_sensor":
            parsed = SensorConfigurationPayload.model_validate(payload)
        elif action == "restart":
            parsed = RestartPayload.model_validate(payload)
        elif action == "configure_wifi" and allow_wifi:
            parsed = WifiConfigurationPayload.model_validate(payload)
        else:
            raise InvalidCommand("Unsupported command action")
    except ValidationError as exc:
        raise InvalidCommand("Invalid command payload") from exc

    if isinstance(parsed, (IntervalPayload, SensorConfigurationPayload)):
        interval = parsed.interval_ms
        if not (
            settings.TELEMETRY_INTERVAL_MIN_MS
            <= interval
            <= settings.TELEMETRY_INTERVAL_MAX_MS
        ):
            raise InvalidCommand("Telemetry interval is outside the configured range")

    if isinstance(parsed, WifiConfigurationPayload):
        secret = parsed.password.get_secret_value()
        return {"ssid": parsed.ssid}, {"ssid": parsed.ssid, "password": secret}

    normalized = parsed.model_dump()
    return normalized, normalized
