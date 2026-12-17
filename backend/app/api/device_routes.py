import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_operator, get_session, require_roles
from app.api.rate_limit import enforce_rate_limit
from app.core.config import settings
from app.core.security import (
    decrypt_provisioning_secret,
    encrypt_provisioning_secret,
    hash_secret,
    verify_secret,
)
from app.models.device import Device
from app.models.device_assignment import DeviceAssignment
from app.models.operator import Operator
from app.schemas.control import (
    DeviceClaimRequest,
    DeviceClaimResponse,
    DeviceCreate,
    DeviceProvisionResponse,
    DeviceResponse,
    FleetMetricsResponse,
)
from app.models.command import DeviceCommand
from app.services.mqtt_control import DynamicSecurityManager


router = APIRouter(prefix="/api")
security_manager = DynamicSecurityManager()


@router.get("/metrics", response_model=FleetMetricsResponse)
async def get_fleet_metrics(
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
) -> FleetMetricsResponse:
    device_statement = select(Device)
    if operator.role != "Admin":
        device_statement = device_statement.join(
            DeviceAssignment,
            DeviceAssignment.device_id == Device.device_id,
        ).where(DeviceAssignment.operator_id == operator.id)
    device_result = await session.scalars(device_statement)
    devices = list(device_result.all())
    cutoff = datetime.now(timezone.utc) - timedelta(
        seconds=settings.DEVICE_OFFLINE_THRESHOLD_SECONDS
    )
    online_devices = sum(
        device.status == "ACTIVE"
        and device.last_seen is not None
        and (
            device.last_seen.replace(tzinfo=timezone.utc)
            if device.last_seen.tzinfo is None
            else device.last_seen
        )
        >= cutoff
        for device in devices
    )

    command_statement = select(DeviceCommand.status, func.count()).group_by(
        DeviceCommand.status
    )
    if operator.role != "Admin":
        assigned_ids = [device.device_id for device in devices]
        command_statement = command_statement.where(
            DeviceCommand.device_id.in_(assigned_ids)
        )
    command_rows = await session.execute(command_statement)
    status_counts = dict(command_rows.all())

    published_statement = select(func.count()).select_from(DeviceCommand).where(
        DeviceCommand.published_at.is_not(None)
    )
    latency_statement = select(
        DeviceCommand.published_at,
        DeviceCommand.completed_at,
    ).where(
        DeviceCommand.status == "SUCCESS",
        DeviceCommand.published_at.is_not(None),
        DeviceCommand.completed_at.is_not(None),
    ).order_by(DeviceCommand.completed_at.desc()).limit(1000)
    if operator.role != "Admin":
        assigned_ids = [device.device_id for device in devices]
        published_statement = published_statement.where(
            DeviceCommand.device_id.in_(assigned_ids)
        )
        latency_statement = latency_statement.where(
            DeviceCommand.device_id.in_(assigned_ids)
        )
    commands_published = await session.scalar(published_statement) or 0
    latencies = [
        (completed_at - published_at).total_seconds() * 1000
        for published_at, completed_at in (await session.execute(latency_statement)).all()
    ]

    return FleetMetricsResponse(
        connected_devices=sum(device.status == "ACTIVE" for device in devices),
        online_devices=online_devices,
        offline_devices=len(devices) - online_devices,
        commands_published=commands_published,
        commands_successful=status_counts.get("SUCCESS", 0),
        commands_failed=status_counts.get("FAILED", 0),
        commands_timed_out=status_counts.get("TIMEOUT", 0),
        pending_commands=sum(
            status_counts.get(state, 0)
            for state in ("CREATED", "PUBLISHED", "RECEIVED", "EXECUTING")
        ),
        average_ack_latency_ms=(
            sum(latencies) / len(latencies) if latencies else None
        ),
    )


