"use client";

import { useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { SpanDetail, TraceDetailResponse } from "@/lib/api/types";
import { formatDurationMs, formatTimestamp } from "@/lib/utils";

interface OrderedSpan {
  span: SpanDetail;
  depth: number;
  offsetPct: number;
  widthPct: number;
}

function buildHierarchy(spans: SpanDetail[]): OrderedSpan[] {
  if (spans.length === 0) return [];

  const byId = new Map<string, SpanDetail>();
  const children = new Map<string, SpanDetail[]>();

  let minStart = Number.POSITIVE_INFINITY;
  let maxEnd = 0;

  for (const s of spans) {
    byId.set(s.span_id, s);
    const startMs = new Date(s.start_time).getTime();
    const endMs = startMs + Math.max(0.01, s.duration_ms);
    if (startMs < minStart) minStart = startMs;
    if (endMs > maxEnd) maxEnd = endMs;

    const parentKey = s.parent_span_id || "__root__";
    const list = children.get(parentKey) ?? [];
    list.push(s);
    children.set(parentKey, list);
  }

  const totalRange = Math.max(1, maxEnd - minStart);
  const roots = spans.filter(
    (s) => !s.parent_span_id || !byId.has(s.parent_span_id),
  );

  const ordered: OrderedSpan[] = [];
  const visited = new Set<string>();

  function visit(span: SpanDetail, depth: number) {
    if (visited.has(span.span_id)) return;
    visited.add(span.span_id);

    const startMs = new Date(span.start_time).getTime();
    const offsetPct = Math.max(
      0,
      Math.min(98, ((startMs - minStart) / totalRange) * 100),
    );
    const widthPct = Math.max(
      1.5,
      Math.min(100 - offsetPct, (span.duration_ms / totalRange) * 100),
    );

    ordered.push({ span, depth, offsetPct, widthPct });
    for (const child of children.get(span.span_id) ?? []) {
      visit(child, depth + 1);
    }
  }

  for (const root of roots) {
    visit(root, 0);
  }
  for (const s of spans) {
    if (!visited.has(s.span_id)) {
      visit(s, 0);
    }
  }

  return ordered;
}

export function TraceWaterfall({ trace }: { trace: TraceDetailResponse }) {
  const ordered = useMemo(() => buildHierarchy(trace.spans), [trace.spans]);
  const [selectedSpan, setSelectedSpan] = useState<SpanDetail | null>(
    ordered[0]?.span ?? null,
  );

  const activeSpan = selectedSpan ?? ordered[0]?.span ?? null;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="font-mono text-sm">
              Trace {trace.trace_id}
            </CardTitle>
            <p className="text-xs text-mutedForeground">
              {trace.span_count} spans across{" "}
              {trace.services.join(", ") || "unknown"}
            </p>
          </div>
          <div className="flex gap-1.5">
            {trace.services.map((svc) => (
              <Badge key={svc} variant="info">
                {svc}
              </Badge>
            ))}
          </div>
        </CardHeader>

        <CardContent className="space-y-1.5">
          {ordered.map(({ span, depth, offsetPct, widthPct }) => {
            const isError =
              span.status_code === "STATUS_CODE_ERROR" ||
              span.status_code === "Error";
            const isSelected = activeSpan?.span_id === span.span_id;

            return (
              <button
                key={span.span_id}
                type="button"
                onClick={() => setSelectedSpan(span)}
                className={`grid w-full grid-cols-12 items-center gap-3 rounded px-2 py-1.5 text-left text-xs transition-colors ${
                  isSelected
                    ? "bg-surfaceElevated ring-1 ring-borderStrong"
                    : "hover:bg-surfaceElevated/50"
                }`}
              >
                <div
                  className="col-span-5 truncate font-mono"
                  style={{ paddingLeft: `${depth * 14}px` }}
                >
                  <span className="text-mutedForeground">
                    {depth > 0 ? "└ " : ""}
                  </span>
                  <span className={isError ? "text-red-400" : "text-foreground"}>
                    {span.span_name}
                  </span>
                </div>
                <div className="col-span-2 truncate text-mutedForeground">
                  {span.service_name}
                </div>
                <div className="col-span-4">
                  <div className="relative h-3 w-full rounded bg-background">
                    <div
                      className={`absolute top-0 h-3 rounded ${
                        isError ? "bg-red-500/80" : "bg-sky-500/80"
                      }`}
                      style={{
                        left: `${offsetPct}%`,
                        width: `${widthPct}%`,
                      }}
                    />
                  </div>
                </div>
                <div className="col-span-1 text-right font-mono tabular-nums text-mutedForeground">
                  {formatDurationMs(span.duration_ms)}
                </div>
              </button>
            );
          })}
        </CardContent>
      </Card>

      {activeSpan && (
        <Card>
          <CardHeader>
            <CardTitle className="text-xs font-semibold uppercase tracking-wider text-mutedForeground">
              Span Inspector · {activeSpan.span_name}
            </CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 text-xs md:grid-cols-2">
            <div className="space-y-1.5">
              <div>
                <span className="text-mutedForeground">Span ID: </span>
                <span className="font-mono">{activeSpan.span_id}</span>
              </div>
              <div>
                <span className="text-mutedForeground">Parent Span ID: </span>
                <span className="font-mono">
                  {activeSpan.parent_span_id || "(root)"}
                </span>
              </div>
              <div>
                <span className="text-mutedForeground">Kind: </span>
                <span>{activeSpan.span_kind}</span>
              </div>
              <div>
                <span className="text-mutedForeground">Status: </span>
                <span>{activeSpan.status_code}</span>
                {activeSpan.status_message && ` (${activeSpan.status_message})`}
              </div>
              <div>
                <span className="text-mutedForeground">Started: </span>
                <span>{formatTimestamp(activeSpan.start_time)}</span>
              </div>
            </div>

            <div>
              <p className="mb-1.5 font-medium text-mutedForeground">
                Span Attributes
              </p>
              {Object.keys(activeSpan.span_attributes).length === 0 ? (
                <p className="text-mutedForeground">No span attributes.</p>
              ) : (
                <div className="max-h-40 space-y-1 overflow-y-auto rounded border border-borderSubtle bg-background p-2 font-mono text-[11px]">
                  {Object.entries(activeSpan.span_attributes).map(([k, v]) => (
                    <div key={k} className="flex justify-between gap-3">
                      <span className="text-sky-400">{k}</span>
                      <span className="truncate text-foreground">{v}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

