# EdgeFleet

EdgeFleet is an IoT platform for registering, monitoring, and issuing allowlisted commands to authorized devices.

## Overview

EdgeFleet provides a Python/MQTT telemetry pipeline, FastAPI APIs, a React dashboard, and a separate authenticated command pipeline. Device, operator, command, and telemetry records use the existing PostgreSQL engine; telemetry buffering uses the existing Redis Stream.

The project is intended to scale toward authorized device management for large fleets.

## Problem statement

Hardware deployments often generate telemetry across many devices and protocols. EdgeFleet explores a centralized architecture that separates MQTT ingestion, buffered event delivery, persistent storage, and API access.

## Project motivation

The project is a foundation for learning and building IoT backend systems while keeping brokers, consumers, databases, and API services independently deployable.

## Key features

- MQTT subscription for device telemetry topics
- Pydantic validation of incoming telemetry
- Redis Streams publishing for valid telemetry
- Rejection of malformed JSON and invalid telemetry
- FastAPI health and root endpoints
- Authenticated device and telemetry APIs
- Local JWT roles, device assignments, and command audit records
- Mosquitto Dynamic Security device identities and topic ACLs
- Allowlisted LED, reporting interval, restart, sensor, and Wi-Fi commands
- Bounded bulk command execution and idempotency
- Arduino-ESP32 onboarding and command protocol example
- Redis and PostgreSQL dependency health checks
- Docker Compose infrastructure for Mosquitto, Redis, and PostgreSQL

## Architecture

```text
ESP32 / Simulated Devices
          |
          | MQTT
          v
    Mosquitto Broker
          |
          v
    Python Subscriber
          |
          | Pydantic validation
          v
      Redis Streams
          |
          v
   PostgreSQL Telemetry Worker
          |
          v
       FastAPI [telemetry + device APIs]
          |
          v
  React Operations Dashboard
```

The command path is separate from the Redis telemetry stream. Each device may
publish telemetry, status, and acknowledgements only to its own MQTT topics and
subscribe only to its own command topic. Command records are persisted before
publication and acknowledgement transitions are validated and audited.

## Technology stack

- Python 3.12+ and FastAPI
- Pydantic and Pydantic Settings
- aiomqtt
- Redis Streams
- PostgreSQL and asyncpg
- SQLAlchemy async engine
- React, TypeScript, and Vite
- Mosquitto
- Docker Compose
- pytest

## Current implementation status

| Area | Status |
|---|---|
| MQTT subscriber | Implemented |
| Telemetry Pydantic model | Implemented |
| Redis Streams publishing | Implemented |
| FastAPI health endpoints | Implemented |
| Redis/PostgreSQL connection checks | Implemented |
| Automated health and telemetry tests | Implemented |
| PostgreSQL telemetry worker | Implemented |
| Persistent telemetry API | Implemented |
| WebSockets | Planned |
| React dashboard | Implemented |
| Operator JWT/RBAC and device assignments | Implemented; deployment secrets must be configured |
| Device registry and one-time credential claim | Implemented; requires Dynamic Security |
| Command lifecycle, acknowledgement, timeout, and audit | Implemented; broker/hardware checks below |
| Bounded bulk commands with idempotency | Implemented |
| Mosquitto Dynamic Security ACL configuration | Implemented; live broker verification required |
| Arduino-ESP32 provisioning/command example | Added; not physically tested |
| Remote Wi-Fi configuration | Protocol/example added; hardware and rollback unverified |

## Project structure

```text
backend/
  app/
    core/          Configuration, shared clients, and token/secret helpers
    models/        Pydantic and SQLAlchemy models
    services/      MQTT, Redis, telemetry, and command processing
    api/           Telemetry, device, authentication, and command routes
    main.py        FastAPI application and worker lifecycle
  tests/           pytest test suite
  requirements.txt Python dependencies
  .env.example     Safe environment template
infrastructure/
  mosquitto/       Local Mosquitto Dynamic Security configuration
firmware/esp32/    Arduino example (physical validation required)
docs/              Command and Wi-Fi protocol v1
docker-compose.yml Local infrastructure services
frontend/          React monitoring dashboard
```

## Prerequisites

- Python 3.12 or newer
- Node.js 20.19+ or 22.12+
- Docker Desktop or Docker Engine with Compose
- Git

## Installation

