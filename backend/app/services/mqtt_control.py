import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import aiomqtt

from app.core.config import settings


logger = logging.getLogger(__name__)
CONTROL_TOPIC = "$CONTROL/dynamic-security/v1"
CONTROL_RESPONSE_TOPIC = f"{CONTROL_TOPIC}/response"
DEVICE_ROLE = "edgefleet-device"
BACKEND_ROLE = "edgefleet-backend"

MessageHandler = Callable[[str, bytes], Awaitable[None]]


class DynamicSecurityManager:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return bool(settings.MQTT_DYNSEC_USERNAME and settings.MQTT_DYNSEC_PASSWORD)

    async def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        if not self.configured:
            raise RuntimeError("Mosquitto Dynamic Security credentials are not configured")

        request_id = str(uuid.uuid4())
        payload = {
            "commands": [command],
            "correlationData": request_id,
        }
        async with self._lock:
            async with aiomqtt.Client(
                hostname=settings.MQTT_HOST,
                port=settings.MQTT_PORT,
                username=settings.MQTT_DYNSEC_USERNAME,
                password=settings.MQTT_DYNSEC_PASSWORD,
                tls_context=_tls_context(),
            ) as client:
                await client.subscribe(CONTROL_RESPONSE_TOPIC, qos=1)
                await client.publish(
                    CONTROL_TOPIC,
                    json.dumps(payload, separators=(",", ":")),
                    qos=1,
                )
                try:
                    async with asyncio.timeout(
                        settings.MQTT_COMMAND_PUBLISH_TIMEOUT_SECONDS
                    ):
                        async for message in client.messages:
                            response = json.loads(message.payload.decode("utf-8"))
                            result = _extract_control_response(response)
                            if result is None:
                                continue
                            if _response_error(result):
                                raise RuntimeError(_response_error(result))
                            return result
                except TimeoutError as exc:
                    raise TimeoutError("Mosquitto Dynamic Security request timed out") from exc
        raise RuntimeError("Mosquitto Dynamic Security returned no response")

    async def ensure_backend_access(self) -> None:
        if not self.configured:
            if settings.MQTT_ALLOW_ANONYMOUS_DEV:
                logger.warning("MQTT Dynamic Security is disabled for local development")
                return
            raise RuntimeError("Mosquitto Dynamic Security credentials are required")

        try:
            await self.execute({"command": "deleteClient", "username": "democlient"})
        except RuntimeError as exc:
            if "not found" not in str(exc).lower():
                raise

        await self._ensure_role(
            DEVICE_ROLE,
            [
                ("publishClientSend", "edgefleet/devices/%u/telemetry"),
                ("publishClientSend", "edgefleet/devices/%u/status"),
                ("publishClientSend", "edgefleet/devices/%u/ack"),
                ("subscribePattern", "edgefleet/devices/%u/commands"),
                ("publishClientReceive", "edgefleet/devices/%u/commands"),
            ],
        )
        await self._ensure_role(
            BACKEND_ROLE,
            [
                ("publishClientSend", "edgefleet/devices/+/commands"),
                ("subscribePattern", "edgefleet/devices/+/telemetry"),
                ("subscribePattern", "edgefleet/devices/+/status"),
                ("subscribePattern", "edgefleet/devices/+/ack"),
                ("publishClientReceive", "edgefleet/devices/+/telemetry"),
                ("publishClientReceive", "edgefleet/devices/+/status"),
                ("publishClientReceive", "edgefleet/devices/+/ack"),
            ],
        )
        for acl_type in (
            "publishClientSend",
            "publishClientReceive",
            "subscribe",
            "unsubscribe",
        ):
            await self.execute(
                {
                    "command": "setDefaultACLAccess",
                    "acls": [{"acltype": acl_type, "allow": False}],
                }
            )

        if not settings.MQTT_BACKEND_USERNAME or not settings.MQTT_BACKEND_PASSWORD:
            raise RuntimeError(
                "Backend MQTT service credentials are required with Dynamic Security"
            )
        await self._ensure_backend_client()

    async def create_device(self, device_id: str, password: str) -> None:
        if not self.configured:
            return
        try:
            await self.execute(
                {
                    "command": "createClient",
                    "username": device_id,
                    "clientid": device_id,
                    "password": password,
                    "roles": [{"rolename": DEVICE_ROLE, "priority": 1}],
                }
            )
        except RuntimeError as exc:
            if "already exists" not in str(exc).lower():
                raise
            raise RuntimeError("Device MQTT identity already exists") from exc
        await self.execute({"command": "disableClient", "username": device_id})

    async def enable_device(self, device_id: str) -> None:
        if self.configured:
            await self.execute({"command": "enableClient", "username": device_id})

    async def suspend_device(self, device_id: str) -> None:
        if self.configured:
            await self.execute({"command": "disableClient", "username": device_id})

    async def revoke_device(self, device_id: str) -> None:
        if self.configured:
            await self.execute({"command": "deleteClient", "username": device_id})

    async def rotate_device_password(self, device_id: str, password: str) -> None:
        if self.configured:
            await self.execute({"command": "setClientPassword", "username": device_id, "password": password})

    async def _ensure_role(
        self,
        role_name: str,
        acls: list[tuple[str, str]],
    ) -> None:
        try:
            await self.execute(
                {
                    "command": "createRole",
                    "rolename": role_name,
                    "acls": [
                        {
                            "acltype": acl_type,
                            "topic": topic,
                            "allow": True,
                            "priority": 10,
                        }
                        for acl_type, topic in acls
                    ],
                }
            )
        except RuntimeError as exc:
            if "already exists" not in str(exc).lower():
                raise

    async def _ensure_backend_client(self) -> None:
        try:
            await self.execute(
                {
                    "command": "createClient",
                    "username": settings.MQTT_BACKEND_USERNAME,
                    "password": settings.MQTT_BACKEND_PASSWORD,
                    "roles": [{"rolename": BACKEND_ROLE, "priority": 10}],
                }
            )
        except RuntimeError as exc:
            if "already exists" not in str(exc).lower():
                raise
            await self.execute(
                {
                    "command": "setClientPassword",
                    "username": settings.MQTT_BACKEND_USERNAME,
                    "password": settings.MQTT_BACKEND_PASSWORD,
                }
            )


