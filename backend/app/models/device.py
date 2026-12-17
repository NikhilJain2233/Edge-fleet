from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Device(Base):
    __tablename__ = "devices"

    device_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    firmware_version: Mapped[str | None] = mapped_column(String(64))
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wifi_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    current_ssid: Mapped[str | None] = mapped_column(String(128))
    signal_strength_dbm: Mapped[int | None] = mapped_column(Integer)
    last_successful_connection: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    provisioning_token_hash: Mapped[str | None] = mapped_column(String(256))
    provisioning_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    provisioning_secret_encrypted: Mapped[str | None] = mapped_column(String(2048))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