```powershell
git clone https://github.com/NikhilJain2233/Edge-fleet.git
cd Edge-fleet
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
cd frontend
npm install
cd ..
Copy-Item backend\.env.example backend\.env
```

Update `backend/.env` and replace every placeholder. Generate a JWT key with
`py -c "import secrets; print(secrets.token_hex(32))"` and a provisioning
encryption key with
`py -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
Set a unique bootstrap Admin password, a separate backend MQTT service
password, and the same Dynamic Security admin password in the Compose
environment and `backend/.env`. Never commit either `.env` file.

## Environment configuration

| Variable | Purpose |
|---|---|
| `APP_NAME` | FastAPI application name |
| `APP_VERSION` | FastAPI application version |
| `DEBUG` | Debug mode |
| `REDIS_URL` | Redis connection URL |
| `DATABASE_URL` | Async SQLAlchemy PostgreSQL URL |
| `DEVICE_ONLINE_THRESHOLD_SECONDS` | Seconds since the latest reading before a device is offline (default: `300`) |
| `DEVICE_HEARTBEAT_INTERVAL_SECONDS` / `DEVICE_OFFLINE_THRESHOLD_SECONDS` | Device status heartbeat defaults: 30s / 90s |
| `COMMAND_ACK_TIMEOUT_SECONDS` / `COMMAND_RECOVERY_TIMEOUT_SECONDS` | Command and restart recovery timeouts |
| `COMMAND_MAX_BULK_DEVICES` / `COMMAND_BULK_CONCURRENCY` | Bulk safety limits (defaults: 100 / 10) |
| `JWT_SECRET_KEY` | Required signing secret for local operator JWTs |
| `BOOTSTRAP_ADMIN_USERNAME` / `BOOTSTRAP_ADMIN_PASSWORD` | Creates the first Admin only when that username does not exist |
| `PROVISIONING_ENCRYPTION_KEY` | Fernet key for short-lived encrypted MQTT provisioning secrets |
| `MQTT_DYNSEC_USERNAME` / `MQTT_DYNSEC_PASSWORD` | Separate Mosquitto Dynamic Security administrative identity |
| `MQTT_BACKEND_USERNAME` / `MQTT_BACKEND_PASSWORD` | Narrowly scoped backend MQTT service identity |
| `MQTT_PUBLIC_HOST` / `MQTT_PUBLIC_PORT` / `MQTT_PUBLIC_TLS` | Broker address delivered during device provisioning |
| `MQTT_TLS` / `MQTT_CA_FILE` | TLS settings for backend MQTT clients |
| `MQTT_ALLOW_ANONYMOUS_DEV` | Must remain false except for isolated development |
| `POSTGRES_PASSWORD` | PostgreSQL password used by Docker Compose |

Docker Compose additionally accepts optional `POSTGRES_USER` and `POSTGRES_DB` values.

## Running the infrastructure

Set unique local Compose secrets before starting infrastructure. Mosquitto
Dynamic Security is enabled, anonymous access is disabled, and the MQTT port
is bound to localhost for local development:

```powershell
$env:POSTGRES_PASSWORD = "replace-with-a-local-password"
$env:MOSQUITTO_DYNSEC_PASSWORD = "replace-with-a-unique-strong-secret"
docker compose up -d
docker compose ps
```

The upstream `eclipse-mosquitto:2` image was verified as Mosquitto 2.1.4 and
contains `mosquitto_dynamic_security.so`. Dynamic Security creates its admin
identity on first start and persists its configuration in `mqtt_data`. The
backend removes the default demo client, denies unmatched ACLs, and provisions
the scoped device/backend roles. Keep the admin identity restricted to backend
management.

The local listener is plaintext but loopback-only. Before LAN/Internet use,
configure a broker TLS listener with valid certificates, set `MQTT_TLS=True`
and `MQTT_PUBLIC_TLS=True`, and use a reachable `MQTT_PUBLIC_HOST`. The sample
firmware requires the correct CA trust anchor.

Stop them with:

```powershell
docker compose down
```

## Running the backend

From the repository root:

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://localhost:8000/docs` for Swagger UI and `http://localhost:8000/health` for dependency status.

On startup, the backend creates tables if needed and starts the Redis
consumer-group worker, command timeout worker, and MQTT acknowledgement/status
gateway. Valid telemetry is committed before Redis acknowledgement. The
Dynamic Security admin and backend service settings in `backend/.env` must
match the broker.

