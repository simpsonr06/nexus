"use client";

import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { EChartsPanel } from "@/components/charts/echarts-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { StatePanel } from "@/components/ui/state-panel";
import { nexusApi, NexusApiError } from "@/lib/api/client";
import { formatDurationMs, formatTimestamp, shortId } from "@/lib/utils";

export default function OverviewPage() {
  const [windowMinutes, setWindowMinutes] = useState(60);
  const [autoRefresh, setAutoRefresh] = useState(true);

  const overviewQuery = useQuery({
    queryKey: ["telemetry-overview", windowMinutes],
    queryFn: ({ signal }) =>
      nexusApi.getTelemetryOverview(windowMinutes, signal),
    refetchInterval: autoRefresh ? 15_000 : false,
  });

  const tracesQuery = useQuery({
    queryKey: ["recent-traces", windowMinutes],
    queryFn: ({ signal }) =>
      nexusApi.listTraces({ windowMinutes, limit: 8, offset: 0 }, signal),
    refetchInterval: autoRefresh ? 15_000 : false,
  });

  const metricsQuery = useQuery({
    queryKey: ["pipeline-metrics", windowMinutes],
    queryFn: ({ signal }) =>
      nexusApi.getPipelineMetrics(windowMinutes, signal),
    refetchInterval: autoRefresh ? 15_000 : false,
  });

  const requestActivityOption = useMemo<EChartsOption>(() => {
    const appMetrics = metricsQuery.data?.application_metrics ?? [];
    const byRoute = new Map<string, number>();
    for (const sample of appMetrics) {
      if (sample.metric_name === "nexus_demo_http_requests_total") {
        const route = sample.labels.http_route || "unknown";
        byRoute.set(route, (byRoute.get(route) ?? 0) + sample.value);
      }
    }
    const routes = Array.from(byRoute.keys());
    const counts = Array.from(byRoute.values());

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      grid: { left: 40, right: 16, top: 16, bottom: 48 },
      xAxis: {
        type: "category",
        data: routes,
        axisLabel: { color: "#94A3B8", fontSize: 10, rotate: 15 },
        axisLine: { lineStyle: { color: "#1F2937" } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: "#94A3B8", fontSize: 10 },
        splitLine: { lineStyle: { color: "#1F2937" } },
      },
      series: [
        {
          type: "bar",
          data: counts,
          itemStyle: { color: "#38BDF8", borderRadius: [4, 4, 0, 0] },
          barMaxWidth: 36,
        },
      ],
    };
  }, [metricsQuery.data]);

  const errorDistributionOption = useMemo<EChartsOption>(() => {
    const total = overviewQuery.data?.total_spans ?? 0;
    const errors = overviewQuery.data?.error_spans ?? 0;
    const healthy = Math.max(0, total - errors);

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "item" },
      legend: {
        bottom: 0,
        textStyle: { color: "#94A3B8", fontSize: 11 },
      },
      series: [
        {
          type: "pie",
          radius: ["48%", "72%"],
          center: ["50%", "44%"],
          label: { show: false },
          data: [
            { value: healthy, name: "Healthy Spans", itemStyle: { color: "#10B981" } },
            { value: errors, name: "Error Spans", itemStyle: { color: "#EF4444" } },
          ],
        },
      ],
    };
  }, [overviewQuery.data]);

  const lastUpdated = overviewQuery.dataUpdatedAt
    ? new Date(overviewQuery.dataUpdatedAt).toLocaleTimeString()
    : "—";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Overview</h1>
          <p className="text-xs text-mutedForeground">
            Real-time telemetry summary from ClickHouse and Prometheus · Updated{" "}
            {lastUpdated}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Time window"
            value={windowMinutes}
            onChange={(e) => setWindowMinutes(Number(e.target.value))}
            className="h-8 rounded-md border border-borderSubtle bg-surface px-2.5 text-xs text-foreground"
          >
            <option value={15}>Last 15m</option>
            <option value={60}>Last 1h</option>
            <option value={360}>Last 6h</option>
            <option value={1440}>Last 24h</option>
          </select>

          <Button
            size="sm"
            variant={autoRefresh ? "primary" : "secondary"}
            onClick={() => setAutoRefresh((v) => !v)}
          >
            {autoRefresh ? "Live (15s)" : "Paused"}
          </Button>

          <Button
            size="sm"
            onClick={() => {
              overviewQuery.refetch();
              tracesQuery.refetch();
              metricsQuery.refetch();
            }}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
        </div>
      </div>

      {overviewQuery.isLoading ? (
        <StatePanel
          kind="loading"
          title="Loading telemetry overview"
          description="Querying ClickHouse and Prometheus for active telemetry..."
        />
      ) : overviewQuery.isError ? (
        <StatePanel
          kind={
            overviewQuery.error instanceof NexusApiError &&
            overviewQuery.error.status === 503
              ? "unavailable"
              : "error"
          }
          title="Telemetry storage unavailable"
          description={overviewQuery.error.message}
          onRetry={() => overviewQuery.refetch()}
        />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <Card>
              <CardHeader>
                <CardDescription>Total Traces</CardDescription>
                <CardTitle className="text-2xl font-semibold tabular-nums">
                  {overviewQuery.data?.total_traces ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>Total Spans</CardDescription>
                <CardTitle className="text-2xl font-semibold tabular-nums">
                  {overviewQuery.data?.total_spans ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>Error Spans</CardDescription>
                <CardTitle className="text-2xl font-semibold tabular-nums text-red-400">
                  {overviewQuery.data?.error_spans ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>Active Services</CardDescription>
                <CardTitle className="text-2xl font-semibold tabular-nums">
                  {overviewQuery.data?.services_count ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader>
                <CardDescription>Avg Span Latency</CardDescription>
                <CardTitle className="text-2xl font-semibold tabular-nums">
                  {formatDurationMs(overviewQuery.data?.avg_duration_ms ?? 0)}
                </CardTitle>
              </CardHeader>
            </Card>
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Request Activity by Route</CardTitle>
                <CardDescription>
                  Prometheus counter `nexus_demo_http_requests_total`
                </CardDescription>
              </CardHeader>
              <CardContent>
                {metricsQuery.isLoading ? (
                  <StatePanel
                    kind="loading"
                    title="Loading metrics"
                    description="Fetching Prometheus counters..."
                  />
                ) : metricsQuery.isError ? (
                  <StatePanel
                    kind="unavailable"
                    title="Prometheus metrics unavailable"
                    description={metricsQuery.error.message}
                  />
                ) : (metricsQuery.data?.application_metrics.length ?? 0) === 0 ? (
                  <StatePanel
                    kind="empty"
                    title="No request metrics in selected window"
                    description="Prometheus has no samples for nexus_demo_http_requests_total in this window. Start services/sample_app and send requests to /demo/products or /demo/orders."
                  />
                ) : (
                  <EChartsPanel
                    option={requestActivityOption}
                    ariaLabel="Request activity bar chart"
                  />
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Span Status Distribution</CardTitle>
                <CardDescription>Healthy vs error spans</CardDescription>
              </CardHeader>
              <CardContent>
                {(overviewQuery.data?.total_spans ?? 0) === 0 ? (
                  <StatePanel
                    kind="empty"
                    title="No spans in window"
                    description="Adjust the time window or generate sample traffic."
                  />
                ) : (
                  <EChartsPanel
                    option={errorDistributionOption}
                    ariaLabel="Span error distribution chart"
                  />
                )}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <div>
                <CardTitle>Recent Traces</CardTitle>
                <CardDescription>
                  Click any trace ID to inspect its span waterfall
                </CardDescription>
              </div>
              <Link
                href="/traces"
                className="text-xs font-medium text-sky-400 hover:underline"
              >
                Open Trace Explorer
              </Link>
            </CardHeader>
            <CardContent>
              {tracesQuery.isLoading ? (
                <StatePanel
                  kind="loading"
                  title="Loading traces"
                  description="Querying recent traces..."
                />
              ) : tracesQuery.isError ? (
                <StatePanel
                  kind="error"
                  title="Failed to load traces"
                  description={tracesQuery.error.message}
                />
              ) : (tracesQuery.data?.items.length ?? 0) === 0 ? (
                <StatePanel
                  kind="empty"
                  title="No traces found"
                  description="No traces were recorded in the selected time window."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[720px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-borderSubtle text-mutedForeground">
                        <th className="py-2.5 pr-4 font-medium">Trace ID</th>
                        <th className="py-2.5 pr-4 font-medium">Service</th>
                        <th className="py-2.5 pr-4 font-medium">Source</th>
                        <th className="py-2.5 pr-4 font-medium">Root Span</th>
                        <th className="py-2.5 pr-4 text-right font-medium">Spans</th>
                        <th className="py-2.5 pr-4 text-right font-medium">Duration</th>
                        <th className="py-2.5 pr-4 font-medium">Status</th>
                        <th className="py-2.5 font-medium">Started</th>
                      </tr>
                    </thead>
                    <tbody>
                      {tracesQuery.data?.items.map((t) => (
                        <tr
                          key={t.trace_id}
                          className="border-b border-borderSubtle/60 transition-colors hover:bg-surfaceElevated/40"
                        >
                          <td className="whitespace-nowrap py-3 pr-4 font-mono">
                            <Link
                              href={`/traces?traceId=${t.trace_id}`}
                              className="text-sky-400 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accentPrimary"
                            >
                              {shortId(t.trace_id, 16)}
                            </Link>
                          </td>
                          <td className="whitespace-nowrap py-3 pr-4 font-medium">
                            {t.service_name}
                          </td>
                          <td className="whitespace-nowrap py-3 pr-4">
                            <Badge variant="default">
                              {t.telemetry_source === "sample_app"
                                ? "Sample App"
                                : t.telemetry_source === "nexus_platform"
                                  ? "Platform"
                                  : "External"}
                            </Badge>
                          </td>
                          <td className="max-w-[220px] truncate py-3 pr-4 font-mono text-mutedForeground">
                            {t.root_span_name}
                          </td>
                          <td className="whitespace-nowrap py-3 pr-4 text-right tabular-nums">
                            {t.span_count}
                          </td>
                          <td className="whitespace-nowrap py-3 pr-4 text-right tabular-nums">
                            {formatDurationMs(t.duration_ms)}
                          </td>
                          <td className="whitespace-nowrap py-3 pr-4">
                            <Badge
                              variant={
                                t.status === "ERROR" ? "danger" : "success"
                              }
                            >
                              {t.status}
                            </Badge>
                          </td>
                          <td className="whitespace-nowrap py-3 text-mutedForeground">
                            {formatTimestamp(t.start_time)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

