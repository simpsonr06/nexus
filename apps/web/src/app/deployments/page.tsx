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
import { formatTimestamp } from "@/lib/utils";

export default function DeploymentsPage() {
  const queryClient = useQueryClient();
  const [serviceName, setServiceName] = useState("nexus-demo-store");
  const [version, setVersion] = useState("");
  const [commitSha, setCommitSha] = useState("");
  const [repository, setRepository] = useState("simpsonr06/nexus");
  const [environment, setEnvironment] = useState("production");

  const [selectedDeploymentId, setSelectedDeploymentId] = useState<
    string | null
  >(null);

  const deploymentsQuery = useQuery({
    queryKey: ["deployments"],
    queryFn: ({ signal }) => nexusApi.listDeployments(signal),
  });

  const correlationQuery = useQuery({
    queryKey: ["deployment-correlation", selectedDeploymentId],
    queryFn: ({ signal }) =>
      nexusApi.getDeploymentTelemetry(selectedDeploymentId!, 30, signal),
    enabled: Boolean(selectedDeploymentId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      nexusApi.createDeployment({
        service_name: serviceName.trim(),
        version: version.trim(),
        commit_sha: commitSha.trim() || undefined,
        repository: repository.trim() || undefined,
        environment,
        status: "succeeded",
      }),
    onSuccess: () => {
      setVersion("");
      setCommitSha("");
      queryClient.invalidateQueries({ queryKey: ["deployments"] });
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-lg font-semibold tracking-tight">Deployments</h1>
        <p className="text-xs text-mutedForeground">
          Deployment metadata markers stored in PostgreSQL with GitHub and trace correlation
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Record Deployment Marker</CardTitle>
          <CardDescription>
            Register a release event to correlate with service traces
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (serviceName.trim() && version.trim()) {
                createMutation.mutate();
              }
            }}
            className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5"
          >
            <input
              aria-label="Service name"
              placeholder="Service name"
              value={serviceName}
              onChange={(e) => setServiceName(e.target.value)}
              required
              className="h-9 rounded-md border border-borderSubtle bg-background px-2.5 text-xs text-foreground"
            />
            <input
              aria-label="Version"
              placeholder="Version (e.g. v0.1.0)"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              required
              className="h-9 rounded-md border border-borderSubtle bg-background px-2.5 text-xs text-foreground"
            />
            <input
              aria-label="Commit SHA"
              placeholder="Commit SHA (optional)"
              value={commitSha}
              onChange={(e) => setCommitSha(e.target.value)}
              className="h-9 rounded-md border border-borderSubtle bg-background px-2.5 font-mono text-xs text-foreground"
            />
            <input
              aria-label="GitHub repository"
              placeholder="owner/repo"
              value={repository}
              onChange={(e) => setRepository(e.target.value)}
              className="h-9 rounded-md border border-borderSubtle bg-background px-2.5 text-xs text-foreground"
            />
            <div className="flex gap-2">
              <select
                aria-label="Environment"
                value={environment}
                onChange={(e) => setEnvironment(e.target.value)}
                className="h-9 flex-1 rounded-md border border-borderSubtle bg-background px-2 text-xs text-foreground"
              >
                <option value="production">production</option>
                <option value="staging">staging</option>
                <option value="development">development</option>
              </select>
              <Button
                type="submit"
                variant="primary"
                disabled={createMutation.isPending}
              >
                Record
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {deploymentsQuery.isLoading ? (
        <StatePanel
          kind="loading"
          title="Loading deployments"
          description="Querying PostgreSQL deployments table..."
        />
      ) : deploymentsQuery.isError ? (
        <StatePanel
          kind="error"
          title="Unable to load deployments"
          description={deploymentsQuery.error.message}
          onRetry={() => deploymentsQuery.refetch()}
        />
      ) : (deploymentsQuery.data?.items.length ?? 0) === 0 ? (
        <StatePanel
          kind="empty"
          title="No deployments recorded"
          description="No deployment markers exist yet. Record a deployment above or integrate CI webhooks."
        />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>
              Deployment History ({deploymentsQuery.data?.total ?? 0})
            </CardTitle>
          </CardHeader>
          <CardContent>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-borderSubtle text-mutedForeground">
                    <th className="py-2 pr-4 font-medium">Service</th>
                    <th className="py-2 pr-4 font-medium">Version</th>
                    <th className="py-2 pr-4 font-medium">Environment</th>
                    <th className="py-2 pr-4 font-medium">Commit</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 pr-4 font-medium">Deployed At</th>
                    <th className="py-2 font-medium">Telemetry</th>
                  </tr>
                </thead>
                <tbody>
                  {deploymentsQuery.data?.items.map((d) => (
                    <tr
                      key={d.id}
                      className="border-b border-borderSubtle/60 hover:bg-surfaceElevated/40"
                    >
                      <td className="py-2.5 pr-4 font-medium">
                        {d.service_name}
                      </td>
                      <td className="py-2.5 pr-4 font-mono">{d.version}</td>
                      <td className="py-2.5 pr-4">{d.environment}</td>
                      <td className="py-2.5 pr-4 font-mono text-mutedForeground">
                        {d.commit_sha ? (
                          d.repository ? (
                            <a
                              href={`https://github.com/${d.repository}/commit/${d.commit_sha}`}
                              target="_blank"
                              rel="noreferrer"
                              className="text-sky-400 hover:underline"
                            >
                              {d.commit_sha.slice(0, 7)}
                            </a>
                          ) : (
                            d.commit_sha.slice(0, 7)
                          )
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="py-2.5 pr-4">
                        <Badge
                          variant={
                            d.status === "succeeded" ? "success" : "warning"
                          }
                        >
                          {d.status}
                        </Badge>
                      </td>
                      <td className="py-2.5 pr-4 text-mutedForeground">
                        {formatTimestamp(d.deployed_at)}
                      </td>
                      <td className="flex items-center gap-3 py-2.5">
                        <button
                          type="button"
                          onClick={() => setSelectedDeploymentId(d.id)}
                          className="text-sky-400 hover:underline"
                        >
                          Correlate
                        </button>
                        <Link
                          href={`/traces?service=${encodeURIComponent(d.service_name)}`}
                          className="text-mutedForeground hover:text-foreground hover:underline"
                        >
                          Traces
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}

      {selectedDeploymentId && (
        <Card>
          <CardHeader>
            <CardTitle>Deployment Telemetry Correlation (±30m)</CardTitle>
            <CardDescription>
              {correlationQuery.data?.correlation_note ??
                "Comparing before/after telemetry windows."}
            </CardDescription>
          </CardHeader>
          <CardContent className="text-xs">
            {correlationQuery.isLoading ? (
              <StatePanel
                kind="loading"
                title="Correlating deployment window"
                description="Querying ClickHouse around deployment timestamp..."
              />
            ) : correlationQuery.isError ? (
              <StatePanel
                kind="error"
                title="Correlation failed"
                description={correlationQuery.error.message}
              />
            ) : correlationQuery.data?.telemetry_status === "unavailable" ? (
              <StatePanel
                kind="unavailable"
                title="ClickHouse unavailable"
                description="Telemetry comparison could not be computed."
              />
            ) : (
              <div className="grid gap-4 md:grid-cols-2">
                <div className="rounded border border-borderSubtle bg-background p-3">
                  <p className="font-medium text-mutedForeground">
                    Before Deployment
                  </p>
                  <p className="mt-1">
                    Spans: {correlationQuery.data?.before?.span_count ?? 0} ·
                    Errors: {correlationQuery.data?.before?.error_count ?? 0} ·
                    Avg: {correlationQuery.data?.before?.avg_duration_ms ?? 0} ms
                  </p>
                </div>
                <div className="rounded border border-borderSubtle bg-background p-3">
                  <p className="font-medium text-mutedForeground">
                    After Deployment
                  </p>
                  <p className="mt-1">
                    Spans: {correlationQuery.data?.after?.span_count ?? 0} ·
                    Errors: {correlationQuery.data?.after?.error_count ?? 0} ·
                    Avg: {correlationQuery.data?.after?.avg_duration_ms ?? 0} ms
                  </p>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

