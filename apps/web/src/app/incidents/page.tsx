"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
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
import { formatTimestamp, shortId } from "@/lib/utils";

export default function IncidentsPage() {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [serviceName, setServiceName] = useState("nexus-demo-store");
  const [severity, setSeverity] = useState("sev2");
  const [traceId, setTraceId] = useState("");

  const incidentsQuery = useQuery({
    queryKey: ["incidents"],
    queryFn: ({ signal }) => nexusApi.listIncidents(signal),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      nexusApi.createIncident({
        title: title.trim(),
        service_name: serviceName.trim(),
        severity,
        status: "open",
        related_trace_id: traceId.trim() || undefined,
      }),
    onSuccess: () => {
      setTitle("");
      setTraceId("");
      queryClient.invalidateQueries({ queryKey: ["incidents"] });
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-lg font-semibold tracking-tight">Incidents</h1>
        <p className="text-xs text-mutedForeground">
          Reliability incident log stored in PostgreSQL with trace references
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Log Incident</CardTitle>
          <CardDescription>
            Record a real reliability incident and optionally link a 32-char trace ID
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (title.trim() && serviceName.trim()) {
                createMutation.mutate();
              }
            }}
            className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5"
          >
            <input
              aria-label="Incident title"
              placeholder="Incident title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
              className="h-9 rounded-md border border-borderSubtle bg-background px-2.5 text-xs text-foreground lg:col-span-2"
            />
            <input
              aria-label="Incident service"
              placeholder="Service name"
              value={serviceName}
              onChange={(e) => setServiceName(e.target.value)}
              required
              className="h-9 rounded-md border border-borderSubtle bg-background px-2.5 text-xs text-foreground"
            />
            <input
              aria-label="Related trace ID"
              placeholder="Trace ID (optional)"
              value={traceId}
              onChange={(e) => setTraceId(e.target.value)}
              className="h-9 rounded-md border border-borderSubtle bg-background px-2.5 font-mono text-xs text-foreground"
            />
            <div className="flex gap-2">
              <select
                aria-label="Severity"
                value={severity}
                onChange={(e) => setSeverity(e.target.value)}
                className="h-9 flex-1 rounded-md border border-borderSubtle bg-background px-2 text-xs text-foreground"
              >
                <option value="sev1">sev1</option>
                <option value="sev2">sev2</option>
                <option value="sev3">sev3</option>
                <option value="sev4">sev4</option>
              </select>
              <Button
                type="submit"
                variant="primary"
                disabled={createMutation.isPending}
              >
                Create
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {incidentsQuery.isLoading ? (
        <StatePanel
          kind="loading"
          title="Loading incidents"
          description="Querying PostgreSQL incidents table..."
        />
      ) : incidentsQuery.isError ? (
        <StatePanel
          kind="error"
          title="Unable to load incidents"
          description={incidentsQuery.error.message}
          onRetry={() => incidentsQuery.refetch()}
        />
      ) : (incidentsQuery.data?.items.length ?? 0) === 0 ? (
        <StatePanel
          kind="empty"
          title="No incidents reported"
          description="No active or historical incidents exist in PostgreSQL."
        />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>
              Incident Timeline ({incidentsQuery.data?.total ?? 0})
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {incidentsQuery.data?.items.map((inc) => (
              <div
                key={inc.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-borderSubtle bg-background p-3 text-xs"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <Badge
                      variant={
                        inc.severity === "sev1" || inc.severity === "sev2"
                          ? "danger"
                          : "warning"
                      }
                    >
                      {inc.severity.toUpperCase()}
                    </Badge>
                    <Badge variant="info">{inc.status}</Badge>
                    <span className="font-medium text-foreground">
                      {inc.title}
                    </span>
                  </div>
                  <p className="text-mutedForeground">
                    Service: {inc.service_name} · Opened{" "}
                    {formatTimestamp(inc.created_at)}
                  </p>
                </div>
                {inc.related_trace_id && (
                  <Link
                    href={`/traces?traceId=${inc.related_trace_id}`}
                    className="font-mono text-sky-400 hover:underline"
                  >
                    Trace {shortId(inc.related_trace_id, 14)}
                  </Link>
                )}
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

