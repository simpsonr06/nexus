export interface HealthResponse {
  status: "ok";
  service: string;
  version: string;
}

export interface ReadinessResponse {
  status: "ready" | "not_ready";
  checks: {
    database: "ok" | "unavailable" | "not_configured";
  };
}

export interface ApiInfoResponse {
  name: string;
  version: string;
  environment: string;
  docs_url: string;
}

export interface ProjectRead {
  id: string;
  organisation_id: string | null;
  name: string;
  description: string | null;
  environment: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectListResponse {
  items: ProjectRead[];
  total: number;
  limit: number;
  offset: number;
}

export interface TelemetryOverviewResponse {
  window_minutes: number;
  total_traces: number;
  total_spans: number;
  error_spans: number;
  services_count: number;
  avg_duration_ms: number;
  prometheus_status: "ok" | "unavailable" | "not_configured";
}

export type TelemetrySource =
  | "sample_app"
  | "nexus_platform"
  | "external_service";

export interface ServiceSummary {
  service_name: string;
  telemetry_source: TelemetrySource;
  trace_count: number;
  span_count: number;
  error_count: number;
  avg_duration_ms: number;
}

export interface ServiceListResponse {
  window_minutes: number;
  items: ServiceSummary[];
}

export interface TraceSummary {
  trace_id: string;
  service_name: string;
  telemetry_source: TelemetrySource;
  root_span_name: string;
  start_time: string;
  duration_ms: number;
  span_count: number;
  error_count: number;
  status: "OK" | "ERROR";
}

export interface TraceListResponse {
  window_minutes: number;
  items: TraceSummary[];
  limit: number;
  offset: number;
}

export interface SpanDetail {
  trace_id: string;
  span_id: string;
  parent_span_id: string;
  service_name: string;
  span_name: string;
  span_kind: string;
  start_time: string;
  duration_ms: number;
  status_code: string;
  status_message: string;
  span_attributes: Record<string, string>;
  resource_attributes: Record<string, string>;
}

export interface TraceDetailResponse {
  trace_id: string;
  span_count: number;
  services: string[];
  spans: SpanDetail[];
}

export interface MetricSample {
  metric_name: string;
  labels: Record<string, string>;
  value: number;
}

export interface PipelineMetricsResponse {
  prometheus_url: string;
  targets_up: number;
  targets_total: number;
  collector_metrics: MetricSample[];
  application_metrics: MetricSample[];
}

export interface ServiceMapNode {
  service_name: string;
  telemetry_source: TelemetrySource;
  span_count: number;
  error_count: number;
  avg_duration_ms: number;
  last_seen: string | null;
}

export interface ServiceMapEdge {
  source: string;
  target: string;
  call_count: number;
  error_count: number;
  error_ratio: number;
  avg_duration_ms: number;
  last_seen: string | null;
}

export interface ServiceMapResponse {
  window_minutes: number;
  nodes: ServiceMapNode[];
  edges: ServiceMapEdge[];
}

export interface DeploymentRead {
  id: string;
  service_name: string;
  environment: string;
  version: string;
  commit_sha: string | null;
  repository: string | null;
  status: string;
  notes: string | null;
  deployed_at: string;
}

export interface DeploymentListResponse {
  items: DeploymentRead[];
  total: number;
}

export interface DeploymentWindowStats {
  span_count: number;
  error_count: number;
  avg_duration_ms: number;
}

export interface DeploymentCorrelationResponse {
  deployment: DeploymentRead;
  window_minutes: number;
  telemetry_status: "ok" | "unavailable";
  before: DeploymentWindowStats | null;
  after: DeploymentWindowStats | null;
  correlation_note: string;
}

export interface IncidentRead {
  id: string;
  title: string;
  service_name: string;
  severity: string;
  status: string;
  summary: string | null;
  related_trace_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface IncidentListResponse {
  items: IncidentRead[];
  total: number;
}

export interface AlertRuleRead {
  id: string;
  name: string;
  service_name: string;
  metric_type: string;
  threshold: number;
  window_minutes: number;
  severity: string;
  enabled: boolean;
  cooldown_minutes: number;
  last_evaluated_at: string | null;
  last_outcome: string | null;
  created_at: string;
}

export interface AlertRuleListResponse {
  items: AlertRuleRead[];
  total: number;
}

export interface AlertEvaluationOutcome {
  rule_id: string;
  rule_name: string;
  service_name: string;
  outcome: string;
  observed_value: number | null;
  threshold: number;
  incident_id: string | null;
}

export interface AlertEvaluationSummary {
  evaluated_rules: number;
  firing_count: number;
  incidents_created: number;
  outcomes: AlertEvaluationOutcome[];
}

export interface IncidentEventRead {
  id: string;
  incident_id: string;
  event_type: string;
  actor: string;
  message: string;
  created_at: string;
}

export interface AlertEventRead {
  id: string;
  rule_id: string;
  incident_id: string | null;
  status: string;
  observed_value: number;
  threshold: number;
  sample_trace_ids: string[];
  fired_at: string;
  resolved_at: string | null;
}

export interface IncidentDetailResponse {
  incident: IncidentRead;
  acknowledged_at: string | null;
  resolved_at: string | null;
  resolution_notes: string | null;
  rule_id: string | null;
  timeline: IncidentEventRead[];
  alerts: AlertEventRead[];
  recent_deployments: DeploymentRead[];
}

export interface InvestigationEvidenceSpan {
  trace_id: string;
  span_id: string;
  service_name: string;
  span_name: string;
  start_time: string;
  duration_ms: number;
  status_message: string;
}

export interface InvestigationFinding {
  kind: string;
  summary: string;
  reference_id: string;
}

export interface InvestigationHypothesis {
  statement: string;
  confidence: string;
  supporting_references: string[];
}

export interface IncidentInvestigationResponse {
  incident_id: string;
  service_name: string;
  telemetry_status: "ok" | "unavailable";
  impacted_services: string[];
  failing_spans: InvestigationEvidenceSpan[];
  slowest_spans: InvestigationEvidenceSpan[];
  recent_deployments: DeploymentRead[];
  observed_evidence: InvestigationFinding[];
  hypotheses: InvestigationHypothesis[];
  disclaimer: string;
}

export interface SloRead {
  id: string;
  name: string;
  service_name: string;
  sli_type: string;
  target_percentage: number;
  latency_threshold_ms: number | null;
  window_days: number;
  description: string | null;
  created_at: string;
}

export interface SloListResponse {
  items: SloRead[];
  total: number;
}

export interface SloStatusResponse {
  slo: SloRead;
  status: "healthy" | "at_risk" | "breached" | "insufficient_data" | "unavailable";
  total_events: number;
  good_events: number;
  bad_events: number;
  sli_percentage: number | null;
  error_budget_total: number;
  error_budget_remaining: number;
  error_budget_remaining_pct: number | null;
  burn_rate: number | null;
  window_minutes: number;
}

export type UserRole = "admin" | "operator" | "viewer";

export interface UserRead {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface TokenPairResponse {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in_seconds: number;
  user: UserRead;
}

export type PlatformStatus = "healthy" | "degraded" | "unavailable" | "unknown";

export interface PostgresPoolHealth {
  status: PlatformStatus;
  pool_size: number;
  checked_out: number;
  overflow: number;
}

export interface BackgroundTaskHealth {
  name: string;
  state: "running" | "degraded" | "stopped";
  last_started_at: string | null;
  last_success_at: string | null;
  last_failure_at: string | null;
  last_error_type: string | null;
  consecutive_failures: number;
  last_duration_ms: number | null;
  lag_seconds: number | null;
}

export interface ApiSelfMetrics {
  total_requests: number;
  error_requests: number;
  error_rate: number;
  avg_latency_ms: number;
}

export interface TelemetryPipelineHealth {
  collector_status: PlatformStatus;
  ingestion_status: PlatformStatus;
  accepted_spans: number | null;
  exported_spans: number | null;
  failed_exports: number | null;
  dropped_spans: number | null;
  queue_size: number | null;
  queue_capacity: number | null;
}

export interface PlatformHealthResponse {
  overall_status: PlatformStatus;
  api_status: PlatformStatus;
  api_version: string;
  environment: string;
  otel_enabled: boolean;
  postgres: PostgresPoolHealth;
  clickhouse_status: PlatformStatus;
  prometheus_status: PlatformStatus;
  otel_collector_status: PlatformStatus;
  background_tasks: Record<string, BackgroundTaskHealth>;
  api_metrics: ApiSelfMetrics;
  telemetry_pipeline: TelemetryPipelineHealth;
}

