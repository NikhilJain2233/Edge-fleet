# Contributing to EdgeFleet

Thank you for helping improve EdgeFleet. Please keep changes focused, testable, and consistent with the implemented architecture.

## Fork and clone

1. Fork the repository on GitHub.
2. Clone your fork locally.
3. Add the upstream repository:

```powershell
git remote add upstream https://github.com/NikhilJain2233/Edge-fleet.git
```

## Development setup

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Start the local infrastructure and set a local PostgreSQL password:

```powershell
$env:POSTGRES_PASSWORD = "replace-with-a-local-password"
docker compose up -d
```

Never commit `backend/.env` or real credentials.

## Create a branch

```powershell
git switch -c feature/short-description
```

Use focused names such as `feature/mqtt-validation` or `fix/health-response`.

## Coding expectations

- Follow existing Python and Pydantic patterns.
- Preserve the shared Redis and database clients in `app/core/connections.py`.
- Add clear exception handling around external services.
- Keep MQTT, Redis, database, and API responsibilities separate.
- Prefer focused test cases over broad integration mocks.
- Do not add secrets or generated environments to commits.
- Update documentation when behavior or setup changes.

## Running tests

From the repository root:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -q
```

You can also validate Docker Compose:

```powershell
docker compose config
```

## Useful contribution areas

- ESP32 firmware examples
- Python backend modules
- FastAPI APIs
- MQTT integration
- Redis Streams
- PostgreSQL ingestion
- React dashboard development
- Automated testing
- Documentation

## Submitting a pull request

1. Sync the main branch and rebase or merge upstream changes.
2. Run the relevant tests.
3. Commit with a clear, specific message.
4. Push to your fork.
5. Open a pull request against `main`.
6. Explain the problem, implementation, and verification steps.

## Bug reports

Include:

- A clear problem description
- Reproduction steps
- Expected and actual behavior
- Python and Docker versions
- Relevant logs with secrets removed
- The smallest sample payload or configuration needed to reproduce the issue
