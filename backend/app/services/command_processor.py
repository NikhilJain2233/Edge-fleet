import json
import logging
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.connections import database_engine
from app.models.command import CommandEvent, DeviceCommand
from app.models.device import Device
from app.schemas.control import CommandAcknowledgement, DeviceStatusEvent


logger = logging.getLogger(__name__)
SessionFactory = async_sessionmaker(database_engine, expire_on_commit=False)
TERMINAL_STATES = {"SUCCESS", "FAILED", "TIMEOUT", "CANCELLED"}
VALID_TRANSITIONS = {
    "PUBLISHED": {"RECEIVED", "EXECUTING", "SUCCESS", "FAILED"},
    "RECEIVED": {"EXECUTING", "SUCCESS", "FAILED"},
    "EXECUTING": {"SUCCESS", "FAILED"},
}
SENSITIVE_KEYS = {"password", "wifi_password", "credential", "token", "secret"}


async def handle_mqtt_message(topic: str, payload: bytes) -> None:
    parts = topic.split("/")
    if (
        len(parts) != 4
        or parts[0] != "edgefleet"
        or parts[1] != "devices"
        or parts[2] == ""
        or parts[3] not in {"ack", "status"}
    ):
        logger.warning("Ignoring message on unexpected MQTT topic: %s", topic)
        return

    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        logger.warning("Ignoring malformed MQTT JSON on topic %s", topic)
        return
    if not isinstance(message, dict):
        logger.warning("Ignoring non-object MQTT payload on topic %s", topic)
        return

    if parts[3] == "ack":
        try:
            acknowledgement = CommandAcknowledgement.model_validate(message)
        except ValidationError:
            logger.warning("Ignoring invalid command acknowledgement on %s", topic)
            return
        if acknowledgement.device_id != parts[2]:
            logger.warning("Acknowledgement device/topic mismatch on %s", topic)
            return
        await process_acknowledgement(acknowledgement)
    else:
        try:
            event = DeviceStatusEvent.model_validate(message)
        except ValidationError:
            logger.warning("Ignoring invalid device status event on %s", topic)
            return
        if event.device_id != parts[2]:
            logger.warning("Status event device/topic mismatch on %s", topic)
            return
        await process_device_status(event)


async def process_acknowledgement(
    acknowledgement: CommandAcknowledgement,
) -> bool:
    async with SessionFactory() as session:
        async with session.begin():
            command = await session.get(DeviceCommand, acknowledgement.command_id)
            if command is None or command.device_id != acknowledgement.device_id:
                logger.warning(
                    "Acknowledgement does not match a command | command_id=%s device_id=%s",
                    acknowledgement.command_id,
                    acknowledgement.device_id,
                )
                return False

            safe_event = {
                "timestamp": acknowledgement.timestamp.isoformat(),
                "result": _redact(acknowledgement.result),
                "error": _redact(acknowledgement.error),
            }
            existing_event = await session.scalar(
                select(CommandEvent).where(
                    CommandEvent.command_id == command.command_id,
                    CommandEvent.status == acknowledgement.status,
                )
            )
            if existing_event is None:
                session.add(
                    CommandEvent(
                        command_id=command.command_id,
                        status=acknowledgement.status,
                        payload=safe_event,
                    )
                )

            if command.status in TERMINAL_STATES:
                logger.info(
                    "Late command acknowledgement recorded | command_id=%s status=%s",
                    command.command_id,
                    acknowledgement.status,
                )
                return True

            if acknowledgement.status not in VALID_TRANSITIONS.get(command.status, set()):
                logger.warning(
                    "Invalid command transition | command_id=%s current=%s received=%s",
                    command.command_id,
                    command.status,
                    acknowledgement.status,
                )
                return False

            command.status = acknowledgement.status
            ack_time = _utc(acknowledgement.timestamp)
            if acknowledgement.status == "RECEIVED":
                command.received_at = ack_time
            elif acknowledgement.status == "EXECUTING":
                command.executing_at = ack_time
            elif acknowledgement.status in {"SUCCESS", "FAILED"}:
                command.completed_at = ack_time
                command.result = safe_event
                if acknowledgement.status == "FAILED":
                    error = acknowledgement.error or {}
                    command.failure_reason = str(
                        _redact(error).get("message", "Device reported failure")
                    )[:1000]
            logger.info(
                "Command acknowledgement processed | command_id=%s device_id=%s status=%s",
                command.command_id,
                command.device_id,
                acknowledgement.status,
            )
            return True


async def process_device_status(event: DeviceStatusEvent) -> bool:
    async with SessionFactory() as session:
        async with session.begin():
            device = await session.get(Device, event.device_id)
            if device is None or device.status in {"SUSPENDED", "REVOKED"}:
                logger.warning(
                    "Status event from unregistered or inactive device | device_id=%s",
                    event.device_id,
                )
                return False

            event_time = _utc(event.timestamp)
            device.last_seen = event_time
            device.firmware_version = event.firmware_version or device.firmware_version
            if event.status in {"wifi_connected", "online"}:
                device.wifi_status = "connected"
                device.current_ssid = event.ssid
                device.signal_strength_dbm = event.rssi_dbm
                device.last_successful_connection = event_time
                if device.status == "PENDING":
                    device.status = "ACTIVE"
            elif event.status in {"wifi_disconnected", "offline"}:
                device.wifi_status = "disconnected"
            return True


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _redact(item)
            for key, item in value.items()
            if key.lower() not in SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
