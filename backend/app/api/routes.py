from datetime import datetime, timedelta, timezone
from typing import Annotated, AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.connections import database_engine
from app.api.dependencies import (
    enforce_assigned_device_access,
    get_current_operator,
)
from app.models.telemetry_reading import TelemetryReading
from app.models.device import Device
from app.models.device_assignment import DeviceAssignment
from app.models.operator import Operator
from app.schemas.telemetry import (
    DeviceListResponse,
    DeviceResponse,
    DeviceStatusResponse,
    TelemetryPageResponse,
    TelemetryReadingResponse,
)
from app.services.telemetry_queries import (
    get_latest_reading,
    list_device_telemetry,
    list_latest_readings,
    list_telemetry,
)


router = APIRouter(
    prefix="/api",
    dependencies=[
        Depends(get_current_operator),
        Depends(enforce_assigned_device_access),
    ],
)
SessionFactory = async_sessionmaker(database_engine, expire_on_commit=False)

DeviceId = Annotated[str, Path(min_length=1, max_length=255)]
PageLimit = Annotated[int, Query(ge=1, le=500)]
PageOffset = Annotated[int, Query(ge=0)]


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session


def _device_not_found(device_id: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={
            "code": "device_not_found",
            "device_id": device_id,
        },
    )


def _device_response(reading: TelemetryReading) -> DeviceResponse:
    return DeviceResponse(
        device_id=reading.device_id,
        last_seen=reading.recorded_at,
        latest_reading=TelemetryReadingResponse.model_validate(reading),
    )


def _managed_device_response(
    device: Device,
    reading: TelemetryReading | None,
) -> DeviceResponse:
    return DeviceResponse(
        device_id=device.device_id,
        last_seen=reading.recorded_at if reading is not None else device.last_seen,
        latest_reading=(
            TelemetryReadingResponse.model_validate(reading)
            if reading is not None
            else None
        ),
        registration_status=device.status,
        wifi_status=device.wifi_status,
        current_ssid=device.current_ssid,
        signal_strength_dbm=device.signal_strength_dbm,
    )


@router.get("/devices", response_model=DeviceListResponse)
async def get_devices(
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
) -> DeviceListResponse:
    readings = await list_latest_readings(session)
    assigned_ids: set[str] | None = None
    if operator.role != "Admin":
        assignment_result = await session.scalars(
            select(DeviceAssignment.device_id).where(
                DeviceAssignment.operator_id == operator.id
            )
        )
        assigned_ids = set(assignment_result.all())
    latest_by_id = {reading.device_id: reading for reading in readings}
    if assigned_ids is not None:
        latest_by_id = {
            device_id: reading
            for device_id, reading in latest_by_id.items()
            if device_id in assigned_ids
        }
    registered_result = await session.scalars(
        select(Device).order_by(Device.device_id)
    )
    registered_devices = list(registered_result.all())
    if assigned_ids is not None:
        registered_devices = [
            device
            for device in registered_devices
            if device.device_id in assigned_ids
        ]
    registered_ids = {device.device_id for device in registered_devices}
    items = [
        _managed_device_response(device, latest_by_id.get(device.device_id))
        for device in registered_devices
    ]
    items.extend(
        _device_response(reading)
        for reading in readings
        if reading.device_id not in registered_ids
    )
    return DeviceListResponse(
        items=items,
        total=len(items),
    )


@router.get("/devices/{device_id}", response_model=DeviceResponse)
async def get_device(
    device_id: DeviceId,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeviceResponse:
    reading = await get_latest_reading(session, device_id)
    if reading is None:
        raise _device_not_found(device_id)
    return _device_response(reading)


@router.get(
    "/devices/{device_id}/latest",
    response_model=TelemetryReadingResponse,
)
async def get_device_latest(
    device_id: DeviceId,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TelemetryReadingResponse:
    reading = await get_latest_reading(session, device_id)
    if reading is None:
        raise _device_not_found(device_id)
    return TelemetryReadingResponse.model_validate(reading)


@router.get(
    "/devices/{device_id}/telemetry",
    response_model=TelemetryPageResponse,
)
async def get_device_telemetry(
    device_id: DeviceId,
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> TelemetryPageResponse:
    result = await list_device_telemetry(
        session,
        device_id,
        limit=limit,
        offset=offset,
    )
    if result is None:
        raise _device_not_found(device_id)
    readings, total = result
    return TelemetryPageResponse(
        items=[TelemetryReadingResponse.model_validate(item) for item in readings],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/devices/{device_id}/status",
    response_model=DeviceStatusResponse,
)
async def get_device_status(
    device_id: DeviceId,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeviceStatusResponse:
    registered_device = await session.get(Device, device_id)
    if registered_device is not None:
        last_seen = registered_device.last_seen
        if last_seen is None:
            return DeviceStatusResponse(
                device_id=device_id,
                status="offline",
                last_seen=None,
                threshold_seconds=settings.DEVICE_OFFLINE_THRESHOLD_SECONDS,
            )
        if last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        online_after = datetime.now(timezone.utc) - timedelta(
            seconds=settings.DEVICE_OFFLINE_THRESHOLD_SECONDS
        )
        return DeviceStatusResponse(
            device_id=device_id,
            status=(
                "online"
                if registered_device.status == "ACTIVE" and last_seen >= online_after
                else "offline"
            ),
            last_seen=last_seen,
            threshold_seconds=settings.DEVICE_OFFLINE_THRESHOLD_SECONDS,
        )

    reading = await get_latest_reading(session, device_id)
    if reading is None:
        raise _device_not_found(device_id)

    last_seen = reading.recorded_at
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    online_after = datetime.now(timezone.utc) - timedelta(
        seconds=settings.DEVICE_ONLINE_THRESHOLD_SECONDS
    )
    return DeviceStatusResponse(
        device_id=device_id,
        status="online" if last_seen >= online_after else "offline",
        last_seen=last_seen,
        threshold_seconds=settings.DEVICE_ONLINE_THRESHOLD_SECONDS,
    )


@router.get("/telemetry", response_model=TelemetryPageResponse)
async def get_telemetry(
    session: Annotated[AsyncSession, Depends(get_session)],
    operator: Annotated[Operator, Depends(get_current_operator)],
    device_id: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> TelemetryPageResponse:
    if operator.role == "Admin":
        assigned_ids = None
    else:
        assignment_result = await session.scalars(
            select(DeviceAssignment.device_id).where(
                DeviceAssignment.operator_id == operator.id
            )
        )
        assigned_ids = set(assignment_result.all())
    readings, total = await list_telemetry(
        session,
        device_id=device_id,
        device_ids=assigned_ids,
        limit=limit,
        offset=offset,
    )
    return TelemetryPageResponse(
        items=[TelemetryReadingResponse.model_validate(item) for item in readings],
        total=total,
        limit=limit,
        offset=offset,
    )
