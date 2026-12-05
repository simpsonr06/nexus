"use client";

import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { nexusApi } from "@/lib/api/client";
import {
  PlatformHealthView,
  statusVariant,
} from "@/components/platform/platform-health-view";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { StatePanel } from "@/components/ui/state-panel";

export default function PlatformHealthPage() {
  const query = useQuery({
    queryKey: ["platform-health"],
    queryFn: ({ signal }) => nexusApi.getPlatformHealth(signal),
    refetchInterval: 15_000,
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Platform Health</h1>
          <p className="text-xs text-mutedForeground">
            NEXUS self-observability across API, databases, background workers, and OTel pipeline.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {query.data && (
            <Badge variant={statusVariant(query.data.overall_status)}>
              Overall: {query.data.overall_status}
            </Badge>
          )}
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void query.refetch()}
            disabled={query.isFetching}
          >
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            Refresh
          </Button>
        </div>
      </div>

      {query.isLoading && (
        <StatePanel
          kind="loading"
          title="Loading platform health"
          description="Querying API, PostgreSQL, ClickHouse, Prometheus, and OTel Collector status."
        />
      )}

      {query.isError && (
        <StatePanel
          kind="error"
          title="Unable to load platform health"
          description={query.error instanceof Error ? query.error.message : "Unknown error"}
        />
      )}

      {query.data && <PlatformHealthView data={query.data} />}
    </div>
  );
}
