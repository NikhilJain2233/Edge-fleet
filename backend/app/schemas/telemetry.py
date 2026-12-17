from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class TelemetryReadingResponse(BaseModel):
    id: int
    device_id: str
    distance: float
    unit: str
    recorded_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DeviceResponse(BaseModel):
    device_id: str
    last_seen: datetime | None
    latest_reading: TelemetryReadingResponse | None
    registration_status: str | None = None
    wifi_status: str | None = None
    current_ssid: str | None = None
    signal_strength_dbm: int | None = None


class DeviceListResponse(BaseModel):
    items: list[DeviceResponse]
    total: int


class TelemetryPageResponse(BaseModel):
    items: list[TelemetryReadingResponse]
    total: int
    limit: int
    offset: int


class DeviceStatusResponse(BaseModel):
    device_id: str
    status: Literal["online", "offline"]
    last_seen: datetime | None
    threshold_seconds: int
