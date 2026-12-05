import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PlatformHealthView } from "@/components/platform/platform-health-view";
import type { PlatformHealthResponse } from "@/lib/api/types";

describe("PlatformHealthView", () => {
  it("renders healthy, degraded, unavailable, and unknown states accurately without fabricating data", () => {
    const sample: PlatformHealthResponse = {
      overall_status: "degraded",
      api_status: "healthy",
      api_version: "0.1.0",
      environment: "development",
      otel_enabled: true,
      postgres: { status: "healthy", pool_size: 5, checked_out: 1, overflow: 0 },
      clickhouse_status: "unavailable",
      prometheus_status: "unknown",
      otel_collector_status: "degraded",
      background_tasks: {
        alert_evaluator: {
          name: "alert_evaluator",
          state: "degraded",
          last_started_at: null,
          last_success_at: null,
          last_failure_at: "2026-12-06T00:00:00Z",
          last_error_type: "TelemetryStorageUnavailableError",
          consecutive_failures: 3,
          last_duration_ms: 15.2,
          lag_seconds: 42.0,
        },
      },
      api_metrics: {
        total_requests: 120,
        error_requests: 3,
        error_rate: 0.025,
        avg_latency_ms: 14.5,
      },
      telemetry_pipeline: {
        collector_status: "degraded",
        ingestion_status: "degraded",
        accepted_spans: null,
        exported_spans: null,
        failed_exports: 2,
        dropped_spans: null,
        queue_size: null,
        queue_capacity: null,
      },
    };

    render(<PlatformHealthView data={sample} />);

    expect(screen.getByText("1/5 in use")).toBeInTheDocument();
    expect(screen.getByText("unavailable")).toBeInTheDocument();
    expect(screen.getByText("unknown")).toBeInTheDocument();
    expect(screen.getByText("alert_evaluator")).toBeInTheDocument();
    expect(screen.getByText("2.50%")).toBeInTheDocument();
    expect(screen.getByText("14.50 ms")).toBeInTheDocument();
    // Missing Prometheus counters must display Unknown rather than fabricated zeros
    expect(screen.getAllByText("Unknown").length).toBeGreaterThanOrEqual(2);
  });
});
