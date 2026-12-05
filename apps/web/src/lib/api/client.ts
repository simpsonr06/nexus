import type {
  AlertEvaluationSummary,
  AlertRuleListResponse,
  AlertRuleRead,
  ApiInfoResponse,
  DeploymentCorrelationResponse,
  DeploymentListResponse,
  DeploymentRead,
  HealthResponse,
  IncidentDetailResponse,
  IncidentEventRead,
  IncidentInvestigationResponse,
  IncidentListResponse,
  IncidentRead,
  PipelineMetricsResponse,
  PlatformHealthResponse,
  ProjectListResponse,
  ReadinessResponse,
  ServiceListResponse,
  ServiceMapResponse,
  SloListResponse,
  SloRead,
  SloStatusResponse,
  TelemetryOverviewResponse,
  TokenPairResponse,
  TraceDetailResponse,
  TraceListResponse,
  UserRead,
} from "./types";
import {
  clearStoredSession,
  getStoredSession,
  setStoredSession,
} from "@/lib/auth/session";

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

let refreshInFlight: Promise<string | null> | null = null;

async function attemptTokenRefresh(): Promise<string | null> {
  const current = getStoredSession();
  if (!current?.refreshToken) return null;

  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const resp = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
          method: "POST",
          cache: "no-store",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: current.refreshToken }),
        });
        if (!resp.ok) {
          clearStoredSession();
          return null;
        }
        const data = (await resp.json()) as TokenPairResponse;
        setStoredSession({
          accessToken: data.access_token,
          refreshToken: data.refresh_token,
          user: data.user,
        });
        return data.access_token;
      } catch {
        clearStoredSession();
        return null;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

async function requestJson<T>(
  path: string,
  options?: RequestInit,
  allowRefresh = true,
): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  const session = getStoredSession();
  const authHeader: Record<string, string> = session?.accessToken
    ? { Authorization: `Bearer ${session.accessToken}` }
    : {};

  let response: Response;
  try {
    response = await fetch(url, {
      cache: "no-store",
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...authHeader,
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

  if (
    response.status === 401 &&
    allowRefresh &&
    !path.startsWith("/api/v1/auth/")
  ) {
    const newToken = await attemptTokenRefresh();
    if (newToken) {
      return requestJson<T>(path, options, false);
    }
  }

  if (!response.ok) {
    let code = "api_error";
    let message = `Request failed with status ${response.status}`;
    try {
      const body = await response.json();
      if (body?.error?.code) code = String(body.error.code);
      if (body?.error?.message) message = String(body.error.message);
      else if (body?.detail) message = String(body.detail);
    } catch {
      // ignore non-JSON error body
    }
    throw new NexusApiError(response.status, code, message);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export const nexusApi = {
  register: (payload: { email: string; full_name: string; password: string }) =>
    requestJson<UserRead>(
      "/api/v1/auth/register",
      { method: "POST", body: JSON.stringify(payload) },
      false,
    ),

  login: (payload: { email: string; password: string }) =>
    requestJson<TokenPairResponse>(
      "/api/v1/auth/login",
      { method: "POST", body: JSON.stringify(payload) },
      false,
    ),

  logout: (refreshToken: string) =>
    requestJson<void>(
      "/api/v1/auth/logout",
      { method: "POST", body: JSON.stringify({ refresh_token: refreshToken }) },
      false,
    ),

  getMe: (signal?: AbortSignal) =>
    requestJson<UserRead>("/api/v1/auth/me", { signal }),

  getHealth: (signal?: AbortSignal) =>
    requestJson<HealthResponse>("/health", { signal }),

  getPlatformHealth: (signal?: AbortSignal) =>
    requestJson<PlatformHealthResponse>("/api/v1/platform/health", { signal }),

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

  getIncidentDetail: (incidentId: string, signal?: AbortSignal) =>
    requestJson<IncidentDetailResponse>(
      `/api/v1/incidents/${encodeURIComponent(incidentId)}`,
      { signal },
    ),

  transitionIncident: (
    incidentId: string,
    payload: { status: string; actor?: string; resolution_notes?: string },
  ) =>
    requestJson<IncidentRead>(
      `/api/v1/incidents/${encodeURIComponent(incidentId)}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),

  addIncidentNote: (
    incidentId: string,
    payload: { actor?: string; message: string },
  ) =>
    requestJson<IncidentEventRead>(
      `/api/v1/incidents/${encodeURIComponent(incidentId)}/notes`,
      { method: "POST", body: JSON.stringify(payload) },
    ),

  getIncidentInvestigation: (incidentId: string, signal?: AbortSignal) =>
    requestJson<IncidentInvestigationResponse>(
      `/api/v1/incidents/${encodeURIComponent(incidentId)}/investigation?window_minutes=60`,
      { signal },
    ),

  listAlertRules: (signal?: AbortSignal) =>
    requestJson<AlertRuleListResponse>("/api/v1/alerts/rules", { signal }),

  createAlertRule: (payload: {
    name: string;
    service_name: string;
    metric_type: string;
    threshold: number;
    window_minutes: number;
    severity: string;
    cooldown_minutes: number;
  }) =>
    requestJson<AlertRuleRead>("/api/v1/alerts/rules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  evaluateAlerts: () =>
    requestJson<AlertEvaluationSummary>("/api/v1/alerts/evaluate", {
      method: "POST",
    }),

  listSlos: (signal?: AbortSignal) =>
    requestJson<SloListResponse>("/api/v1/slos", { signal }),

  createSlo: (payload: {
    name: string;
    service_name: string;
    sli_type: string;
    target_percentage: number;
    latency_threshold_ms?: number;
    window_days: number;
  }) =>
    requestJson<SloRead>("/api/v1/slos", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getSloStatus: (sloId: string, signal?: AbortSignal) =>
    requestJson<SloStatusResponse>(
      `/api/v1/slos/${encodeURIComponent(sloId)}/status`,
      { signal },
    ),
};

