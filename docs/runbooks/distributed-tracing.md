# Distributed Tracing Runbook

## 1. Prerequisites

- Docker telemetry stack running (`postgres`, `clickhouse`, `prometheus`, `otel-collector`)
- Python 3.13.5 virtual environment at `services/api/.venv`

## 2. Start the 4 Distributed Services

From the repository root, start each service in its own terminal (or background process):

```powershell
services/api/.venv/Scripts/python.exe -m uvicorn services.distributed.auth_service:app --host 127.0.0.1 --port 8102
services/api/.venv/Scripts/python.exe -m uvicorn services.distributed.inventory_service:app --host 127.0.0.1 --port 8104
services/api/.venv/Scripts/python.exe -m uvicorn services.distributed.order_service:app --host 127.0.0.1 --port 8103
services/api/.venv/Scripts/python.exe -m uvicorn services.distributed.gateway:app --host 127.0.0.1 --port 8101
```

## 3. Generate a Distributed Trace

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8101/gateway/checkout" `
  -Headers @{ "X-Demo-Token" = "valid-demo-token" } `
  -ContentType "application/json" `
  -Body '{"product_id":"prod-1","quantity":2}'
```

## 4. Run the Automated Live Distributed E2E Test

```powershell
$env:NEXUS_RUN_E2E="1"; services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_distributed_e2e.py -v -s
```

