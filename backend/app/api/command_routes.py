import asyncio
import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
import aiomqtt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    SessionFactory,
    get_current_operator,
    get_session,
    require_roles,
)
from app.api.rate_limit import enforce_rate_limit
from app.core.config import settings
from app.models.command import BulkOperation, CommandEvent, DeviceCommand
from app.models.device import Device
from app.models.device_assignment import DeviceAssignment
from app.models.operator import Operator
from app.schemas.control import (
    BulkCommandCreate,
    BulkCommandResponse,
    CommandCreate,
    CommandEventResponse,
    CommandResponse,
)
from app.services.command_registry import InvalidCommand, validate_command
from app.services.mqtt_control import MqttGateway


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
gateway: MqttGateway | None = None


def configure_gateway(mqtt_gateway: MqttGateway) -> None:
    global gateway
    gateway = mqtt_gateway


@router.post(
    "/devices/{device_id}/commands",
    response_model=CommandResponse,
    status_code=status.HTTP_201_CREATED,
)
async def send_device_command(
    device_id: str,
    request: CommandCreate,
    http_request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(require_roles("Admin", "Operator"))],
) -> CommandResponse:
    await enforce_rate_limit(http_request, action="command", limit=60)
    await _check_device_access(session, operator, device_id)
    _check_action_role(request.action, operator)
    try:
        public_payload, wire_payload = validate_command(
            request.action,
            request.payload,
        )
    except InvalidCommand as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    device = await session.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    command = _new_command(
        device_id=device_id,
        operator_id=operator.id,
        action=request.action,
        payload=public_payload,
        expires_in_seconds=request.expires_in_seconds,
    )
    session.add(command)
    if not _is_device_online(device):
        command.status = "FAILED"
        command.failure_reason = "DEVICE_OFFLINE"
        command.completed_at = datetime.now(timezone.utc)
        await session.commit()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "device_offline",
                "command_id": command.command_id,
                "status": command.status,
            },
        )
    await session.commit()
    await _publish_command(command.command_id, wire_payload)
    await session.refresh(command)
    return CommandResponse.model_validate(command)


@router.get("/commands/{command_id}", response_model=CommandResponse)
async def get_command(
    command_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
) -> CommandResponse:
    command = await session.get(DeviceCommand, command_id)
    if command is None:
        raise HTTPException(status_code=404, detail="Command not found")
    await _check_device_access(session, operator, command.device_id)
    return CommandResponse.model_validate(command)


@router.get(
    "/devices/{device_id}/commands",
    response_model=list[CommandResponse],
)
async def list_device_commands(
    device_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
    limit: int = 50,
) -> list[CommandResponse]:
    if not 1 <= limit <= 500:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 500")
    await _check_device_access(session, operator, device_id)
    result = await session.scalars(
        select(DeviceCommand)
        .where(DeviceCommand.device_id == device_id)
        .order_by(DeviceCommand.created_at.desc())
        .limit(limit)
    )
    return [CommandResponse.model_validate(command) for command in result.all()]


@router.get("/commands/{command_id}/events", response_model=list[CommandEventResponse])
async def get_command_events(
    command_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
) -> list[CommandEventResponse]:
    command = await session.get(DeviceCommand, command_id)
    if command is None:
        raise HTTPException(status_code=404, detail="Command not found")
    await _check_device_access(session, operator, command.device_id)
    events = await session.scalars(
        select(CommandEvent)
        .where(CommandEvent.command_id == command_id)
        .order_by(CommandEvent.received_at)
    )
    return [CommandEventResponse.model_validate(event) for event in events.all()]


@router.post("/commands/{command_id}/cancel", response_model=CommandResponse)
async def cancel_command(
    command_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(require_roles("Admin", "Operator"))],
) -> CommandResponse:
    command = await session.get(DeviceCommand, command_id)
    if command is None:
        raise HTTPException(status_code=404, detail="Command not found")
    await _check_device_access(session, operator, command.device_id)
    if command.status != "CREATED":
        raise HTTPException(
            status_code=409,
            detail="Published commands cannot be safely cancelled",
        )
    command.status = "CANCELLED"
    command.completed_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(command)
    return CommandResponse.model_validate(command)


