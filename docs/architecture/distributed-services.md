# NEXUS Distributed Services Architecture

## 1. Multi-Service Topology (`services/distributed/`)

To demonstrate genuine distributed tracing and dependency discovery without heavy container overhead, NEXUS includes four lightweight FastAPI services that communicate over real HTTP with W3C Trace Context (`traceparent`) propagation:

```text
Client
  │  POST /gateway/checkout
  ▼
api-gateway (127.0.0.1:8101)
  ├──► auth-service (127.0.0.1:8102)       POST /auth/verify
  └──► order-service (127.0.0.1:8103)      POST /orders
         └──► inventory-service (127.0.0.1:8104)  POST /inventory/reserve
                └──► PostgreSQL (127.0.0.1:5432)  SELECT 1
```

## 2. Trace Context & Correlation

- **W3C Trace Context**: Outbound HTTP calls use `opentelemetry.propagate.inject(headers)` inside `CLIENT` spans ([common.py](../../services/distributed/common.py)) and `FastAPIInstrumentor` extracts incoming `traceparent` on each receiving service.
- **Correlation IDs**: `X-Correlation-ID` is generated at the gateway if absent and forwarded across all downstream calls as `nexus.correlation_id`.
- **Security**: Authorization tokens (`X-Demo-Token`), passwords, and PII are never attached to span attributes.

