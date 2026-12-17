import asyncio
from datetime import datetime, timezone
from unittest.mock import patch

from app.core import security
from app.models.command import CommandEvent, DeviceCommand
from app.schemas.control import CommandAcknowledgement
from app.services.command_processor import process_acknowledgement
from app.services.command_registry import InvalidCommand, validate_command


class FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None


class FakeSession:
    def __init__(self, command):
        self.command = command
        self.events = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None

    def begin(self):
        return FakeTransaction()

    async def get(self, model, command_id):
        return self.command if command_id == self.command.command_id else None

    async def scalar(self, _statement):
        return next(iter(self.events), None)

    def add(self, event):
        self.events.append(event)


def test_secret_hashing_and_access_token_verification():
    stored_hash = security.hash_secret("device-provisioning-token")
    assert security.verify_secret("device-provisioning-token", stored_hash)
    assert not security.verify_secret("wrong-token", stored_hash)

    with patch.object(security.settings, "JWT_SECRET_KEY", "x" * 48):
        token = security.create_access_token("7", "Admin")
        claims = security.decode_access_token(token)

    assert claims["sub"] == "7"
    assert claims["role"] == "Admin"


def test_command_registry_rejects_bad_ranges_and_extra_fields():
    public, wire = validate_command("led", {"state": "ON"})
    assert public == wire == {"state": "ON"}

    for action, payload in (
        ("set_interval", {"interval_ms": 500}),
        ("configure_sensor", {"sensor": "unsupported", "interval_ms": 2000}),
        ("restart", {"delay": 1}),
    ):
        try:
            validate_command(action, payload)
        except InvalidCommand:
            continue
        raise AssertionError(f"{action} accepted an invalid payload")


def test_wifi_payload_is_redacted_from_persisted_command_history():
    public, wire = validate_command(
        "configure_wifi",
        {"ssid": "shop-floor", "password": "do-not-persist-this"},
    )

    assert public == {"ssid": "shop-floor"}
    assert wire == {
        "ssid": "shop-floor",
        "password": "do-not-persist-this",
    }


def test_acknowledgement_updates_lifecycle_and_redacts_secrets():
    async def run():
        command = DeviceCommand(
            command_id="cmd-1",
            device_id="esp32-001",
            operator_id=1,
            action="led",
            payload={"state": "ON"},
            status="PUBLISHED",
            expires_at=datetime.now(timezone.utc),
        )
        session = FakeSession(command)
        acknowledgement = CommandAcknowledgement(
            command_id="cmd-1",
            device_id="esp32-001",
            status="SUCCESS",
            timestamp=datetime.now(timezone.utc),
            result={"led_state": "ON", "password": "must-not-be-recorded"},
        )

        with patch(
            "app.services.command_processor.SessionFactory",
            return_value=session,
        ):
            accepted = await process_acknowledgement(acknowledgement)

        assert accepted
        assert command.status == "SUCCESS"
        assert command.completed_at is not None
        assert session.events[0].payload["result"] == {"led_state": "ON"}

    asyncio.run(run())


def test_late_acknowledgement_is_recorded_without_changing_terminal_state():
    async def run():
        command = DeviceCommand(
            command_id="cmd-2",
            device_id="esp32-001",
            operator_id=1,
            action="restart",
            payload={},
            status="TIMEOUT",
            expires_at=datetime.now(timezone.utc),
        )
        session = FakeSession(command)
        acknowledgement = CommandAcknowledgement(
            command_id="cmd-2",
            device_id="esp32-001",
            status="SUCCESS",
            timestamp=datetime.now(timezone.utc),
            result={"recovered": True},
        )

        with patch(
            "app.services.command_processor.SessionFactory",
            return_value=session,
        ):
            accepted = await process_acknowledgement(acknowledgement)

        assert accepted
        assert command.status == "TIMEOUT"
        assert len(session.events) == 1
        assert isinstance(session.events[0], CommandEvent)

    asyncio.run(run())
