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
import { getStoredSession } from "@/lib/auth/session";
import type { AlertEvaluationSummary, SloRead } from "@/lib/api/types";
import { formatTimestamp, shortId } from "@/lib/utils";

function SloRow({ slo }: { slo: SloRead }) {
  const statusQuery = useQuery({
    queryKey: ["slo-status", slo.id],
    queryFn: ({ signal }) => nexusApi.getSloStatus(slo.id, signal),
  });

  const data = statusQuery.data;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-borderSubtle bg-background p-3 text-xs">
      <div>
        <p className="font-medium text-foreground">{slo.name}</p>
        <p className="text-mutedForeground">
          {slo.service_name} · {slo.sli_type} target {slo.target_percentage}% ({slo.window_days}d)
        </p>
      </div>
      <div className="flex items-center gap-3">
        {statusQuery.isLoading ? (
          <Badge variant="default">Calculating</Badge>
        ) : data ? (
          <>
            <span className="font-mono text-mutedForeground">
              SLI: {data.sli_percentage !== null ? `${data.sli_percentage}%` : "—"} ·
              Budget Left:{" "}
              {data.error_budget_remaining_pct !== null
                ? `${data.error_budget_remaining_pct}%`
                : "—"}
            </span>
            <Badge
              variant={
                data.status === "healthy"
                  ? "success"
                  : data.status === "breached"
                    ? "danger"
                    : "warning"
              }
            >
              {data.status}
            </Badge>
          </>
        ) : null}
      </div>
    </div>
  );
}