@router.post(
    "/devices",
    response_model=DeviceProvisionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_device(
    request: DeviceCreate,
    http_request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> DeviceProvisionResponse:
    await enforce_rate_limit(http_request, action="device-register", limit=20)
    if not security_manager.configured:
        raise HTTPException(
            status_code=503,
            detail="Mosquitto Dynamic Security is not configured",
        )
    existing = await session.get(Device, request.device_id)
    if existing is not None:
        raise HTTPException(status_code=409, detail="Device already exists")

    password = secrets.token_urlsafe(32)
    provisioning_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    encrypted_password = encrypt_provisioning_secret(password)
    try:
        await security_manager.create_device(request.device_id, password)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Unable to provision device identity at the MQTT broker",
        ) from exc

    device = Device(
        device_id=request.device_id,
        name=request.name,
        status="PENDING",
        firmware_version=request.firmware_version,
        provisioning_token_hash=hash_secret(provisioning_token),
        provisioning_token_expires_at=expires_at,
        provisioning_secret_encrypted=encrypted_password,
    )
    session.add(device)
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        try:
            await security_manager.revoke_device(request.device_id)
        except Exception:
            raise RuntimeError("Device database registration and broker cleanup failed")
        raise

    return DeviceProvisionResponse(
        device_id=device.device_id,
        provisioning_token=provisioning_token,
        expires_at=expires_at,
    )


@router.post("/device-auth/claim", response_model=DeviceClaimResponse)
async def claim_device(
    request: DeviceClaimRequest,
    http_request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeviceClaimResponse:
    await enforce_rate_limit(http_request, action="device-claim", limit=10)
    device = await session.get(Device, request.device_id)
    if device is None:
        raise HTTPException(status_code=401, detail="Invalid or expired provisioning token")
    token_expiry = device.provisioning_token_expires_at
    if token_expiry is not None and token_expiry.tzinfo is None:
        token_expiry = token_expiry.replace(tzinfo=timezone.utc)
    if (
        device.status != "PENDING"
        or token_expiry is None
        or token_expiry <= datetime.now(timezone.utc)
        or not verify_secret(
            request.provisioning_token.get_secret_value(),
            device.provisioning_token_hash,
        )
        or not device.provisioning_secret_encrypted
    ):
        raise HTTPException(status_code=401, detail="Invalid or expired provisioning token")

    try:
        password = decrypt_provisioning_secret(
            device.provisioning_secret_encrypted
        )
        await security_manager.enable_device(device.device_id)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Unable to activate the device MQTT identity",
        ) from exc

    device.provisioning_token_hash = None
    device.provisioning_token_expires_at = None
    device.provisioning_secret_encrypted = None
    device.firmware_version = request.firmware_version or device.firmware_version
    await session.commit()

    return DeviceClaimResponse(
        device_id=device.device_id,
        mqtt_username=device.device_id,
        mqtt_password=password,
        mqtt_host=settings.MQTT_PUBLIC_HOST,
        mqtt_port=settings.MQTT_PUBLIC_PORT,
        mqtt_tls=settings.MQTT_PUBLIC_TLS,
        command_topic=f"edgefleet/devices/{device.device_id}/commands",
        telemetry_topic=f"edgefleet/devices/{device.device_id}/telemetry",
        status_topic=f"edgefleet/devices/{device.device_id}/status",
        acknowledgement_topic=f"edgefleet/devices/{device.device_id}/ack",
    )


@router.get(
    "/managed-devices",
    response_model=list[DeviceResponse],
)
async def list_managed_devices(
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
) -> list[DeviceResponse]:
    statement = select(Device).order_by(Device.device_id)
    if operator.role != "Admin":
        statement = statement.join(
            DeviceAssignment,
            DeviceAssignment.device_id == Device.device_id,
        ).where(DeviceAssignment.operator_id == operator.id)
    result = await session.scalars(statement)
    return [DeviceResponse.model_validate(device) for device in result.all()]


@router.post("/devices/{device_id}/assignments/{operator_id}", status_code=204)
async def assign_device(
    device_id: str,
    operator_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> None:
    device = await session.get(Device, device_id)
    operator = await session.get(Operator, operator_id)
    if device is None or operator is None:
        raise HTTPException(status_code=404, detail="Device or operator not found")
    existing = await session.scalar(
        select(DeviceAssignment).where(
            DeviceAssignment.device_id == device_id,
            DeviceAssignment.operator_id == operator_id,
        )
    )
    if existing is None:
        session.add(DeviceAssignment(device_id=device_id, operator_id=operator_id))
        await session.commit()


@router.delete("/devices/{device_id}/assignments/{operator_id}", status_code=204)
async def unassign_device(
    device_id: str,
    operator_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> None:
    assignment = await session.scalar(
        select(DeviceAssignment).where(
            DeviceAssignment.device_id == device_id,
            DeviceAssignment.operator_id == operator_id,
        )
    )
    if assignment is not None:
        await session.delete(assignment)
        await session.commit()


@router.post("/devices/{device_id}/suspend", response_model=DeviceResponse)
async def suspend_device(
    device_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> DeviceResponse:
    return await _set_device_state(device_id, "SUSPENDED", session)


@router.post("/devices/{device_id}/resume", response_model=DeviceResponse)
async def resume_device(
    device_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> DeviceResponse:
    device = await _get_device(device_id, session)
    try:
        await security_manager.enable_device(device_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Unable to enable MQTT identity") from exc
    device.status = "ACTIVE" if device.last_seen else "PENDING"
    await session.commit()
    await session.refresh(device)
    return DeviceResponse.model_validate(device)


@router.delete("/devices/{device_id}", response_model=DeviceResponse)
async def revoke_device(
    device_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> DeviceResponse:
    device = await _get_device(device_id, session)
    try:
        await security_manager.revoke_device(device_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Unable to revoke MQTT identity") from exc
    device.status = "REVOKED"
    device.provisioning_token_hash = None
    device.provisioning_secret_encrypted = None
    await session.commit()
    await session.refresh(device)
    return DeviceResponse.model_validate(device)


@router.post(
    "/devices/{device_id}/credentials/rotate",
    response_model=DeviceProvisionResponse,
)
async def rotate_credentials(
    device_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> DeviceProvisionResponse:
    device = await _get_device(device_id, session)
    if device.status in {"SUSPENDED", "REVOKED"}:
        raise HTTPException(status_code=409, detail="Inactive device credentials cannot rotate")
    password = secrets.token_urlsafe(32)
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    try:
        await security_manager.suspend_device(device_id)
        await security_manager.rotate_device_password(device_id, password)
        await security_manager.enable_device(device_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Unable to rotate MQTT credentials") from exc
    device.provisioning_token_hash = hash_secret(token)
    device.provisioning_token_expires_at = expires_at
    device.provisioning_secret_encrypted = encrypt_provisioning_secret(password)
    device.status = "PENDING"
    await session.commit()
    return DeviceProvisionResponse(
        device_id=device.device_id,
        provisioning_token=token,
        expires_at=expires_at,
    )


async def _get_device(device_id: str, session: AsyncSession) -> Device:
    device = await session.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


async def _set_device_state(
    device_id: str,
    new_state: str,
    session: AsyncSession,
) -> DeviceResponse:
    device = await _get_device(device_id, session)
    try:
        await security_manager.suspend_device(device_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Unable to disable MQTT identity") from exc
    device.status = new_state
    await session.commit()
    await session.refresh(device)
    return DeviceResponse.model_validate(device)
