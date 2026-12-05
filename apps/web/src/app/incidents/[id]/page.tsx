"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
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
import { nexusApi } from "@/lib/api/client";
import { formatDurationMs, formatTimestamp, shortId } from "@/lib/utils";

export default function IncidentDetailPage() {
  const params = useParams<{ id: string }>();
  const incidentId = params.id;
  const queryClient = useQueryClient();

  const [noteText, setNoteText] = useState("");
  const [resolutionNotes, setResolutionNotes] = useState("");

  const detailQuery = useQuery({
    queryKey: ["incident-detail", incidentId],
    queryFn: ({ signal }) => nexusApi.getIncidentDetail(incidentId, signal),
  });

  const investigationQuery = useQuery({
    queryKey: ["incident-investigation", incidentId],
    queryFn: ({ signal }) =>
      nexusApi.getIncidentInvestigation(incidentId, signal),
  });

  const transitionMutation = useMutation({
    mutationFn: (nextStatus: string) =>
      nexusApi.transitionIncident(incidentId, {
        status: nextStatus,
        actor: "engineer",
        resolution_notes:
          nextStatus === "resolved" ? resolutionNotes.trim() || undefined : undefined,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["incident-detail", incidentId],
      });
      queryClient.invalidateQueries({ queryKey: ["incidents"] });
    },
  });

  const noteMutation = useMutation({
    mutationFn: () =>
      nexusApi.addIncidentNote(incidentId, {
        actor: "engineer",
        message: noteText.trim(),
      }),
    onSuccess: () => {
      setNoteText("");
      queryClient.invalidateQueries({
        queryKey: ["incident-detail", incidentId],
      });
    },
  });

  if (detailQuery.isLoading) {
    return (
      <StatePanel
        kind="loading"
        title="Loading incident investigation"
        description="Fetching incident timeline and evidence..."
      />
    );
  }

  if (detailQuery.isError || !detailQuery.data) {
    return (
      <StatePanel
        kind="error"
        title="Unable to load incident"
        description={detailQuery.error?.message ?? "Incident not found."}
        onRetry={() => detailQuery.refetch()}
      />
    );
  }

  const { incident, timeline, recent_deployments } = detailQuery.data;
  const inv = investigationQuery.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Badge
              variant={
                incident.severity === "sev1" || incident.severity === "sev2"
                  ? "danger"
                  : "warning"
              }
            >
              {incident.severity.toUpperCase()}
            </Badge>
            <Badge
              variant={incident.status === "resolved" ? "success" : "info"}
            >
              {incident.status}
            </Badge>
            <h1 className="text-lg font-semibold tracking-tight">
              {incident.title}
            </h1>
          </div>
          <p className="mt-1 text-xs text-mutedForeground">
            Service: {incident.service_name} · Opened{" "}
            {formatTimestamp(incident.created_at)}
            {detailQuery.data.acknowledged_at &&
              ` · Acknowledged ${formatTimestamp(detailQuery.data.acknowledged_at)}`}
            {detailQuery.data.resolved_at &&
              ` · Resolved ${formatTimestamp(detailQuery.data.resolved_at)}`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {incident.status === "open" && (
            <Button
              size="sm"
              variant="primary"
              disabled={transitionMutation.isPending}
              onClick={() => transitionMutation.mutate("investigating")}
            >
              Acknowledge
            </Button>
          )}
          {(incident.status === "open" ||
            incident.status === "investigating") && (
            <Button
              size="sm"
              disabled={transitionMutation.isPending}
              onClick={() => transitionMutation.mutate("mitigated")}
            >
              Mark Mitigated
            </Button>
          )}
          {incident.status !== "resolved" && (
            <Button
              size="sm"
              variant="primary"
              disabled={transitionMutation.isPending}
              onClick={() => transitionMutation.mutate("resolved")}
            >
              Resolve
            </Button>
          )}
        </div>
      </div>

      {incident.status !== "resolved" && (
        <input
          aria-label="Resolution notes"
          placeholder="Optional resolution notes before resolving..."
          value={resolutionNotes}
          onChange={(e) => setResolutionNotes(e.target.value)}
          className="h-9 w-full rounded-md border border-borderSubtle bg-surface px-3 text-xs text-foreground"
        />
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Evidence-Backed Investigation</CardTitle>
            <CardDescription>
              {inv?.disclaimer ??
                "Separating observed telemetry evidence from hypotheses."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {investigationQuery.isLoading ? (
              <StatePanel
                kind="loading"
                title="Gathering telemetry evidence"
                description="Querying ClickHouse for failing and slow spans..."
              />
            ) : inv?.telemetry_status === "unavailable" ? (
              <StatePanel
                kind="unavailable"
                title="Telemetry storage unavailable"
                description="ClickHouse could not be reached for span evidence."
              />
            ) : (
              <>
                <div>
                  <p className="mb-1.5 font-medium text-mutedForeground">
                    Impacted Services
                  </p>
                  {inv?.impacted_services.length ? (
                    <div className="flex flex-wrap gap-1.5">
                      {inv.impacted_services.map((s) => (
                        <Badge key={s} variant="danger">
                          {s}
                        </Badge>
                      ))}
                    </div>
                  ) : (
                    <p className="text-mutedForeground">
                      No failing spans observed in this window.
                    </p>
                  )}
                </div>

                <div>
                  <p className="mb-1.5 font-medium text-mutedForeground">
                    Observed Evidence
                  </p>
                  {inv?.observed_evidence.length ? (
                    <ul className="space-y-1.5">
                      {inv.observed_evidence.map((ev, idx) => (
                        <li
                          key={`${ev.reference_id}-${idx}`}
                          className="rounded border border-borderSubtle bg-background p-2"
                        >
                          <p>{ev.summary}</p>
                          {ev.kind === "failing_span" && (
                            <Link
                              href={`/traces?traceId=${ev.reference_id}`}
                              className="font-mono text-sky-400 hover:underline"
                            >
                              Inspect Trace {shortId(ev.reference_id, 14)}
                            </Link>
                          )}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-mutedForeground">No evidence recorded.</p>
                  )}
                </div>

                <div>
                  <p className="mb-1.5 font-medium text-mutedForeground">
                    Hypotheses (Non-Causal)
                  </p>
                  {inv?.hypotheses.length ? (
                    <ul className="space-y-1.5">
                      {inv.hypotheses.map((h, idx) => (
                        <li
                          key={idx}
                          className="rounded border border-borderSubtle bg-background p-2"
                        >
                          <Badge variant="warning" className="mb-1">
                            confidence: {h.confidence}
                          </Badge>
                          <p>{h.statement}</p>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-mutedForeground">
                      Insufficient evidence for hypotheses.
                    </p>
                  )}
                </div>
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Incident Timeline &amp; Deployments</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (noteText.trim()) noteMutation.mutate();
              }}
              className="flex gap-2"
            >
              <input
                aria-label="Timeline note"
                placeholder="Add investigation note..."
                value={noteText}
                onChange={(e) => setNoteText(e.target.value)}
                className="h-8 flex-1 rounded-md border border-borderSubtle bg-background px-2.5 text-xs"
              />
              <Button
                type="submit"
                size="sm"
                variant="primary"
                disabled={noteMutation.isPending}
              >
                Add Note
              </Button>
            </form>

            <div className="space-y-2">
              {timeline.map((ev) => (
                <div
                  key={ev.id}
                  className="rounded border border-borderSubtle bg-background p-2.5"
                >
                  <div className="flex items-center justify-between text-[11px] text-mutedForeground">
                    <span className="font-medium text-foreground">
                      {ev.event_type} · {ev.actor}
                    </span>
                    <span>{formatTimestamp(ev.created_at)}</span>
                  </div>
                  <p className="mt-1">{ev.message}</p>
                </div>
              ))}
            </div>

            <div>
              <p className="mb-1.5 font-medium text-mutedForeground">
                Recent Deployments ({recent_deployments.length})
              </p>
              {recent_deployments.length === 0 ? (
                <p className="text-mutedForeground">
                  No deployments recorded for {incident.service_name}.
                </p>
              ) : (
                <div className="space-y-1.5">
                  {recent_deployments.map((d) => (
                    <div
                      key={d.id}
                      className="flex justify-between rounded border border-borderSubtle bg-background px-2.5 py-1.5"
                    >
                      <span className="font-mono">
                        {d.version} ({d.environment})
                      </span>
                      <span className="text-mutedForeground">
                        {formatTimestamp(d.deployed_at)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      </div>

      {inv && inv.failing_spans.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Failing Spans ({inv.failing_spans.length})</CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-xs">
              <thead>
                <tr className="border-b border-borderSubtle text-mutedForeground">
                  <th className="py-2 pr-4 font-medium">Trace ID</th>
                  <th className="py-2 pr-4 font-medium">Service</th>
                  <th className="py-2 pr-4 font-medium">Span</th>
                  <th className="py-2 pr-4 font-medium">Duration</th>
                  <th className="py-2 font-medium">Error Message</th>
                </tr>
              </thead>
              <tbody>
                {inv.failing_spans.map((s) => (
                  <tr
                    key={`${s.trace_id}-${s.span_id}`}
                    className="border-b border-borderSubtle/60"
                  >
                    <td className="py-2 pr-4 font-mono">
                      <Link
                        href={`/traces?traceId=${s.trace_id}`}
                        className="text-sky-400 hover:underline"
                      >
                        {shortId(s.trace_id, 14)}
                      </Link>
                    </td>
                    <td className="py-2 pr-4">{s.service_name}</td>
                    <td className="py-2 pr-4 font-mono">{s.span_name}</td>
                    <td className="py-2 pr-4 tabular-nums">
                      {formatDurationMs(s.duration_ms)}
                    </td>
                    <td className="py-2 text-red-400">
                      {s.status_message || "Error"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