export default function IncidentsPage() {
  const queryClient = useQueryClient();
  const role = getStoredSession()?.user.role ?? "viewer";
  const isAdmin = role === "admin";
  const canOperate = role === "admin" || role === "operator";
  const [title, setTitle] = useState("");
  const [serviceName, setServiceName] = useState("order-service");
  const [severity, setSeverity] = useState("sev2");
  const [traceId, setTraceId] = useState("");

  const [ruleName, setRuleName] = useState("");
  const [ruleService, setRuleService] = useState("order-service");
  const [ruleMetric, setRuleMetric] = useState("error_rate");
  const [ruleThreshold, setRuleThreshold] = useState("0.05");
  const [evalResult, setEvalResult] = useState<AlertEvaluationSummary | null>(
    null,
  );

  const [sloName, setSloName] = useState("");
  const [sloService, setSloService] = useState("order-service");
  const [sloTarget, setSloTarget] = useState("99.0");

  const incidentsQuery = useQuery({
    queryKey: ["incidents"],
    queryFn: ({ signal }) => nexusApi.listIncidents(signal),
  });

  const rulesQuery = useQuery({
    queryKey: ["alert-rules"],
    queryFn: ({ signal }) => nexusApi.listAlertRules(signal),
  });

  const slosQuery = useQuery({
    queryKey: ["slos"],
    queryFn: ({ signal }) => nexusApi.listSlos(signal),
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

  const createRuleMutation = useMutation({
    mutationFn: () =>
      nexusApi.createAlertRule({
        name: ruleName.trim(),
        service_name: ruleService.trim(),
        metric_type: ruleMetric,
        threshold: Number(ruleThreshold),
        window_minutes: 60,
        severity: "sev2",
        cooldown_minutes: 15,
      }),
    onSuccess: () => {
      setRuleName("");
      queryClient.invalidateQueries({ queryKey: ["alert-rules"] });
    },
  });

  const evaluateMutation = useMutation({
    mutationFn: () => nexusApi.evaluateAlerts(),
    onSuccess: (summary) => {
      setEvalResult(summary);
      queryClient.invalidateQueries({ queryKey: ["incidents"] });
      queryClient.invalidateQueries({ queryKey: ["alert-rules"] });
    },
  });

  const createSloMutation = useMutation({
    mutationFn: () =>
      nexusApi.createSlo({
        name: sloName.trim(),
        service_name: sloService.trim(),
        sli_type: "availability",
        target_percentage: Number(sloTarget),
        window_days: 7,
      }),
    onSuccess: () => {
      setSloName("");
      queryClient.invalidateQueries({ queryKey: ["slos"] });
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">
            Incidents & Alerting
          </h1>
          <p className="text-xs text-mutedForeground">
            Automated telemetry alerting, SLO error budgets, and root cause investigation
          </p>
        </div>
        {canOperate && (
          <Button
            variant="primary"
            size="sm"
            disabled={evaluateMutation.isPending}
            onClick={() => evaluateMutation.mutate()}
          >
            {evaluateMutation.isPending ? "Evaluating..." : "Evaluate Rules Now"}
          </Button>
        )}
      </div>

      {evalResult && (
        <Card>
          <CardHeader>
            <CardTitle>
              Evaluation Result: {evalResult.evaluated_rules} rules ·{" "}
              {evalResult.firing_count} firing · {evalResult.incidents_created} new
              incidents
            </CardTitle>
          </CardHeader>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Alert Rules ({rulesQuery.data?.total ?? 0})</CardTitle>
            <CardDescription>
              Evaluated against ClickHouse otel_traces
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {isAdmin && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (ruleName.trim() && ruleService.trim()) {
                    createRuleMutation.mutate();
                  }
                }}
                className="grid gap-2 sm:grid-cols-2"
              >
                <input
                  aria-label="Rule name"
                  placeholder="Rule name"
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  required
                  className="h-8 rounded-md border border-borderSubtle bg-background px-2.5 text-xs"
                />
                <input
                  aria-label="Rule service"
                  placeholder="Service name"
                  value={ruleService}
                  onChange={(e) => setRuleService(e.target.value)}
                  required
                  className="h-8 rounded-md border border-borderSubtle bg-background px-2.5 text-xs"
                />
                <select
                  aria-label="Metric type"
                  value={ruleMetric}
                  onChange={(e) => setRuleMetric(e.target.value)}
                  className="h-8 rounded-md border border-borderSubtle bg-background px-2 text-xs"
                >
                  <option value="error_rate">error_rate</option>
                  <option value="avg_latency_ms">avg_latency_ms</option>
                  <option value="p95_latency_ms">p95_latency_ms</option>
                </select>
                <div className="flex gap-2">
                  <input
                    aria-label="Threshold"
                    type="number"
                    step="any"
                    value={ruleThreshold}
                    onChange={(e) => setRuleThreshold(e.target.value)}
                    required
                    className="h-8 flex-1 rounded-md border border-borderSubtle bg-background px-2.5 text-xs"
                  />
                  <Button type="submit" size="sm" variant="primary">
                    Add Rule
                  </Button>
                </div>
              </form>
            )}

            {(rulesQuery.data?.items.length ?? 0) === 0 ? (
              <p className="text-xs text-mutedForeground">
                No alert rules configured yet.
              </p>
            ) : (
              <div className="space-y-2 text-xs">
                {rulesQuery.data?.items.map((r) => (
                  <div
                    key={r.id}
                    className="flex items-center justify-between rounded border border-borderSubtle bg-background px-3 py-2"
                  >
                    <div>
                      <p className="font-medium">{r.name}</p>
                      <p className="text-mutedForeground">
                        {r.service_name} · {r.metric_type} &gt;= {r.threshold}
                      </p>
                    </div>
                    <Badge
                      variant={
                        r.last_outcome === "firing" ||
                        r.last_outcome === "firing_deduplicated"
                          ? "danger"
                          : "default"
                      }
                    >
                      {r.last_outcome ?? "pending"}
                    </Badge>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>SLOs &amp; Error Budgets ({slosQuery.data?.total ?? 0})</CardTitle>
            <CardDescription>
              Availability compliance computed from real ClickHouse spans
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (sloName.trim() && sloService.trim()) {
                  createSloMutation.mutate();
                }
              }}
              className="grid gap-2 sm:grid-cols-3"
            >
              <input
                aria-label="SLO name"
                placeholder="SLO name"
                value={sloName}
                onChange={(e) => setSloName(e.target.value)}
                required
                className="h-8 rounded-md border border-borderSubtle bg-background px-2.5 text-xs"
              />
              <input
                aria-label="SLO service"
                placeholder="Service"
                value={sloService}
                onChange={(e) => setSloService(e.target.value)}
                required
                className="h-8 rounded-md border border-borderSubtle bg-background px-2.5 text-xs"
              />
              <div className="flex gap-2">
                <input
                  aria-label="Target percentage"
                  type="number"
                  step="0.1"
                  value={sloTarget}
                  onChange={(e) => setSloTarget(e.target.value)}
                  required
                  className="h-8 flex-1 rounded-md border border-borderSubtle bg-background px-2.5 text-xs"
                />
                <Button type="submit" size="sm" variant="primary">
                  Add SLO
                </Button>
              </div>
            </form>

            {(slosQuery.data?.items.length ?? 0) === 0 ? (
              <p className="text-xs text-mutedForeground">
                No SLOs defined yet.
              </p>
            ) : (
              <div className="space-y-2">
                {slosQuery.data?.items.map((slo) => (
                  <SloRow key={slo.id} slo={slo} />
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Log Manual Incident</CardTitle>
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
              Incidents ({incidentsQuery.data?.total ?? 0})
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
                    <Badge
                      variant={
                        inc.status === "resolved" ? "success" : "info"
                      }
                    >
                      {inc.status}
                    </Badge>
                    <Link
                      href={`/incidents/${inc.id}`}
                      className="font-medium text-sky-400 hover:underline"
                    >
                      {inc.title}
                    </Link>
                  </div>
                  <p className="text-mutedForeground">
                    Service: {inc.service_name} · Opened{" "}
                    {formatTimestamp(inc.created_at)}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  {inc.related_trace_id && (
                    <Link
                      href={`/traces?traceId=${inc.related_trace_id}`}
                      className="font-mono text-sky-400 hover:underline"
                    >
                      Trace {shortId(inc.related_trace_id, 12)}
                    </Link>
                  )}
                  <Link
                    href={`/incidents/${inc.id}`}
                    className="rounded border border-borderSubtle px-2.5 py-1 text-foreground hover:bg-surfaceElevated"
                  >
                    Investigate
                  </Link>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
