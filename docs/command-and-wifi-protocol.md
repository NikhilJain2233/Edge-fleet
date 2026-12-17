# EdgeFleet Command and Wi-Fi Protocol (v1)

All MQTT messages are UTF-8 JSON. Command, acknowledgement, status, and
telemetry topics are scoped by the authenticated MQTT username:

```text
edgefleet/devices/{device_id}/telemetry
edgefleet/devices/{device_id}/status
edgefleet/devices/{device_id}/commands
edgefleet/devices/{device_id}/ack
```

The broker ACL, not a payload field, is the authority for device identity. A
device must use its registered device ID as its MQTT username and client ID.
Payload `device_id` values are still checked against the topic.

## Device setup and registration states

1. A newly registered device is `PENDING`; its MQTT identity is disabled.
2. The administrator receives a one-time provisioning token. It is not the
   MQTT password and expires after 24 hours.
3. During local setup, the owner selects a Wi-Fi network and submits the token
   over the device's unique WPA2 setup hotspot.
4. After the device reaches the configured API over HTTPS, it exchanges the
   token at `POST /api/device-auth/claim`. The response contains the one-time
   MQTT password, which the device stores locally and never reports back.
5. A device status event over its own authenticated MQTT connection changes
   the registry state to `ACTIVE`. Wi-Fi connectivity alone does not activate
   the device.

Use an HTTPS API URL and a broker TLS listener outside isolated local
development. Configure the ESP32 CA trust anchor before provisioning. The
backend must be configured with a reachable `MQTT_PUBLIC_HOST` and
`MQTT_PUBLIC_PORT`; `localhost` is not reachable from an ESP32.

## Local Wi-Fi setup

The local setup page submits:

```json
{
  "protocol_version": 1,
  "ssid": "shop-floor",
  "password": "<submitted once>",
  "provisioning_token": "<one-time EdgeFleet token>"
}
```

The password is only in the local request and the device's temporary memory.
The device tests the network before replacing the previous saved Wi-Fi
credentials. Failed connection attempts retain the old values and leave the
setup portal available.

The Arduino example stores Wi-Fi and MQTT credentials using ESP32 `Preferences`.
For production, build and provision the board with ESP-IDF NVS encryption and
flash encryption enabled. The sketch does not enable or burn eFuses; those
irreversible hardware security steps must be performed and verified for the
specific board outside this repository.

## Remote Wi-Fi configuration

Only an authenticated Admin may issue `configure_wifi`. The request contains
the SSID and password, but the database command history stores only the SSID.
The password is sent only in the command MQTT message, is not logged, and is
not returned by command/history APIs. The command carries an expiry epoch and
is not automatically retried.

```json
{
  "protocol_version": 1,
  "command_id": "UUID",
  "device_id": "esp32-001",
  "action": "configure_wifi",
  "payload": {
    "ssid": "shop-floor",
    "password": "<secret>"
  },
  "expires_at_epoch": 1797441600
}
```

The device publishes `RECEIVED` and `EXECUTING` before changing networks. It
keeps the previous saved credentials until the new network and MQTT connection
are confirmed. If the attempt fails, it reconnects with the old credentials and
publishes `FAILED`; if rollback also fails, it enters local setup recovery.
`SUCCESS` is sent only after MQTT reconnection.

## Other command types

The server registry permits only:

| Action | Payload | Policy |
|---|---|---|
| `led` | `{"state":"ON"}` or `{"state":"OFF"}` | Admin/assigned Operator |
| `set_interval` | `{"interval_ms":1000..3600000}` | Admin/assigned Operator |
| `restart` | `{}` | Admin only; success after reconnect |
| `configure_sensor` | `{"sensor":"ultrasonic","interval_ms":1000..3600000}` | Admin/assigned Operator |
| `configure_wifi` | `{"ssid":"...","password":"..."}` | Admin only; no bulk/retry |

Unknown actions and unsupported sensor configurations are rejected. Devices
must reject expired commands and unknown actions even when the server validates
them.

## Acknowledgements and status events

```json
{
  "protocol_version": 1,
  "command_id": "UUID",
  "device_id": "esp32-001",
  "status": "SUCCESS",
  "timestamp": "2026-12-16T12:00:00Z",
  "result": {"led_state": "ON"},
  "error": null
}
```

Acknowledgement transitions are `PUBLISHED -> RECEIVED -> EXECUTING ->
SUCCESS|FAILED`. Duplicate events are idempotent. Late terminal acknowledgments
are retained as events without changing a terminal command status. Restart
acceptance is acknowledged before reboot; after reconnect the device confirms
recovery with `SUCCESS`.

The device publishes a status event after MQTT authentication and on Wi-Fi
connectivity changes:

```json
{
  "protocol_version": 1,
  "device_id": "esp32-001",
  "status": "wifi_connected",
  "firmware_version": "0.1.0",
  "ssid": "shop-floor",
  "rssi_dbm": -58,
  "timestamp": "2026-12-16T12:00:00Z"
}
```

Do not include Wi-Fi passwords, MQTT passwords, provisioning tokens, or other
secrets in acknowledgements, telemetry, status events, or logs.

## Local verification and limitations

`backend/tests` exercises server validation, authorization primitives, lifecycle
updates, duplicate/late acknowledgements, and secret redaction. Broker ACL
verification must be run against the secured Mosquitto service with two
different device identities. No physical ESP32 is included in this repository;
build, captive-portal behavior, recovery, flash security, and hardware command
execution require validation on the intended board before operational use.