@router.post(
    "/commands/bulk",
    response_model=BulkCommandResponse,
    status_code=status.HTTP_201_CREATED,
)
async def send_bulk_command(
    request: BulkCommandCreate,
    http_request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(require_roles("Admin", "Operator"))],
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=8, max_length=128),
    ],
) -> BulkCommandResponse:
    await enforce_rate_limit(http_request, action="bulk-command", limit=10)
    device_ids = list(dict.fromkeys(request.device_ids))
    if not device_ids:
        raise HTTPException(status_code=422, detail="device_ids cannot be empty")
    if len(device_ids) > settings.COMMAND_MAX_BULK_DEVICES:
        raise HTTPException(status_code=422, detail="Bulk device limit exceeded")
    try:
        public_payload, wire_payload = validate_command(
            request.action,
            request.payload,
            allow_wifi=False,
        )
    except InvalidCommand as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    request_hash = _bulk_request_hash(
        device_ids,
        request.action,
        public_payload,
        request.execution_options.timeout_seconds,
    )
    existing = await session.scalar(
        select(BulkOperation).where(
            BulkOperation.operator_id == operator.id,
            BulkOperation.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise HTTPException(
                status_code=409,
                detail="Idempotency key was already used with a different request",
            )
        return await _bulk_response(session, existing)

    device_result = await session.scalars(
        select(Device).where(Device.device_id.in_(device_ids))
    )
    devices = {device.device_id: device for device in device_result.all()}
    if set(devices) != set(device_ids):
        missing = sorted(set(device_ids) - set(devices))
        raise HTTPException(status_code=404, detail={"unknown_devices": missing})
    for device_id in device_ids:
        await _check_device_access(session, operator, device_id)

    bulk = BulkOperation(
        bulk_id=str(uuid.uuid4()),
        operator_id=operator.id,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        action=request.action,
        payload=public_payload,
        total=len(device_ids),
    )
    commands = [
        _new_command(
            device_id=device_id,
            operator_id=operator.id,
            action=request.action,
            payload=public_payload,
            expires_in_seconds=request.execution_options.timeout_seconds,
            bulk_id=bulk.bulk_id,
        )
        for device_id in device_ids
    ]
    session.add(bulk)
    session.add_all(commands)
    for command in commands:
        if not _is_device_online(devices[command.device_id]):
            command.status = "FAILED"
            command.failure_reason = "DEVICE_OFFLINE"
            command.completed_at = datetime.now(timezone.utc)
    await session.commit()

    concurrency = min(
        request.execution_options.concurrency,
        settings.COMMAND_BULK_CONCURRENCY,
    )
    queue: asyncio.Queue[DeviceCommand] = asyncio.Queue()
    for command in commands:
        if command.status == "CREATED":
            queue.put_nowait(command)

    async def publish_worker() -> None:
        while True:
            try:
                command = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                await _publish_command(
                    command.command_id,
                    wire_payload,
                    timeout_seconds=request.execution_options.timeout_seconds,
                )
            finally:
                queue.task_done()

    await asyncio.gather(*(publish_worker() for _ in range(concurrency)))
    await session.refresh(bulk)
    return await _bulk_response(session, bulk)


@router.get("/commands/bulk/{bulk_id}", response_model=BulkCommandResponse)
async def get_bulk_command(
    bulk_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
) -> BulkCommandResponse:
    bulk = await session.get(BulkOperation, bulk_id)
    if bulk is None:
        raise HTTPException(status_code=404, detail="Bulk operation not found")
    if operator.role != "Admin" and bulk.operator_id != operator.id:
        raise HTTPException(status_code=403, detail="Bulk operation is not assigned to this operator")
    return await _bulk_response(session, bulk)


async def _publish_command(
    command_id: str,
    wire_payload: dict[str, Any],
    *,
    timeout_seconds: int | None = None,
) -> None:
    async with SessionFactory() as session:
        command = await session.get(DeviceCommand, command_id)
        if command is None or command.status != "CREATED":
            return
        command.status = "PUBLISHED"
        if timeout_seconds is not None:
            command.expires_at = datetime.now(timezone.utc) + timedelta(
                seconds=timeout_seconds
            )
        await session.commit()
        mqtt_payload = {
            "protocol_version": 1,
            "command_id": command.command_id,
            "device_id": command.device_id,
            "action": command.action,
            "payload": wire_payload,
            "expires_at_epoch": int(command.expires_at.timestamp()),
        }
        try:
            if gateway is None:
                raise ConnectionError("MQTT command gateway is not configured")
            await gateway.publish_command(command.device_id, mqtt_payload)
        except (ConnectionError, TimeoutError, aiomqtt.MqttError):
            command.status = "FAILED"
            command.failure_reason = "BROKER_UNAVAILABLE"
            command.completed_at = datetime.now(timezone.utc)
            await session.commit()
            logger.error(
                "Command publish failed | command_id=%s device_id=%s bulk_id=%s action=%s status=FAILED",
                command.command_id,
                command.device_id,
                command.bulk_id or "",
                command.action,
            )
            return

        command.published_at = datetime.now(timezone.utc)
        await session.commit()
        logger.info(
            "Command published | command_id=%s device_id=%s bulk_id=%s action=%s status=PUBLISHED",
            command.command_id,
            command.device_id,
            command.bulk_id or "",
            command.action,
        )


async def _check_device_access(
    session: AsyncSession,
    operator: Operator,
    device_id: str,
) -> None:
    if operator.role == "Admin":
        return
    assigned = await session.scalar(
        select(DeviceAssignment.id).where(
            DeviceAssignment.device_id == device_id,
            DeviceAssignment.operator_id == operator.id,
        )
    )
    if assigned is None:
        raise HTTPException(status_code=403, detail="Device is not assigned to this operator")


def _check_action_role(action: str, operator: Operator) -> None:
    if action in {"restart", "configure_wifi"} and operator.role != "Admin":
        raise HTTPException(
            status_code=403,
            detail=f"{action} requires administrator authorization",
        )


def _new_command(
    *,
    device_id: str,
    operator_id: int,
    action: str,
    payload: dict[str, Any],
    expires_in_seconds: int,
    bulk_id: str | None = None,
) -> DeviceCommand:
    now = datetime.now(timezone.utc)
    if action == "restart":
        expires_in_seconds = settings.COMMAND_RECOVERY_TIMEOUT_SECONDS
    elif action != "configure_wifi":
        expires_in_seconds = min(
            expires_in_seconds,
            settings.COMMAND_ACK_TIMEOUT_SECONDS,
        )
    if action == "configure_wifi":
        expires_in_seconds = min(
            expires_in_seconds,
            settings.MAX_WIFI_CONFIG_TTL_SECONDS,
        )
    return DeviceCommand(
        command_id=str(uuid.uuid4()),
        device_id=device_id,
        operator_id=operator_id,
        bulk_id=bulk_id,
        action=action,
        payload=payload,
        status="CREATED",
        created_at=now,
        expires_at=now + timedelta(seconds=expires_in_seconds),
    )


def _is_device_online(device: Device) -> bool:
    if device.status != "ACTIVE" or device.last_seen is None:
        return False
    last_seen = device.last_seen
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    return (
        datetime.now(timezone.utc) - last_seen
    ).total_seconds() <= settings.DEVICE_OFFLINE_THRESHOLD_SECONDS


async def _bulk_response(
    session: AsyncSession,
    bulk: BulkOperation,
) -> BulkCommandResponse:
    commands_result = await session.scalars(
        select(DeviceCommand)
        .where(DeviceCommand.bulk_id == bulk.bulk_id)
        .order_by(DeviceCommand.created_at, DeviceCommand.device_id)
    )
    commands = list(commands_result.all())
    return BulkCommandResponse(
        bulk_id=bulk.bulk_id,
        total=len(commands),
        published=sum(command.published_at is not None for command in commands),
        successful=sum(command.status == "SUCCESS" for command in commands),
        failed=sum(command.status == "FAILED" for command in commands),
        pending=sum(
            command.status in {"CREATED", "PUBLISHED", "RECEIVED", "EXECUTING"}
            for command in commands
        ),
        timed_out=sum(command.status == "TIMEOUT" for command in commands),
        commands=[CommandResponse.model_validate(command) for command in commands],
    )


def _bulk_request_hash(
    device_ids: list[str],
    action: str,
    payload: dict[str, Any],
    timeout_seconds: int,
) -> str:
    serialized = json.dumps(
        {
            "device_ids": sorted(device_ids),
            "action": action,
            "payload": payload,
            "timeout_seconds": timeout_seconds,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
