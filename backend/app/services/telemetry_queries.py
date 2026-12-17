from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.telemetry_reading import TelemetryReading


async def list_latest_readings(session: AsyncSession) -> list[TelemetryReading]:
    ranked_readings = (
        select(
            TelemetryReading.id.label("reading_id"),
            func.row_number()
            .over(
                partition_by=TelemetryReading.device_id,
                order_by=(
                    TelemetryReading.recorded_at.desc(),
                    TelemetryReading.id.desc(),
                ),
            )
            .label("row_number"),
        )
        .subquery()
    )
    statement = (
        select(TelemetryReading)
        .join(
            ranked_readings,
            TelemetryReading.id == ranked_readings.c.reading_id,
        )
        .where(ranked_readings.c.row_number == 1)
        .order_by(TelemetryReading.device_id)
    )
    result = await session.execute(statement)
    return list(result.scalars().all())


async def get_latest_reading(
    session: AsyncSession,
    device_id: str,
) -> TelemetryReading | None:
    statement = (
        select(TelemetryReading)
        .where(TelemetryReading.device_id == device_id)
        .order_by(
            TelemetryReading.recorded_at.desc(),
            TelemetryReading.id.desc(),
        )
        .limit(1)
    )
    result = await session.execute(statement)
    return result.scalars().first()


async def list_telemetry(
    session: AsyncSession,
    *,
    device_id: str | None,
    device_ids: set[str] | None = None,
    limit: int,
    offset: int,
) -> tuple[list[TelemetryReading], int]:
    filters = []
    if device_id is not None:
        filters.append(TelemetryReading.device_id == device_id)
    elif device_ids is not None:
        if not device_ids:
            return [], 0
        filters.append(TelemetryReading.device_id.in_(device_ids))

    count_statement = select(func.count()).select_from(TelemetryReading)
    statement = select(TelemetryReading)
    if filters:
        count_statement = count_statement.where(*filters)
        statement = statement.where(*filters)

    total = await session.scalar(count_statement)
    result = await session.execute(
        statement.order_by(
            TelemetryReading.recorded_at.desc(),
            TelemetryReading.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all()), total or 0


async def list_device_telemetry(
    session: AsyncSession,
    device_id: str,
    *,
    limit: int,
    offset: int,
) -> tuple[list[TelemetryReading], int] | None:
    total = await session.scalar(
        select(func.count())
        .select_from(TelemetryReading)
        .where(TelemetryReading.device_id == device_id)
    )
    if not total:
        return None

    statement = (
        select(TelemetryReading)
        .where(TelemetryReading.device_id == device_id)
        .order_by(
            TelemetryReading.recorded_at.desc(),
            TelemetryReading.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await session.execute(statement)
    return list(result.scalars().all()), total
