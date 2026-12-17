import asyncio
from unittest.mock import AsyncMock, patch

from app.services.telemetry_worker import process_telemetry_message


class FakeTransaction:
    def __init__(self, events, fail_commit=False):
        self.events = events
        self.fail_commit = fail_commit

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        if exc_type is None:
            if self.fail_commit:
                raise RuntimeError("database unavailable")
            self.events.append("commit")


class FakeSession:
    def __init__(self, events, fail_commit=False):
        self.events = events
        self.fail_commit = fail_commit

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None

    def begin(self):
        return FakeTransaction(self.events, self.fail_commit)

    def add(self, reading):
        self.events.append(reading)


def test_telemetry_is_persisted_before_acknowledgement():
    async def run():
        events = []
        mock_redis = AsyncMock()

        async def acknowledge(*args):
            events.append("ack")

        mock_redis.xack.side_effect = acknowledge
        with (
            patch(
                "app.services.telemetry_worker.AsyncSession",
                return_value=FakeSession(events),
            ),
            patch(
                "app.services.telemetry_worker.redis_client",
                mock_redis,
            ),
        ):
            persisted = await process_telemetry_message(
                "1760000000000-0",
                {
                    "device_id": "device-1",
                    "distance": "12.5",
                    "unit": "cm",
                },
            )

        assert persisted is True
        assert events[0].device_id == "device-1"
        assert events[0].distance == 12.5
        assert events[0].unit == "cm"
        assert events[0].recorded_at.isoformat() == "2025-10-09T08:53:20+00:00"
        assert events[1:] == ["commit", "ack"]
        mock_redis.xack.assert_awaited_once_with(
            "edgefleet:telemetry",
            "edgefleet-workers",
            "1760000000000-0",
        )

    asyncio.run(run())


def test_database_failure_leaves_message_unacknowledged():
    async def run():
        events = []
        mock_redis = AsyncMock()

        with (
            patch(
                "app.services.telemetry_worker.AsyncSession",
                return_value=FakeSession(events, fail_commit=True),
            ),
            patch(
                "app.services.telemetry_worker.redis_client",
                mock_redis,
            ),
        ):
            persisted = await process_telemetry_message(
                "1760000000000-0",
                {
                    "device_id": "device-1",
                    "distance": "12.5",
                    "unit": "cm",
                },
            )

        assert persisted is False
        mock_redis.xack.assert_not_awaited()

    asyncio.run(run())


def test_malformed_message_remains_unacknowledged():
    async def run():
        mock_redis = AsyncMock()

        with patch(
            "app.services.telemetry_worker.redis_client",
            mock_redis,
        ):
            persisted = await process_telemetry_message(
                "1760000000000-0",
                {"device_id": "device-1", "distance": "bad", "unit": "cm"},
            )

        assert persisted is False
        mock_redis.xack.assert_not_awaited()

    asyncio.run(run())
