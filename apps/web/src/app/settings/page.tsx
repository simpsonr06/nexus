"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { StatePanel } from "@/components/ui/state-panel";
import { API_BASE_URL, nexusApi } from "@/lib/api/client";
import { formatTimestamp } from "@/lib/utils";

export default function SettingsPage() {
  const healthQuery = useQuery({
    queryKey: ["settings-health"],
    queryFn: ({ signal }) => nexusApi.getHealth(signal),
  });

  const readyQuery = useQuery({
    queryKey: ["settings-ready"],
    queryFn: ({ signal }) => nexusApi.getReady(signal),
  });

  const apiInfoQuery = useQuery({
    queryKey: ["settings-api-info"],
    queryFn: ({ signal }) => nexusApi.getApiInfo(signal),
  });

  const projectsQuery = useQuery({
    queryKey: ["settings-projects"],
    queryFn: ({ signal }) => nexusApi.listProjects(signal),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-lg font-semibold tracking-tight">Settings</h1>
        <p className="text-xs text-mutedForeground">
          NEXUS API connectivity, environment metadata, and registered projects
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>API Connectivity</CardTitle>
            <CardDescription>Backend endpoint and readiness probes</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5 text-xs">
            <div className="flex justify-between border-b border-borderSubtle pb-2">
              <span className="text-mutedForeground">Backend Base URL</span>
              <span className="font-mono">{API_BASE_URL}</span>
            </div>
            <div className="flex justify-between border-b border-borderSubtle pb-2">
              <span className="text-mutedForeground">Liveness (/health)</span>
              <Badge variant={healthQuery.isError ? "danger" : "success"}>
                {healthQuery.data?.status ?? (healthQuery.isError ? "offline" : "checking")}
              </Badge>
            </div>
            <div className="flex justify-between border-b border-borderSubtle pb-2">
              <span className="text-mutedForeground">Database (/ready)</span>
              <Badge
                variant={
                  readyQuery.data?.checks.database === "ok"
                    ? "success"
                    : "warning"
                }
              >
                {readyQuery.data?.checks.database ?? "checking"}
              </Badge>
            </div>
            <div className="flex justify-between">
              <span className="text-mutedForeground">Environment</span>
              <span className="font-mono">
                {apiInfoQuery.data?.environment ?? "—"}
              </span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Registered Projects</CardTitle>
            <CardDescription>
              Control-plane projects stored in PostgreSQL
            </CardDescription>
          </CardHeader>
          <CardContent>
            {projectsQuery.isLoading ? (
              <StatePanel
                kind="loading"
                title="Loading projects"
                description="Querying /api/v1/projects..."
              />
            ) : projectsQuery.isError ? (
              <StatePanel
                kind="error"
                title="Unable to load projects"
                description={projectsQuery.error.message}
              />
            ) : (projectsQuery.data?.items.length ?? 0) === 0 ? (
              <StatePanel
                kind="empty"
                title="No projects registered"
                description="Use POST /api/v1/projects to register services."
              />
            ) : (
              <div className="space-y-2 text-xs">
                {projectsQuery.data?.items.map((p) => (
                  <div
                    key={p.id}
                    className="flex items-center justify-between rounded border border-borderSubtle bg-background px-3 py-2"
                  >
                    <div>
                      <p className="font-medium">{p.name}</p>
                      <p className="text-[11px] text-mutedForeground">
                        {formatTimestamp(p.created_at)}
                      </p>
                    </div>
                    <Badge variant="info">{p.environment}</Badge>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

