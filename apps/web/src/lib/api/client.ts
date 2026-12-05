import type {
  ApiInfoResponse,
  DeploymentCorrelationResponse,
  DeploymentListResponse,
  DeploymentRead,
  HealthResponse,
  IncidentListResponse,
  IncidentRead,
  PipelineMetricsResponse,
  ProjectListResponse,
  ReadinessResponse,
  ServiceListResponse,
  ServiceMapResponse,
  TelemetryOverviewResponse,
  TraceDetailResponse,
  TraceListResponse,
} from "./types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/+$/, "") ||
  "http://127.0.0.1:8000";

export class NexusApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "NexusApiError";
    this.status = status;
    this.code = code;
  }
}

async function requestJson<T>(
  path: string,
  options?: RequestInit,
): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...options?.headers,
      },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new NexusApiError(
      0,
      "network_error",
      `Unable to reach NEXUS API at ${API_BASE_URL}.`,
    );
  }

  if (!response.ok) {
    let code = "api_error";
    let message = `Request failed with status ${response.status}`;
    try {
      const body = await response.json();
      if (body?.error?.code) code = String(body.error.code);
      if (body?.error?.message) message = String(body.error.message);
    } catch {
      // ignore non-JSON error body
    }
    throw new NexusApiError(response.status, code, message);
  }

  return (await response.json()) as T;
}

export const nexusApi = {
  getHealth: (signal?: AbortSignal) =>
    requestJson<HealthResponse>("/health", { signal }),

  getReady: async (signal?: AbortSignal): Promise<ReadinessResponse> => {
    const response = await fetch(`${API_BASE_URL}/ready`, { signal });
    return (await response.json()) as ReadinessResponse;
  },

  getApiInfo: (signal?: AbortSignal) =>
    requestJson<ApiInfoResponse>("/api/v1", { signal }),

  listProjects: (signal?: AbortSignal) =>
    requestJson<ProjectListResponse>("/api/v1/projects?limit=50", { signal }),

  getTelemetryOverview: (windowMinutes = 60, signal?: AbortSignal) =>
    requestJson<TelemetryOverviewResponse>(
      `/api/v1/telemetry/overview?window_minutes=${windowMinutes}`,
      { signal },
    ),

  listTelemetryServices: (windowMinutes = 60, signal?: AbortSignal) =>
    requestJson<ServiceListResponse>(
      `/api/v1/telemetry/services?window_minutes=${windowMinutes}&limit=50`,
      { signal },
    ),

  listTraces: (
    params: {
      windowMinutes?: number;
      serviceName?: string;
      statusCode?: "OK" | "ERROR";
      limit?: number;
      offset?: number;
    },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    qs.set("window_minutes", String(params.windowMinutes ?? 60));
    qs.set("limit", String(params.limit ?? 20));
    qs.set("offset", String(params.offset ?? 0));
    if (params.serviceName) qs.set("service_name", params.serviceName);
    if (params.statusCode) qs.set("status_code", params.statusCode);
    return requestJson<TraceListResponse>(
      `/api/v1/telemetry/traces?${qs.toString()}`,
      { signal },
    );
  },

  getTraceDetail: (traceId: string, signal?: AbortSignal) =>
    requestJson<TraceDetailResponse>(
      `/api/v1/telemetry/traces/${encodeURIComponent(traceId)}`,
      { signal },
    ),

  getPipelineMetrics: (windowMinutes = 60, signal?: AbortSignal) =>
    requestJson<PipelineMetricsResponse>(
      `/api/v1/telemetry/metrics?window_minutes=${windowMinutes}`,
      { signal },
    ),

  getServiceMap: (windowMinutes = 60, signal?: AbortSignal) =>
    requestJson<ServiceMapResponse>(
      `/api/v1/telemetry/service-map?window_minutes=${windowMinutes}`,
      { signal },
    ),

  listDeployments: (signal?: AbortSignal) =>
    requestJson<DeploymentListResponse>("/api/v1/deployments?limit=25", {
      signal,
    }),

  getDeploymentTelemetry: (
    deploymentId: string,
    windowMinutes = 30,
    signal?: AbortSignal,
  ) =>
    requestJson<DeploymentCorrelationResponse>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/telemetry?window_minutes=${windowMinutes}`,
      { signal },
    ),

  createDeployment: (payload: {
    service_name: string;
    environment: string;
    version: string;
    commit_sha?: string;
    repository?: string;
    status: string;
    notes?: string;
  }) =>
    requestJson<DeploymentRead>("/api/v1/deployments", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listIncidents: (signal?: AbortSignal) =>
    requestJson<IncidentListResponse>("/api/v1/incidents?limit=25", { signal }),

  createIncident: (payload: {
    title: string;
    service_name: string;
    severity: string;
    status: string;
    summary?: string;
    related_trace_id?: string;
  }) =>
    requestJson<IncidentRead>("/api/v1/incidents", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

