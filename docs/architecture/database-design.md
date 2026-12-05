# NEXUS Database Design

## 1. Transactional Database (PostgreSQL)

NEXUS uses **PostgreSQL 16** (via SQLAlchemy 2.x + `psycopg` 3 + Alembic) for transactional application metadata. High-volume telemetry (traces, spans, logs) is intentionally excluded from PostgreSQL and routed to ClickHouse/Prometheus per [ADR-002](../decisions/ADR-002-telemetry-architecture.md).

SQLite is supported **only** for isolated local unit/API tests (`tests/`).

## 2. Constraint Naming Conventions

All SQLAlchemy models share a `MetaData` naming convention in `services/api/app/database/base.py` (`ix_`, `uq_`, `ck_`, `fk_`, `pk_`) so Alembic generates deterministic, reversible migrations across PostgreSQL and SQLite.

## 3. Schema: `projects` (Stage 2)

| Column | Type | Nullable | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | No | Primary key (`uuid.uuid4`) |
| `organisation_id` | `UUID` | Yes | Indexed placeholder for future multi-tenancy |
| `name` | `VARCHAR(120)` | No | Indexed project/service name |
| `description` | `TEXT` | Yes | Optional human-readable description |
| `environment` | `VARCHAR(32)` | No | `production`, `staging`, `development`, `test` |
| `created_at` | `TIMESTAMPTZ` | No | UTC creation timestamp |
| `updated_at` | `TIMESTAMPTZ` | No | UTC last-updated timestamp |

## 4. Remaining Tenant-Isolation Requirements

Having `organisation_id` on `projects` does **not** implement multi-tenant security. Before supporting multiple organisations in production, the following must be implemented:

1. **Identity & Authentication (`modules/identity`)**: Authenticated principal extraction (JWT / API key) binding every request to a verified `organisation_id`.
2. **Authorization (RBAC)**: Role checks verifying the caller belongs to the target `organisation_id` and has permission for the action.
3. **Mandatory Query Scoping**: Repository/service queries must enforce `WHERE organisation_id = :caller_org_id` (or PostgreSQL Row-Level Security policies) on every read and write.
4. **Unique Constraints per Tenant**: Scope project name uniqueness to `(organisation_id, name)` once `organisation_id` becomes non-nullable.
5. **Audit Logging**: Record cross-boundary administrative mutations with actor, organisation, and timestamp.

