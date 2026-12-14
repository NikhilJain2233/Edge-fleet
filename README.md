# EdgeFleet

EdgeFleet is an open-source IoT platform designed to connect, monitor, and eventually control multiple hardware devices through one centralized backend.

## Overview

EdgeFleet currently provides a Python/MQTT ingestion pipeline and a small FastAPI health API. It demonstrates how ESP32 or simulated devices can publish telemetry to Mosquitto, how telemetry can be validated and buffered in Redis Streams, and how backend infrastructure can report its status.

The project is intended to scale toward device management for large fleets, but remote control and dashboard features are not implemented yet.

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
   PostgreSQL Worker [planned]
          |
          v
       FastAPI [health API implemented]
          |
          v
  React Dashboard [planned]
```

## Technology stack

- Python 3.12+ and FastAPI
- Pydantic and Pydantic Settings
- aiomqtt
- Redis Streams
- PostgreSQL and asyncpg
- SQLAlchemy async engine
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
| PostgreSQL telemetry worker | Planned |
| Persistent telemetry API | Planned |
| WebSockets | Planned |
| React dashboard | Planned |
| ESP32 firmware | Planned |
| Remote device control | Planned |

## Project structure

```text
backend/
  app/
    core/          Application configuration and shared clients
    models/        Pydantic data models
    services/      MQTT and Redis integrations
    main.py        FastAPI application
  tests/           pytest test suite
  requirements.txt Python dependencies
  .env.example     Safe environment template
infrastructure/
  mosquitto/       Mosquitto configuration
docker-compose.yml Local infrastructure services
```

## Prerequisites

- Python 3.12 or newer
- Docker Desktop or Docker Engine with Compose
- Git

## Installation

```powershell
git clone https://github.com/NikhilJain2233/Edge-fleet.git
cd Edge-fleet
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Update `backend/.env` and set a secure PostgreSQL password. The example values are placeholders, not production credentials.

## Environment configuration

| Variable | Purpose |
|---|---|
| `APP_NAME` | FastAPI application name |
| `APP_VERSION` | FastAPI application version |
| `DEBUG` | Debug mode |
| `REDIS_URL` | Redis connection URL |
| `DATABASE_URL` | Async SQLAlchemy PostgreSQL URL |
| `POSTGRES_PASSWORD` | PostgreSQL password used by Docker Compose |

Docker Compose additionally accepts optional `POSTGRES_USER` and `POSTGRES_DB` values.

## Running the infrastructure

Set `POSTGRES_PASSWORD` in the PowerShell environment or export it through another local environment mechanism, then start the services:

```powershell
$env:POSTGRES_PASSWORD = "replace-with-a-local-password"
docker compose up -d
docker compose ps
```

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

Implemented endpoints:

- `GET /` — application name and version
- `GET /health` — Redis and PostgreSQL status

## Future roadmap

- PostgreSQL telemetry ingestion worker
- Persisted device and telemetry APIs
- ESP32 example firmware
- Dashboard for live device status
- WebSocket real-time updates
- Authentication and authorization
- Containerized backend deployment
- Remote control commands and device provisioning

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Beginner-friendly changes are welcome, especially tests, documentation, MQTT integration, infrastructure, and dashboard planning.

## License status

No license has been selected. Until a license is explicitly added, the repository should be treated as all rights reserved.