class MqttGateway:
    def __init__(self, message_handler: MessageHandler) -> None:
        self._message_handler = message_handler
        self._client: aiomqtt.Client | None = None
        self._ready = asyncio.Event()
        self._publish_lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return self._ready.is_set()

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                async with aiomqtt.Client(
                    hostname=settings.MQTT_HOST,
                    port=settings.MQTT_PORT,
                    username=settings.MQTT_BACKEND_USERNAME or None,
                    password=settings.MQTT_BACKEND_PASSWORD or None,
                    tls_context=_tls_context(),
                ) as client:
                    self._client = client
                    await client.subscribe("edgefleet/devices/+/ack", qos=1)
                    await client.subscribe("edgefleet/devices/+/status", qos=1)
                    self._ready.set()

                    async def consume_messages() -> None:
                        async for message in client.messages:
                            await self._message_handler(
                                str(message.topic),
                                bytes(message.payload),
                            )

                    reader_task = asyncio.create_task(consume_messages())
                    stop_task = asyncio.create_task(stop_event.wait())
                    done, pending = await asyncio.wait(
                        (reader_task, stop_task),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    for task in done:
                        if task is reader_task:
                            task.result()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("MQTT command gateway connection failed")
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=1)
                except asyncio.TimeoutError:
                    continue
            finally:
                self._ready.clear()
                self._client = None

    async def publish_command(
        self,
        device_id: str,
        command: dict[str, Any],
    ) -> None:
        deadline = settings.MQTT_COMMAND_PUBLISH_TIMEOUT_SECONDS
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=deadline)
        except asyncio.TimeoutError as exc:
            raise ConnectionError("MQTT command gateway is unavailable") from exc

        async with self._publish_lock:
            client = self._client
            if client is None or not self._ready.is_set():
                raise ConnectionError("MQTT command gateway disconnected")
            await client.publish(
                f"edgefleet/devices/{device_id}/commands",
                json.dumps(command, separators=(",", ":")),
                qos=1,
                retain=False,
            )


def _extract_control_response(payload: dict[str, Any]) -> dict[str, Any] | None:
    responses = payload.get("responses")
    if isinstance(responses, list) and responses:
        result = responses[0]
        return result if isinstance(result, dict) else None
    return payload if isinstance(payload, dict) else None


def _response_error(response: dict[str, Any]) -> str | None:
    error = response.get("error")
    if error in (None, 0, "0", False):
        return None
    message = response.get("errorString") or response.get("message") or str(error)
    return str(message)


def _tls_context():
    if not settings.MQTT_TLS:
        return None
    import ssl

    return ssl.create_default_context(cafile=settings.MQTT_CA_FILE or None)