The first configured Admin is created from bootstrap settings. Sign in at
`POST /api/auth/token` with JSON `{"username":"...","password":"..."}`.
The dashboard keeps the token in memory only, so a page reload requires
sign-in again. Admins create Operator/Viewer accounts at
`POST /api/auth/operators` and assign devices using device assignment routes.

## Running the dashboard

Copy `frontend\.env.example` to `frontend\.env.local` if you need to change the
API settings. By default, Vite proxies `/api` requests to
`http://127.0.0.1:8000`; set `VITE_API_BASE_URL` when the frontend is served
through a same-origin reverse proxy or a backend configured to allow its origin.

```powershell
cd frontend
npm run dev
```

Open the Vite URL (usually `http://localhost:5173`). The dashboard polls FastAPI
every 15 seconds, supports the Admin/Operator/Viewer roles, and displays
registered devices before their first telemetry reading. Restart and Wi-Fi
configuration controls are Admin-only.

Run the MQTT subscriber in a separate terminal:

```powershell
cd backend
..\.venv\Scripts\python.exe -m app.services.mqtt_subscriber
```

## Testing MQTT telemetry

Publish a valid message to Mosquitto:

```powershell
docker exec edgefleet-mqtt mosquitto_pub -h localhost -t edgefleet/devices/device-001/telemetry -m "{\"distance\":12.5,\"unit\":\"cm\"}"
```

Inspect valid Redis data:

```powershell
docker exec edgefleet-redis redis-cli XRANGE edgefleet:telemetry - +
```

Malformed JSON or telemetry with zero, negative, or non-numeric distance should be logged and rejected.

## API documentation

FastAPI exposes interactive OpenAPI documentation at `/docs` and the OpenAPI schema at `/openapi.json`.

Implemented endpoints (protected routes require a Bearer access token):

- `GET /` — application name and version
- `GET /health` — Redis and PostgreSQL status
- `GET /api/devices` — discovered devices and latest readings
- `GET /api/devices/{device_id}` — device details
- `GET /api/devices/{device_id}/latest` — latest reading
- `GET /api/devices/{device_id}/telemetry?limit=50&offset=0` — device history
- `GET /api/devices/{device_id}/status` — online status using the configured threshold
- `GET /api/telemetry?device_id=...&limit=50&offset=0` — telemetry across devices
- `POST /api/auth/token` — obtain a local JWT
- `POST /api/auth/operators` — Admin creates an operator
- `POST /api/devices` — Admin registers a device and receives a one-time claim token
- `POST /api/device-auth/claim` — device exchanges its one-time token for MQTT credentials
- `GET /api/managed-devices` — registered devices and Wi-Fi status
- `GET /api/metrics` — assignment-scoped device/command metrics
- `POST /api/devices/{device_id}/commands` — persist and publish an allowlisted command
- `GET /api/commands/{command_id}` and `GET /api/devices/{device_id}/commands` — command lifecycle/history
- `GET /api/commands/{command_id}/events` — acknowledgement event history
- `POST /api/commands/{command_id}/cancel` — safe cancellation; published commands cannot be withdrawn
- `POST /api/commands/bulk` / `GET /api/commands/bulk/{bulk_id}` — idempotent bounded bulk operation
- `POST /api/devices/{device_id}/suspend`, `/resume`, credential rotation, and `DELETE /api/devices/{device_id}` — Admin device lifecycle actions

## Future roadmap

- WebSocket real-time updates
- Production TLS listener and secret-manager integration
- Device provisioning/credential-rotation UX and fleet bulk-operation UX
- Physical ESP32 security, provisioning, rollback, and hardware command validation

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Beginner-friendly changes are welcome, especially tests, documentation, MQTT integration, infrastructure, and dashboard planning.

## Command and Wi-Fi protocol

The versioned MQTT messages, supported commands, lifecycle, local Wi-Fi setup,
rollback behavior, and hardware-verification limitations are documented in
[docs/command-and-wifi-protocol.md](docs/command-and-wifi-protocol.md). The
Arduino example is under [firmware/esp32](firmware/esp32). Configure its CA
trust anchor and enable/verify ESP32 NVS and flash encryption for the actual
board before storing production credentials. Physical hardware testing has not
been performed.

## License status

No license has been selected. Until a license is explicitly added, the repository should be treated as all rights reserved.
