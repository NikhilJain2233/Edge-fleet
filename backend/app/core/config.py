
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    APP_NAME: str = "EdgeFleet"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = True

    REDIS_URL: str
    DATABASE_URL: str
    DEVICE_ONLINE_THRESHOLD_SECONDS: int = Field(default=300, gt=0)
    DEVICE_HEARTBEAT_INTERVAL_SECONDS: int = Field(default=30, gt=0)
    DEVICE_OFFLINE_THRESHOLD_SECONDS: int = Field(default=90, gt=0)
    COMMAND_ACK_TIMEOUT_SECONDS: int = Field(default=15, gt=0)
    COMMAND_RECOVERY_TIMEOUT_SECONDS: int = Field(default=120, gt=0)
    COMMAND_MAX_BULK_DEVICES: int = Field(default=100, gt=0, le=500)
    COMMAND_BULK_CONCURRENCY: int = Field(default=10, gt=0, le=100)
    COMMAND_MAX_PUBLISH_TIMEOUT_SECONDS: int = Field(default=5, gt=0)
    TELEMETRY_INTERVAL_MIN_MS: int = Field(default=1000, gt=0)
    TELEMETRY_INTERVAL_MAX_MS: int = Field(default=3600000, gt=0)

    JWT_SECRET_KEY: str = ""
    ACCESS_TOKEN_TTL_MINUTES: int = Field(default=30, gt=0)
    BOOTSTRAP_ADMIN_USERNAME: str = ""
    BOOTSTRAP_ADMIN_PASSWORD: str = ""
    PROVISIONING_ENCRYPTION_KEY: str = ""

    MQTT_HOST: str = "localhost"
    MQTT_PORT: int = Field(default=1883, gt=0, le=65535)
    MQTT_PUBLIC_HOST: str = "127.0.0.1"
    MQTT_PUBLIC_PORT: int = Field(default=1883, gt=0, le=65535)
    MQTT_PUBLIC_TLS: bool = False
    MQTT_TLS: bool = False
    MQTT_CA_FILE: str = ""
    MQTT_BACKEND_USERNAME: str = ""
    MQTT_BACKEND_PASSWORD: str = ""
    MQTT_DYNSEC_USERNAME: str = ""
    MQTT_DYNSEC_PASSWORD: str = ""
    MQTT_ALLOW_ANONYMOUS_DEV: bool = False
    MQTT_COMMAND_PUBLISH_TIMEOUT_SECONDS: int = Field(default=5, gt=0)

    MAX_WIFI_CONFIG_TTL_SECONDS: int = Field(default=300, gt=0, le=3600)
    WIFI_CONNECTION_TIMEOUT_SECONDS: int = Field(default=45, gt=0, le=300)

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
