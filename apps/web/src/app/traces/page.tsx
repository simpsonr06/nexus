"use client";

import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { TraceWaterfall } from "@/components/traces/trace-waterfall";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StatePanel } from "@/components/ui/state-panel";
import { nexusApi, NexusApiError } from "@/lib/api/client";
import { formatDurationMs, formatTimestamp, shortId } from "@/lib/utils";

function TraceExplorerContent() {
  const searchParams = useSearchParams();
  const initialTraceId = searchParams.get("traceId") ?? "";
  const initialService = searchParams.get("service") ?? "";

  const [traceSearch, setTraceSearch] = useState(initialTraceId);
  const [selectedTraceId, setSelectedTraceId] = useState(initialTraceId);
  const [serviceFilter, setServiceFilter] = useState(initialService);
  const [statusFilter, setStatusFilter] = useState<"" | "OK" | "ERROR">("");
  const [windowMinutes, setWindowMinutes] = useState(60);
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    if (initialTraceId) {
      setSelectedTraceId(initialTraceId);
      setTraceSearch(initialTraceId);
    }
  }, [initialTraceId]);

  const tracesQuery = useQuery({
    queryKey: [
      "traces-list",
      windowMinutes,
      serviceFilter,
      statusFilter,
      offset,
    ],
    queryFn: ({ signal }) =>
      nexusApi.listTraces(
        {
          windowMinutes,
          serviceName: serviceFilter || undefined,
          statusCode: statusFilter || undefined,
          limit: 20,
          offset,
        },
        signal,
      ),
  });

  const detailQuery = useQuery({
    queryKey: ["trace-detail", selectedTraceId],
    queryFn: ({ signal }) => nexusApi.getTraceDetail(selectedTraceId, signal),
    enabled: selectedTraceId.trim().length > 0,
  });

  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = traceSearch.trim();
    if (cleaned) {
      setSelectedTraceId(cleaned);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">
            Trace Explorer
          </h1>
          <p className="text-xs text-mutedForeground">
            Search distributed traces and inspect parent-child span waterfalls
          </p>
        </div>

        <form onSubmit={handleSearchSubmit} className="flex items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-mutedForeground" />
            <input
              type="text"
              aria-label="Search by trace ID"
              placeholder="Search 32-char Trace ID..."
              value={traceSearch}
              onChange={(e) => setTraceSearch(e.target.value)}
              className="h-8 w-64 rounded-md border border-borderSubtle bg-surface pl-8 pr-2.5 font-mono text-xs text-foreground placeholder:text-mutedForeground focus:border-sky-500 focus:outline-none"
            />
          </div>
          <Button type="submit" size="sm" variant="primary">
            Lookup
          </Button>
        </form>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          aria-label="Filter by service name"
          placeholder="Filter service (e.g. nexus-demo-store)"
          value={serviceFilter}
          onChange={(e) => {
            setServiceFilter(e.target.value);
            setOffset(0);
          }}
          className="h-8 w-56 rounded-md border border-borderSubtle bg-surface px-2.5 text-xs text-foreground placeholder:text-mutedForeground"
        />

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value as "" | "OK" | "ERROR");
            setOffset(0);
          }}
          className="h-8 rounded-md border border-borderSubtle bg-surface px-2.5 text-xs text-foreground"
        >
          <option value="">All Statuses</option>
          <option value="OK">OK</option>
          <option value="ERROR">ERROR</option>
        </select>

        <select
          aria-label="Trace time window"
          value={windowMinutes}
          onChange={(e) => {
            setWindowMinutes(Number(e.target.value));
            setOffset(0);
          }}
          className="h-8 rounded-md border border-borderSubtle bg-surface px-2.5 text-xs text-foreground"
        >
          <option value={15}>Last 15m</option>
          <option value={60}>Last 1h</option>
          <option value={360}>Last 6h</option>
          <option value={1440}>Last 24h</option>
        </select>
      </div>

      {selectedTraceId && (
        <section aria-label="Trace detail waterfall">
          {detailQuery.isLoading ? (
            <StatePanel
              kind="loading"
              title="Loading trace spans"
              description={`Fetching spans for ${selectedTraceId}...`}
            />
          ) : detailQuery.isError ? (
            <StatePanel
              kind={
                detailQuery.error instanceof NexusApiError &&
                detailQuery.error.status === 503
                  ? "unavailable"
                  : "error"
              }
              title="Trace lookup failed"
              description={detailQuery.error.message}
              onRetry={() => detailQuery.refetch()}
            />
          ) : detailQuery.data ? (
            <TraceWaterfall trace={detailQuery.data} />
          ) : null}
        </section>
      )}

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>Traces</CardTitle>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              disabled={offset === 0}
              onClick={() => setOffset((o) => Math.max(0, o - 20))}
            >
              Previous
            </Button>
            <Button
              size="sm"
              disabled={(tracesQuery.data?.items.length ?? 0) < 20}
              onClick={() => setOffset((o) => o + 20)}
            >
              Next
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {tracesQuery.isLoading ? (
            <StatePanel
              kind="loading"
              title="Loading traces"
              description="Querying ClickHouse otel_traces..."
            />
          ) : tracesQuery.isError ? (
            <StatePanel
              kind={
                tracesQuery.error instanceof NexusApiError &&
                tracesQuery.error.status === 503
                  ? "unavailable"
                  : "error"
              }
              title="Unable to load traces"
              description={tracesQuery.error.message}
              onRetry={() => tracesQuery.refetch()}
            />
          ) : (tracesQuery.data?.items.length ?? 0) === 0 ? (
            <StatePanel
              kind="empty"
              title="No matching traces"
              description="No traces matched your current filters and time window."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[740px] text-left text-xs">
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
                      tabIndex={0}
                      onClick={() => {
                        setSelectedTraceId(t.trace_id);
                        setTraceSearch(t.trace_id);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setSelectedTraceId(t.trace_id);
                          setTraceSearch(t.trace_id);
                        }
                      }}
                      className={`cursor-pointer border-b border-borderSubtle/60 transition-colors hover:bg-surfaceElevated/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accentPrimary ${
                        selectedTraceId === t.trace_id
                          ? "bg-surfaceElevated/70"
                          : ""
                      }`}
                    >
                      <td className="whitespace-nowrap py-3 pr-4 font-mono text-sky-400">
                        {shortId(t.trace_id, 16)}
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
                          variant={t.status === "ERROR" ? "danger" : "success"}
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
    </div>
  );
}

export default function TracesPage() {
  return (
    <Suspense
      fallback={
        <StatePanel
          kind="loading"
          title="Loading Trace Explorer"
          description="Initializing query parameters..."
        />
      }
    >
      <TraceExplorerContent />
    </Suspense>
  );
}

