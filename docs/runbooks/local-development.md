# Local Development Runbook

## 1. Prerequisites

- **Python**: 3.13.5 (`C:\Users\mhdab\AppData\Local\Programs\Python\Python313\python.exe`)
- **Docker & Docker Compose** (optional for Stage 2 unit/API tests; required for PostgreSQL, ClickHouse, Prometheus, and OTel Collector containers)

## 2. Backend Virtual Environment Setup

From the repository root (`D:\Simpson\Antigravity\Nexus`):

```powershell
# Create virtual environment with Python 3.13.5
& "C:\Users\mhdab\AppData\Local\Programs\Python\Python313\python.exe" -m venv services/api/.venv

# Install dependencies without filling C: pip cache
services/api/.venv/Scripts/python.exe -m pip install --no-cache-dir -r services/api/requirements.txt
```

## 3. Environment Configuration

Copy `.env.example` to `.env` and replace placeholder passwords/secrets:

```powershell
Copy-Item .env.example .env
```

Never commit `.env` to Git.

## 4. Running Automated Tests (Isolated SQLite)

```powershell
Set-Location services/api
.\.venv\Scripts\python.exe -m pytest -v
```

## 5. Running the API Server Locally

With `DATABASE_URL` (or `POSTGRES_*` variables) configured in `.env`:

```powershell
Set-Location services/api
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open `http://127.0.0.1:8000/docs` for Swagger UI, `http://127.0.0.1:8000/health` for liveness, and `http://127.0.0.1:8000/ready` for readiness.

## 6. Optional Infrastructure via Docker Compose

All services in `infrastructure/docker/docker-compose.yml` use explicit profiles so nothing heavy starts unintentionally:

```powershell
# Start only PostgreSQL
docker compose --env-file .env -f infrastructure/docker/docker-compose.yml --profile postgres up -d

# Start multiple profiles when needed
docker compose --env-file .env -f infrastructure/docker/docker-compose.yml --profile postgres --profile prometheus --profile otel up -d
```

