"use client";

import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import Link from "next/link";
import { useMemo, useState } from "react";
import { EChartsPanel } from "@/components/charts/echarts-panel";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { StatePanel } from "@/components/ui/state-panel";
import { nexusApi, NexusApiError } from "@/lib/api/client";
import type { ServiceSummary } from "@/lib/api/types";
import { formatDurationMs } from "@/lib/utils";

export default function ServicesPage() {
  const [windowMinutes, setWindowMinutes] = useState(60);
  const [selected, setSelected] = useState<ServiceSummary | null>(null);

  const servicesQuery = useQuery({
    queryKey: ["telemetry-services", windowMinutes],
    queryFn: ({ signal }) =>
      nexusApi.listTelemetryServices(windowMinutes, signal),
  });

  const chartOption = useMemo<EChartsOption>(() => {
    const items = servicesQuery.data?.items ?? [];
    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      grid: { left: 48, right: 16, top: 16, bottom: 36 },
      xAxis: {
        type: "category",
        data: items.map((s) => s.service_name),
        axisLabel: { color: "#94A3B8", fontSize: 11 },
        axisLine: { lineStyle: { color: "#1F2937" } },
      },
      yAxis: {
        type: "value",
        name: "ms",
        nameTextStyle: { color: "#94A3B8", fontSize: 10 },
        axisLabel: { color: "#94A3B8", fontSize: 10 },
        splitLine: { lineStyle: { color: "#1F2937" } },
      },
      series: [
        {
          name: "Avg Span Duration (ms)",
          type: "bar",
          data: items.map((s) => s.avg_duration_ms),
          itemStyle: { color: "#38BDF8", borderRadius: [4, 4, 0, 0] },
          barMaxWidth: 42,
        },
      ],
    };
  }, [servicesQuery.data]);

  const items = servicesQuery.data?.items ?? [];
  const activeService = selected ?? items[0] ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Services</h1>
          <p className="text-xs text-mutedForeground">
            Services discovered from OpenTelemetry traces in ClickHouse
          </p>
        </div>
        <select
          aria-label="Services time window"
          value={windowMinutes}
          onChange={(e) => setWindowMinutes(Number(e.target.value))}
          className="h-8 rounded-md border border-borderSubtle bg-surface px-2.5 text-xs text-foreground"
        >
          <option value={15}>Last 15m</option>
          <option value={60}>Last 1h</option>
          <option value={360}>Last 6h</option>
          <option value={1440}>Last 24h</option>
        </select>
      </div>

      {servicesQuery.isLoading ? (
        <StatePanel
          kind="loading"
          title="Discovering services"
          description="Querying ClickHouse for active service telemetry..."
        />
      ) : servicesQuery.isError ? (
        <StatePanel
          kind={
            servicesQuery.error instanceof NexusApiError &&
            servicesQuery.error.status === 503
              ? "unavailable"
              : "error"
          }
          title="Unable to load services"
          description={servicesQuery.error.message}
          onRetry={() => servicesQuery.refetch()}
        />
      ) : items.length === 0 ? (
        <StatePanel
          kind="empty"
          title="No services discovered"
          description="No spans were recorded in this time window. Generate traffic on an instrumented service."
        />
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Service Latency Comparison</CardTitle>
                <CardDescription>
                  Average span duration per discovered service
                </CardDescription>
              </CardHeader>
              <CardContent>
                <EChartsPanel
                  option={chartOption}
                  ariaLabel="Service average duration chart"
                />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Service Details</CardTitle>
                <CardDescription>
                  {activeService?.service_name ?? "Select a service"}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                {activeService && (
                  <>
                    <div className="flex justify-between border-b border-borderSubtle pb-2">
                      <span className="text-mutedForeground">Traces</span>
                      <span className="font-mono">{activeService.trace_count}</span>
                    </div>
                    <div className="flex justify-between border-b border-borderSubtle pb-2">
                      <span className="text-mutedForeground">Spans</span>
                      <span className="font-mono">{activeService.span_count}</span>
                    </div>
                    <div className="flex justify-between border-b border-borderSubtle pb-2">
                      <span className="text-mutedForeground">Errors</span>
                      <span className="font-mono text-red-400">
                        {activeService.error_count}
                      </span>
                    </div>
                    <div className="flex justify-between pb-2">
                      <span className="text-mutedForeground">Avg Duration</span>
                      <span className="font-mono">
                        {formatDurationMs(activeService.avg_duration_ms)}
                      </span>
                    </div>
                    <Link
                      href={`/traces?service=${encodeURIComponent(activeService.service_name)}`}
                      className="inline-flex h-8 w-full items-center justify-center rounded-md border border-sky-500/40 bg-sky-500/15 text-xs font-medium text-sky-300 hover:bg-sky-500/25"
                    >
                      Inspect Traces
                    </Link>
                  </>
                )}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Discovered Services ({items.length})</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-borderSubtle text-mutedForeground">
                      <th className="py-2 pr-4 font-medium">Service</th>
                      <th className="py-2 pr-4 font-medium">Source</th>
                      <th className="py-2 pr-4 font-medium">Traces</th>
                      <th className="py-2 pr-4 font-medium">Spans</th>
                      <th className="py-2 pr-4 font-medium">Errors</th>
                      <th className="py-2 pr-4 font-medium">Avg Duration</th>
                      <th className="py-2 font-medium">Health</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((svc) => (
                      <tr
                        key={svc.service_name}
                        onClick={() => setSelected(svc)}
                        className="cursor-pointer border-b border-borderSubtle/60 hover:bg-surfaceElevated/50"
                      >
                        <td className="py-2.5 pr-4 font-medium">
                          {svc.service_name}
                        </td>
                        <td className="py-2.5 pr-4">
                          <Badge variant="default">
                            {svc.telemetry_source === "sample_app"
                              ? "Sample App"
                              : svc.telemetry_source === "nexus_platform"
                                ? "Platform"
                                : "External"}
                          </Badge>
                        </td>
                        <td className="py-2.5 pr-4 tabular-nums">
                          {svc.trace_count}
                        </td>
                        <td className="py-2.5 pr-4 tabular-nums">
                          {svc.span_count}
                        </td>
                        <td className="py-2.5 pr-4 tabular-nums text-red-400">
                          {svc.error_count}
                        </td>
                        <td className="py-2.5 pr-4 tabular-nums">
                          {formatDurationMs(svc.avg_duration_ms)}
                        </td>
                        <td className="py-2.5">
                          <Badge
                            variant={svc.error_count > 0 ? "warning" : "success"}
                          >
                            {svc.error_count > 0 ? "Degraded" : "Healthy"}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

