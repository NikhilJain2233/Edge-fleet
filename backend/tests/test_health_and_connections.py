import asyncio
from unittest.mock import AsyncMock, patch

from app.main import root


def test_root_route():
    response = asyncio.run(root())

    assert response["app"] == "EdgeFleet"


def test_health_reports_unavailable_dependencies():
    async def run():
        from app import main

        with (
            patch("app.main._check_redis", AsyncMock(side_effect=ConnectionError("down"))),
            patch("app.main._check_postgres", AsyncMock(side_effect=ConnectionError("down"))),
        ):
            response = await main.health()

        assert response.status_code == 503
        assert b'"status":"degraded"' in response.body

    asyncio.run(run())


def test_health_reports_ok_dependencies():
    async def run():
        from app import main

        with (
            patch("app.main._check_redis", AsyncMock()),
            patch("app.main._check_postgres", AsyncMock()),
        ):
            response = await main.health()

        assert response.status_code == 200
        assert b'"status":"ok"' in response.body

    asyncio.run(run())
