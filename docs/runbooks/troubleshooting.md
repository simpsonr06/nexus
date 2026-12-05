# Troubleshooting Runbook

## 1. `GET /ready` returns `503 Service Unavailable`

- **`"database": "not_configured"`**: Neither `DATABASE_URL` nor all required `POSTGRES_*` (`POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`) environment variables are set. Copy `.env.example` to `.env` or export `DATABASE_URL`.
- **`"database": "unavailable"`**: Configuration is present, but `SELECT 1` failed. Verify PostgreSQL is running (`docker compose ... ps`), credentials match `.env`, and port `5432` is reachable on `127.0.0.1`.

## 2. Docker Daemon Permission / Unavailable Errors

If `docker info` or `docker ps` reports:
`permission denied while trying to connect to the docker API at npipe:////./pipe/docker_engine`
or `Access is denied` on `~/.docker/config.json`:

- Ensure **Docker Desktop** is started and running under your Windows user session.
- If running from a restricted/sandboxed shell, run Docker commands from a standard PowerShell terminal outside the sandbox.
- Do not loosen Docker socket permissions or run containers as privileged workarounds.

## 3. Python 3.14 Wheel / Build Failures

The machine has both Python 3.14.3 and Python 3.13.5 installed. Always create `services/api/.venv` with Python 3.13.5 (`C:\Users\mhdab\AppData\Local\Programs\Python\Python313\python.exe`) to avoid source-compilation failures on `pydantic-core` or `psycopg`.

## 4. Alembic Fails with "No database URL configured"

Ensure `DATABASE_URL` or `POSTGRES_*` variables are exported in your shell or present in `.env` when running `alembic upgrade head` from `services/api/`.

