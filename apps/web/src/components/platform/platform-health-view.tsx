"use client";

import { Activity, Database, HeartPulse, Server, Workflow } from "lucide-react";
import type { PlatformHealthResponse, PlatformStatus } from "@/lib/api/types";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function statusVariant(
  status: PlatformStatus | "running" | "stopped",
): "success" | "warning" | "danger" | "default" {
  if (status === "healthy" || status === "running") return "success";
  if (status === "degraded") return "warning";
  if (status === "unavailable") return "danger";
  return "default";
}

function formatNullableMetric(value: number | null | undefined, suffix = ""): string {
  if (value === null || value === undefined) return "Unknown";
  return `${value.toLocaleString()}${suffix}`;
}

export function PlatformHealthView({ data }: { data: PlatformHealthResponse }) {
  const tasks = Object.values(data.background_tasks);

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-1.5">
              <Server className="h-3.5 w-3.5" /> API Control Plane
            </CardDescription>
            <CardTitle className="text-base">{data.api_version}</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center justify-between text-xs text-mutedForeground">
            <span>OTel: {data.otel_enabled ? "enabled" : "disabled"}</span>
            <Badge variant={statusVariant(data.api_status)}>{data.api_status}</Badge>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-1.5">
              <Database className="h-3.5 w-3.5" /> PostgreSQL
            </CardDescription>
            <CardTitle className="text-base">
              {data.postgres.checked_out}/{data.postgres.pool_size} in use
            </CardTitle>
          </CardHeader>
          <CardContent className="flex items-center justify-between text-xs text-mutedForeground">
            <span>Overflow: {data.postgres.overflow}</span>
            <Badge variant={statusVariant(data.postgres.status)}>{data.postgres.status}</Badge>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>ClickHouse</CardDescription>
            <CardTitle className="text-base">Trace Storage</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center justify-between text-xs text-mutedForeground">
            <span>72h raw + rollups</span>
            <Badge variant={statusVariant(data.clickhouse_status)}>{data.clickhouse_status}</Badge>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Prometheus</CardDescription>
            <CardTitle className="text-base">Metrics Store</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center justify-between text-xs text-mutedForeground">
            <span>Scrape backend</span>
            <Badge variant={statusVariant(data.prometheus_status)}>{data.prometheus_status}</Badge>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-1.5">
              <Workflow className="h-3.5 w-3.5" /> OTel Collector
            </CardDescription>
            <CardTitle className="text-base">Ingestion Pipeline</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center justify-between text-xs text-mutedForeground">
            <span>Pipeline: {data.telemetry_pipeline.ingestion_status}</span>
            <Badge variant={statusVariant(data.otel_collector_status)}>
              {data.otel_collector_status}
            </Badge>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Activity className="h-4 w-4 text-sky-400" /> API Self-Metrics
            </CardTitle>
            <CardDescription>In-process request rate, error ratio, and average latency.</CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-3 gap-4 text-sm">
            <div>
              <div className="text-xs text-mutedForeground">Total Requests</div>
              <div className="mt-1 text-lg font-semibold">
                {data.api_metrics.total_requests.toLocaleString()}
              </div>
            </div>
            <div>
              <div className="text-xs text-mutedForeground">Error Rate</div>
              <div className="mt-1 text-lg font-semibold">
                {(data.api_metrics.error_rate * 100).toFixed(2)}%
              </div>
            </div>
            <div>
              <div className="text-xs text-mutedForeground">Avg Latency</div>
              <div className="mt-1 text-lg font-semibold">
                {data.api_metrics.avg_latency_ms.toFixed(2)} ms
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <HeartPulse className="h-4 w-4 text-emerald-400" /> Telemetry Ingestion Pipeline
            </CardTitle>
            <CardDescription>Collector counters reported by Prometheus (never fabricated).</CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
            <div>
              <div className="text-xs text-mutedForeground">Accepted Spans</div>
              <div className="mt-1 font-semibold">
                {formatNullableMetric(data.telemetry_pipeline.accepted_spans)}
              </div>
            </div>
            <div>
              <div className="text-xs text-mutedForeground">Exported Spans</div>
              <div className="mt-1 font-semibold">
                {formatNullableMetric(data.telemetry_pipeline.exported_spans)}
              </div>
            </div>
            <div>
              <div className="text-xs text-mutedForeground">Failed Exports</div>
              <div className="mt-1 font-semibold">
                {formatNullableMetric(data.telemetry_pipeline.failed_exports)}
              </div>
            </div>
            <div>
              <div className="text-xs text-mutedForeground">Queue Size</div>
              <div className="mt-1 font-semibold">
                {data.telemetry_pipeline.queue_size !== null &&
                data.telemetry_pipeline.queue_capacity !== null
                  ? `${data.telemetry_pipeline.queue_size} / ${data.telemetry_pipeline.queue_capacity}`
                  : formatNullableMetric(data.telemetry_pipeline.queue_size)}
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Background Tasks</CardTitle>
          <CardDescription>
            Alert evaluator and SLI hourly aggregator health, consecutive failures, and lag.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {tasks.length === 0 ? (
            <div className="text-xs text-mutedForeground">No background tasks registered.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-borderSubtle text-mutedForeground">
                    <th className="py-2 pr-4 font-medium">Task</th>
                    <th className="py-2 pr-4 font-medium">State</th>
                    <th className="py-2 pr-4 font-medium">Consecutive Failures</th>
                    <th className="py-2 pr-4 font-medium">Last Duration</th>
                    <th className="py-2 pr-4 font-medium">Lag</th>
                    <th className="py-2 font-medium">Last Success</th>
                  </tr>
                </thead>
                <tbody>
                  {tasks.map((task) => (
                    <tr key={task.name} className="border-b border-borderSubtle/50">
                      <td className="py-2.5 pr-4 font-mono">{task.name}</td>
                      <td className="py-2.5 pr-4">
                        <Badge variant={statusVariant(task.state)}>{task.state}</Badge>
                      </td>
                      <td className="py-2.5 pr-4">{task.consecutive_failures}</td>
                      <td className="py-2.5 pr-4">
                        {task.last_duration_ms !== null ? `${task.last_duration_ms} ms` : "—"}
                      </td>
                      <td className="py-2.5 pr-4">
                        {task.lag_seconds !== null ? `${task.lag_seconds} s` : "—"}
                      </td>
                      <td className="py-2.5 text-mutedForeground">
                        {task.last_success_at ? new Date(task.last_success_at).toLocaleString() : "Never"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

