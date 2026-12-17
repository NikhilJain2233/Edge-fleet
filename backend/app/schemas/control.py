from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


OperatorRole = Literal["Admin", "Operator", "Viewer"]
DeviceStatus = Literal["PENDING", "ACTIVE", "SUSPENDED", "REVOKED"]
CommandStatus = Literal[
    "CREATED",
    "PUBLISHED",
    "RECEIVED",
    "EXECUTING",
    "SUCCESS",
    "FAILED",
    "TIMEOUT",
    "CANCELLED",
]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=12, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    role: str


class OperatorCreate(BaseModel):
    username: str = Field(min_length=3, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: SecretStr = Field(min_length=12, max_length=256)
    role: OperatorRole


class AccountSetup(BaseModel):
    username: str = Field(min_length=3, max_length=128, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: SecretStr = Field(min_length=12, max_length=256)


class DeviceCreate(BaseModel):
    device_id: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=255)
    firmware_version: str | None = Field(default=None, max_length=64)


class DeviceResponse(BaseModel):
    device_id: str
    name: str
    status: DeviceStatus
    firmware_version: str | None
    last_seen: datetime | None
    wifi_status: str
    current_ssid: str | None
    signal_strength_dbm: int | None
    last_successful_connection: datetime | None

    model_config = ConfigDict(from_attributes=True)


class DeviceProvisionResponse(BaseModel):
    device_id: str
    provisioning_token: str
    expires_at: datetime


class DeviceClaimRequest(BaseModel):
    device_id: str = Field(min_length=1, max_length=255)
    provisioning_token: SecretStr
    firmware_version: str | None = Field(default=None, max_length=64)


class DeviceClaimResponse(BaseModel):
    device_id: str
    mqtt_username: str
    mqtt_password: str
    mqtt_host: str
    mqtt_port: int
    mqtt_tls: bool
    command_topic: str
    telemetry_topic: str
    status_topic: str
    acknowledgement_topic: str
    protocol_version: Literal[1] = 1


class DeviceStatusEvent(BaseModel):
    protocol_version: Literal[1]
    device_id: str = Field(min_length=1, max_length=255)
    status: Literal["online", "offline", "wifi_connected", "wifi_disconnected"]
    firmware_version: str | None = Field(default=None, max_length=64)
    ssid: str | None = Field(default=None, max_length=128)
    rssi_dbm: int | None = Field(default=None, ge=-127, le=0)
    timestamp: datetime


class LedPayload(BaseModel):
    state: Literal["ON", "OFF"]

    model_config = ConfigDict(extra="forbid")


class IntervalPayload(BaseModel):
    interval_ms: int = Field(ge=1000, le=3600000)

    model_config = ConfigDict(extra="forbid")


class SensorConfigurationPayload(BaseModel):
    sensor: Literal["ultrasonic"]
    interval_ms: int = Field(ge=1000, le=3600000)

    model_config = ConfigDict(extra="forbid")


class WifiConfigurationPayload(BaseModel):
    ssid: str = Field(min_length=1, max_length=32)
    password: SecretStr = Field(min_length=8, max_length=63)

    @field_validator("ssid")
    @classmethod
    def reject_control_characters(cls, value: str) -> str:
        if any(ord(character) < 32 for character in value):
            raise ValueError("SSID cannot contain control characters")
        return value

    model_config = ConfigDict(extra="forbid")


class CommandCreate(BaseModel):
    action: Literal[
        "led",
        "set_interval",
        "restart",
        "configure_sensor",
        "configure_wifi",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)
    expires_in_seconds: int = Field(default=30, ge=1, le=3600)

    model_config = ConfigDict(extra="forbid")


class BulkExecutionOptions(BaseModel):
    concurrency: int = Field(default=10, ge=1, le=100)
    timeout_seconds: int = Field(default=30, ge=1, le=300)

    model_config = ConfigDict(extra="forbid")


class BulkCommandCreate(BaseModel):
    device_ids: list[str] = Field(min_length=1, max_length=500)
    action: Literal["led", "set_interval", "configure_sensor"]
    payload: dict[str, Any] = Field(default_factory=dict)
    execution_options: BulkExecutionOptions = Field(
        default_factory=BulkExecutionOptions
    )

    model_config = ConfigDict(extra="forbid")


class CommandAcknowledgement(BaseModel):
    command_id: str = Field(min_length=1, max_length=36)
    device_id: str = Field(min_length=1, max_length=255)
    status: Literal["RECEIVED", "EXECUTING", "SUCCESS", "FAILED"]
    timestamp: datetime
    result: dict[str, Any] | None = None
    error: dict[str, str] | None = None

    model_config = ConfigDict(extra="forbid")


class CommandResponse(BaseModel):
    command_id: str
    device_id: str
    bulk_id: str | None
    action: str
    payload: dict[str, Any]
    status: CommandStatus
    created_at: datetime
    published_at: datetime | None
    received_at: datetime | None
    executing_at: datetime | None
    completed_at: datetime | None
    expires_at: datetime
    retry_attempts: int
    failure_reason: str | None
    result: dict[str, Any] | None

    model_config = ConfigDict(from_attributes=True)


class BulkCommandResponse(BaseModel):
    bulk_id: str
    total: int
    published: int
    successful: int
    failed: int
    pending: int
    timed_out: int
    commands: list[CommandResponse]


class CommandEventResponse(BaseModel):
    status: str
    received_at: datetime
    payload: dict[str, Any]

    model_config = ConfigDict(from_attributes=True)


class FleetMetricsResponse(BaseModel):
    connected_devices: int
    online_devices: int
    offline_devices: int
    commands_published: int
    commands_successful: int
    commands_failed: int
    commands_timed_out: int
    pending_commands: int
    average_ack_latency_ms: float | None
