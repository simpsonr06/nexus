# OpenTelemetry Collector Configuration & Pipeline Monitoring

## 1. Distribution & Components

NEXUS uses **`otel/opentelemetry-collector-contrib:0.111.0`** because the `clickhouse` exporter is part of the `contrib` distribution (not the core Collector distribution).

Configuration file: [infrastructure/otel/otel-collector-config.yaml](../../infrastructure/otel/otel-collector-config.yaml)

| Stage | Component | Purpose |
| :--- | :--- | :--- |
| **Extension** | `health_check` (`0.0.0.0:13133`) | Independent HTTP liveness/health endpoint |
| **Receivers** | `otlp` (gRPC `4317`, HTTP `4318`) | Standard OTLP ingestion |
| **Processors** | `memory_limiter` (`256 MiB` limit, `64 MiB` spike) | Prevents OOM under burst load |
| **Processors** | `resource` | Stamps `nexus.collector=otelcol-contrib` |
| **Processors** | `batch` (`2s` timeout, `256` batch size, `512` max) | Reduces ClickHouse write amplification |
| **Exporters** | `clickhouse` (`tcp://clickhouse:9000`) | Persists traces to `nexus_telemetry.otel_traces` (`ttl: 72h`) |
| **Exporters** | `prometheus` (`0.0.0.0:8889`, namespace `nexus`) | Exposes OTLP metrics for Prometheus scraping |

## 2. Retry, Queue, and Failure Behaviour

- **Bounded Sending Queue**: `sending_queue` is enabled with `num_consumers: 2` and `queue_size: 1000` to prevent unbounded memory growth if ClickHouse slows down.
- **Retry on Failure**: `retry_on_failure` uses exponential backoff (`initial_interval: 5s`, `max_interval: 30s`, `max_elapsed_time: 120s`) before dropping batches and incrementing failure counters.

## 3. Self-Monitoring (Observability of the Pipeline)

The Collector exposes internal Prometheus metrics on `0.0.0.0:8888/metrics` (scraped by Prometheus job `otel-collector-internal`), including:
- `otelcol_receiver_accepted_spans_total`
- `otelcol_exporter_sent_spans_total`
- `otelcol_exporter_send_failed_spans_total`
- `otelcol_exporter_queue_size`

Health reporting (`/health` on `services/api` and `:13133` on the Collector) does **not** depend on ClickHouse or Prometheus ingestion succeeding.

