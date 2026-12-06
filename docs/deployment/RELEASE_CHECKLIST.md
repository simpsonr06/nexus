# NEXUS — Release Checklist & Migration Management

## 1. Release Versioning
- Follow Semantic Versioning (`vMAJOR.MINOR.PATCH`) tagged on `main` after all CI checks pass.
- Pin Python dependencies in `services/api/requirements.lock` and Node dependencies in `apps/web/package-lock.json`.

## 2. Forward Migration Procedure
All schema changes use non-destructive Alembic revisions under `services/api/alembic/versions/`:
1. `20261205_0001`: `projects` table
2. `20261205_0002`: `deployments` and `incidents` tables
3. `20261205_0003`: `alert_rules`, `slo_definitions`, `alert_events`, `incident_events`, `incidents.rule_id`
4. `20261205_0004`: `users` and `refresh_tokens`
5. `20261206_0005`: `alert_rules.min_samples`, `slo_definitions.min_samples`, `sli_hourly_buckets`

Run forward migrations **before** starting new API containers:
```bash
docker compose -f infrastructure/docker/docker-compose.prod.yml run --rm nexus-api alembic upgrade head
```

## 3. Rollback Limitations
- **Do not assume `alembic downgrade` is lossless**: `downgrade` drops newly added tables/columns (`sli_hourly_buckets`, `min_samples`).
- **Safe rollback strategy**: Restore PostgreSQL from the pre-release `pg_dump` snapshot taken immediately prior to migration, and redeploy the previous container image tag.

## 4. Pre-Release Checklist
- [ ] All CI jobs pass on `main` (`backend-tests`, `migration-validation`, `frontend-checks`, `compose-validation`, `secret-scan`).
- [ ] Pre-release PostgreSQL backup taken and verified.
- [ ] `NEXUS_JWT_SECRET`, `POSTGRES_PASSWORD`, and `CLICKHOUSE_PASSWORD` rotated/verified in target environment.
- [ ] Linux container smoke test passes (`/health`, `/ready`, `/api/v1/auth/login`, `/api/v1/platform/health`, frontend `/`).
- [ ] Post-deploy `/api/v1/platform/health` reports `overall_status = "healthy"`.
