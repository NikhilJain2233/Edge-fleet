import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app import main
from app.api import routes
from app.models.operator import Operator
from app.models.telemetry_reading import TelemetryReading


def make_reading(
    *,
    reading_id=1,
    device_id="device-1",
    recorded_at=None,
):
    return TelemetryReading(
        id=reading_id,
        device_id=device_id,
        distance=12.5,
        unit="cm",
        recorded_at=recorded_at or datetime.now(timezone.utc),
    )


def test_devices_returns_latest_readings_for_discovered_devices():
    async def run():
        latest_reading = make_reading()
        registered_result = SimpleNamespace(all=lambda: [])
        session = SimpleNamespace(
            scalars=AsyncMock(return_value=registered_result)
        )
        with patch(
            "app.api.routes.list_latest_readings",
            AsyncMock(return_value=[latest_reading]),
        ):
            response = await routes.get_devices(
                session=session,
                operator=Operator(id=1, username="admin", role="Admin", password_hash="x"),
            )

        assert response.total == 1
        assert response.items[0].device_id == "device-1"
        assert response.items[0].last_seen == latest_reading.recorded_at
        assert response.items[0].latest_reading.id == 1

    asyncio.run(run())


def test_device_list_includes_registered_devices_without_telemetry():
    async def run():
        registered = main.Device(
            device_id="new-device",
            name="New device",
            status="PENDING",
            wifi_status="unknown",
        )
        session = SimpleNamespace(
            scalars=AsyncMock(
                return_value=SimpleNamespace(all=lambda: [registered])
            )
        )
        with patch(
            "app.api.routes.list_latest_readings",
            AsyncMock(return_value=[]),
        ):
            response = await routes.get_devices(
                session=session,
                operator=Operator(id=1, username="admin", role="Admin", password_hash="x"),
            )

        assert response.total == 1
        assert response.items[0].device_id == "new-device"
        assert response.items[0].latest_reading is None
        assert response.items[0].registration_status == "PENDING"

    asyncio.run(run())


def test_device_routes_return_consistent_404_for_unknown_devices():
    async def run():
        missing = AsyncMock(return_value=None)
        with (
            patch("app.api.routes.get_latest_reading", missing),
            patch("app.api.routes.list_device_telemetry", missing),
        ):
            session = SimpleNamespace(get=AsyncMock(return_value=None))
            calls = [
                routes.get_device("unknown", session=session),
                routes.get_device_latest("unknown", session=session),
                routes.get_device_telemetry(
                    "unknown",
                    session=session,
                    limit=50,
                    offset=0,
                ),
                routes.get_device_status("unknown", session=session),
            ]
            for call in calls:
                with pytest.raises(HTTPException) as error:
                    await call
                assert error.value.status_code == 404
                assert error.value.detail == {
                    "code": "device_not_found",
                    "device_id": "unknown",
                }

    asyncio.run(run())


def test_device_history_and_global_telemetry_include_pagination():
    async def run():
        readings = [make_reading()]
        session = object()
        with patch(
            "app.api.routes.list_device_telemetry",
            AsyncMock(return_value=(readings, 7)),
        ) as device_history, patch(
            "app.api.routes.list_telemetry",
            AsyncMock(return_value=(readings, 12)),
        ) as all_telemetry:
            history = await routes.get_device_telemetry(
                "device-1",
                session=session,
                limit=5,
                offset=10,
            )
            telemetry = await routes.get_telemetry(
                session=session,
                operator=Operator(id=1, username="admin", role="Admin", password_hash="x"),
                device_id="device-1",
                limit=5,
                offset=10,
            )

        device_history.assert_awaited_once_with(
            session,
            "device-1",
            limit=5,
            offset=10,
        )
        all_telemetry.assert_awaited_once_with(
            session,
            device_id="device-1",
            device_ids=None,
            limit=5,
            offset=10,
        )
        assert (history.total, history.limit, history.offset) == (7, 5, 10)
        assert (telemetry.total, telemetry.limit, telemetry.offset) == (12, 5, 10)
        assert history.items[0].id == telemetry.items[0].id == 1

    asyncio.run(run())


@pytest.mark.parametrize(
    ("age_seconds", "expected_status"),
    [(0, "online"), (301, "offline")],
)
def test_device_status_uses_configured_threshold(age_seconds, expected_status):
    async def run():
        reading = make_reading(
            recorded_at=datetime.now(timezone.utc)
            - timedelta(seconds=age_seconds)
        )
        with (
            patch(
                "app.api.routes.get_latest_reading",
                AsyncMock(return_value=reading),
            ),
            patch.object(
                routes.settings,
                "DEVICE_ONLINE_THRESHOLD_SECONDS",
                300,
            ),
        ):
            session = SimpleNamespace(get=AsyncMock(return_value=None))
            response = await routes.get_device_status(
                "device-1",
                session=session,
            )

        assert response.status == expected_status
        assert response.threshold_seconds == 300

    asyncio.run(run())


def test_pagination_constraints_are_exposed_in_openapi():
    operation = main.app.openapi()["paths"]["/api/telemetry"]["get"]
    parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}

    assert parameters["limit"]["schema"]["minimum"] == 1
    assert parameters["limit"]["schema"]["maximum"] == 500
    assert parameters["offset"]["schema"]["minimum"] == 0
