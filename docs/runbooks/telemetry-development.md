# Telemetry Development Runbook

## 1. Install Sample App Dependencies

Using the existing Python 3.13.5 virtual environment:

```powershell
services/api/.venv/Scripts/python.exe -m pip install --no-cache-dir -r services/sample_app/requirements.txt
```

## 2. Start Infrastructure (PostgreSQL, ClickHouse, Prometheus, OTel Collector)

Ensure `.env` exists (`Copy-Item .env.example .env`):

```powershell
docker compose --env-file .env -f infrastructure/docker/docker-compose.yml --profile telemetry up -d --wait
```

Verify Collector configuration:

```powershell
docker exec nexus-otel-collector /otelcol-contrib validate --config=/etc/otelcol/config.yaml
```

## 3. Run the Instrumented Sample Service

```powershell
Set-Location services/sample_app
..\api\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

Generate sample requests:
- `GET http://127.0.0.1:8010/demo/health`
- `GET http://127.0.0.1:8010/demo/products`
- `POST http://127.0.0.1:8010/demo/orders` (`{"product_id": "prod-1", "quantity": 2}`)
- `GET http://127.0.0.1:8010/demo/orders/{order_id}`

## 4. Query Telemetry via NEXUS API

Start NEXUS API on port `8000` (from `services/api/`):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Query endpoints:
- `GET /api/v1/telemetry/overview?window_minutes=60`
- `GET /api/v1/telemetry/services?window_minutes=60`
- `GET /api/v1/telemetry/traces?service_name=nexus-demo-store&limit=20`
- `GET /api/v1/telemetry/traces/{trace_id}`
- `GET /api/v1/telemetry/metrics`

## 5. Run Tests

```powershell
# Unit & API tests (isolated)
services/api/.venv/Scripts/python.exe -m pytest services/api/tests services/sample_app/tests -v

# Live end-to-end telemetry acceptance test (requires running Docker telemetry profile)
$env:NEXUS_RUN_E2E="1"; services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_telemetry_e2e.py -v
```

