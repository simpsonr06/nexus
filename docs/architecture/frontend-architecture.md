# NEXUS Frontend Architecture

## 1. Overview

The NEXUS web interface (`apps/web/`) is a **Next.js App Router** application written in strict **TypeScript**, styled with **Tailwind CSS** and **shadcn/ui**-aligned components in a dark-mode developer infrastructure theme.

## 2. Stack & Libraries

- **Framework**: Next.js 15 (App Router) + React 19
- **Server State**: TanStack Query (`@tanstack/react-query`) with bounded 15s polling on Overview, request cancellation via `AbortSignal`, and explicit retry handling
- **Visualizations**:
  - **Apache ECharts** (`echarts`, SVG renderer with `ResizeObserver`) for request activity, span status distribution, and service latency comparison
  - **React Flow** (`@xyflow/react`) for interactive service dependency topology
- **Icons**: `lucide-react`

## 3. Application Sections

| Route | Section | Data Source |
| :--- | :--- | :--- |
| `/` | Overview | `/api/v1/telemetry/overview`, `/traces`, `/metrics` |
| `/services` | Services | `/api/v1/telemetry/services` |
| `/traces` | Trace Explorer & Waterfall | `/api/v1/telemetry/traces`, `/traces/{trace_id}` |
| `/service-map` | Service Map | `/api/v1/telemetry/service-map` |
| `/deployments` | Deployments | `/api/v1/deployments` |
| `/incidents` | Incidents | `/api/v1/incidents` |
| `/settings` | Settings & Connectivity | `/health`, `/ready`, `/api/v1`, `/api/v1/projects` |

## 4. API Client & Error Handling

- Centralized client in [client.ts](../../apps/web/src/lib/api/client.ts) using `NEXT_PUBLIC_API_BASE_URL` (default `http://127.0.0.1:8000`).
- FastAPI error envelopes are parsed into `NexusApiError` and surfaced through [state-panel.tsx](../../apps/web/src/components/ui/state-panel.tsx) (`loading`, `empty`, `error`, `unavailable` states).
- No telemetry statistics, service edges, or incidents are fabricated when backend storage is unavailable or empty.

