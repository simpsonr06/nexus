"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Background,
  Controls,
  type Edge,
  MarkerType,
  type Node,
  ReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StatePanel } from "@/components/ui/state-panel";
import { nexusApi, NexusApiError } from "@/lib/api/client";
import type { ServiceMapNode } from "@/lib/api/types";
import { formatDurationMs, formatTimestamp } from "@/lib/utils";

export default function ServiceMapPage() {
  const [windowMinutes, setWindowMinutes] = useState(60);
  const [selectedService, setSelectedService] = useState<string | null>(null);

  const mapQuery = useQuery({
    queryKey: ["service-map", windowMinutes],
    queryFn: ({ signal }) => nexusApi.getServiceMap(windowMinutes, signal),
  });

  const { nodes, edges, activeNode } = useMemo(() => {
    const rawNodes = mapQuery.data?.nodes ?? [];
    const rawEdges = mapQuery.data?.edges ?? [];

    const flowNodes: Node[] = rawNodes.map((n, index) => ({
      id: n.service_name,
      position: {
        x: 60 + (index % 3) * 270,
        y: 60 + Math.floor(index / 3) * 150,
      },
      data: {
        label: `${n.service_name}\n${n.span_count} spans · ${n.error_count} err · ${formatDurationMs(n.avg_duration_ms)}`,
      },
      style: {
        background: "#111827",
        color: "#F8FAFC",
        border:
          n.service_name === selectedService
            ? "2px solid #F8FAFC"
            : n.error_count > 0
              ? "1px solid #EF4444"
              : "1px solid #38BDF8",
        borderRadius: "8px",
        padding: "10px 14px",
        fontSize: "12px",
        whiteSpace: "pre-line",
        width: 225,
      },
    }));

    const flowEdges: Edge[] = rawEdges.map((e) => ({
      id: `${e.source}->${e.target}`,
      source: e.source,
      target: e.target,
      label: `${e.call_count} req · ${(e.error_ratio * 100).toFixed(0)}% err · ${formatDurationMs(e.avg_duration_ms)}`,
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: e.error_count > 0 ? "#EF4444" : "#38BDF8",
      },
      style: {
        stroke: e.error_count > 0 ? "#EF4444" : "#38BDF8",
        strokeWidth: 1.5,
      },
      labelStyle: { fill: "#CBD5E1", fontSize: 10 },
      labelBgStyle: { fill: "#0B0F17", fillOpacity: 0.85 },
    }));

    const chosen: ServiceMapNode | null =
      rawNodes.find((n) => n.service_name === selectedService) ??
      rawNodes[0] ??
      null;

    return { nodes: flowNodes, edges: flowEdges, activeNode: chosen };
  }, [mapQuery.data, selectedService]);

  const rawEdges = mapQuery.data?.edges ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Service Map</h1>
          <p className="text-xs text-mutedForeground">
            Interactive dependency graph derived strictly from cross-service trace spans
          </p>
        </div>

        <select
          aria-label="Service map time window"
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

      {mapQuery.isLoading ? (
        <StatePanel
          kind="loading"
          title="Building service map"
          description="Deriving service nodes and directed edges from ClickHouse spans..."
        />
      ) : mapQuery.isError ? (
        <StatePanel
          kind={
            mapQuery.error instanceof NexusApiError &&
            mapQuery.error.status === 503
              ? "unavailable"
              : "error"
          }
          title="Service map unavailable"
          description={mapQuery.error.message}
          onRetry={() => mapQuery.refetch()}
        />
      ) : nodes.length === 0 ? (
        <StatePanel
          kind="empty"
          title="Insufficient trace data for service map"
          description="No services were observed in the selected time window. Send traffic through the API Gateway or instrumented services."
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-4">
          <Card className="lg:col-span-3">
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle>
                Topology ({nodes.length} services, {edges.length} cross-service edges)
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {edges.length === 0 && (
                <p className="rounded border border-borderSubtle bg-background px-3 py-2 text-xs text-mutedForeground">
                  Only single-service traces were observed in this window; no cross-service parent-child calls exist yet.
                </p>
              )}
              <div className="h-[440px] w-full rounded-md border border-borderSubtle bg-background">
                <ReactFlow
                  nodes={nodes}
                  edges={edges}
                  fitView
                  onNodeClick={(_evt, node) => setSelectedService(node.id)}
                >
                  <Background color="#1F2937" gap={18} />
                  <Controls />
                </ReactFlow>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Service Details</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              {activeNode ? (
                <>
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-foreground">
                      {activeNode.service_name}
                    </span>
                    <Badge
                      variant={
                        activeNode.error_count > 0 ? "danger" : "success"
                      }
                    >
                      {activeNode.error_count > 0 ? "Errors" : "Healthy"}
                    </Badge>
                  </div>
                  <div className="flex justify-between border-b border-borderSubtle pb-1.5">
                    <span className="text-mutedForeground">Spans</span>
                    <span className="font-mono">{activeNode.span_count}</span>
                  </div>
                  <div className="flex justify-between border-b border-borderSubtle pb-1.5">
                    <span className="text-mutedForeground">Error Spans</span>
                    <span className="font-mono text-red-400">
                      {activeNode.error_count}
                    </span>
                  </div>
                  <div className="flex justify-between border-b border-borderSubtle pb-1.5">
                    <span className="text-mutedForeground">Avg Latency</span>
                    <span className="font-mono">
                      {formatDurationMs(activeNode.avg_duration_ms)}
                    </span>
                  </div>
                  {activeNode.last_seen && (
                    <div className="flex justify-between border-b border-borderSubtle pb-1.5">
                      <span className="text-mutedForeground">Last Seen</span>
                      <span>{formatTimestamp(activeNode.last_seen)}</span>
                    </div>
                  )}

                  {rawEdges.filter(
                    (e) =>
                      e.source === activeNode.service_name ||
                      e.target === activeNode.service_name,
                  ).length > 0 && (
                    <div className="space-y-1 pt-1">
                      <p className="font-medium text-mutedForeground">
                        Observed Links
                      </p>
                      {rawEdges
                        .filter(
                          (e) =>
                            e.source === activeNode.service_name ||
                            e.target === activeNode.service_name,
                        )
                        .map((e) => (
                          <div
                            key={`${e.source}->${e.target}`}
                            className="rounded border border-borderSubtle bg-background px-2 py-1 text-[11px]"
                          >
                            <span className="font-mono">
                              {e.source} → {e.target}
                            </span>
                            <p className="text-mutedForeground">
                              {e.call_count} calls · {e.error_count} errors ·{" "}
                              {formatDurationMs(e.avg_duration_ms)}
                            </p>
                          </div>
                        ))}
                    </div>
                  )}

                  <Link
                    href={`/traces?service=${encodeURIComponent(activeNode.service_name)}`}
                    className="inline-flex h-8 w-full items-center justify-center rounded-md border border-sky-500/40 bg-sky-500/15 text-xs font-medium text-sky-300 hover:bg-sky-500/25"
                  >
                    Inspect Service Traces
                  </Link>
                </>
              ) : null}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
