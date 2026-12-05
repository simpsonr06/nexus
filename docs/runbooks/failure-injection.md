# Failure Injection Runbook

## 1. Safety Guardrail

Controlled fault injection is **disabled by default** (`NEXUS_ENABLE_FAULT_INJECTION=false`). When disabled, `X-Fault-Mode` headers are ignored.

To enable in local development, export `NEXUS_ENABLE_FAULT_INJECTION=true` before starting `gateway`, `order_service`, and `inventory_service`.

## 2. Supported Scenarios

| Scenario | Request Header(s) | Expected Outcome | Trace Evidence |
| :--- | :--- | :--- | :--- |
| **Normal** | `X-Demo-Token: valid-demo-token` | `201 Created` | 4-service healthy waterfall |
| **Inventory Latency** | `X-Fault-Mode: latency` | `201 Created` (~600ms slower) | Long `inventory.reserve` span |
| **Inventory Failure** | `X-Fault-Mode: error` | `502 Bad Gateway` | `StatusCode.ERROR` on `inventory.reserve` & `order-service` |
| **Auth Rejection** | `X-Demo-Token: invalid-token` | `401 Unauthorized` | `StatusCode.ERROR` on `auth.verify_token` |
| **Downstream Timeout** | `X-Fault-Mode: timeout` | `504 Gateway Timeout` | `ReadTimeout` recorded on `order-service` `CLIENT` span |

