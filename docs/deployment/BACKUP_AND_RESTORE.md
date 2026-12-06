# NEXUS — Backup & Restore Procedures

## 1. Backup Scope & Retention Policy
| Store | Contents | Retention Target | Backup Method |
|---|---|---|---|
| PostgreSQL (`nexus`) | Users, refresh tokens, projects, deployments, alert rules, incidents, SLOs, `sli_hourly_buckets` | 30 daily + 12 monthly (recommended) | `pg_dump` custom/plain SQL |
| ClickHouse (`nexus_telemetry`) | Raw `otel_traces` (72h TTL) | 72h rolling (optional snapshot) | `clickhouse-client` Native/JSONEachRow export |

*Targets*: Proposed **RPO = 1 hour** (hourly `pg_dump` + hourly `sli_hourly_buckets` rollup) and **RTO = 15 minutes** (targets; actual isolated test restore times are recorded in the Stage 7.6 verification report).

## 2. Verified PostgreSQL Backup & Isolated Restore
```bash
# Backup (non-blocking snapshot)
docker exec nexus-postgres pg_dump -U nexus -d nexus --no-owner --no-acl > nexus_pg_backup.sql

# Verify backup integrity & restore into an ISOLATED database (never overwrite live DB directly without validation)
docker exec nexus-postgres psql -U nexus -d postgres -c "CREATE DATABASE nexus_restore_test;"
Get-Content nexus_pg_backup.sql | docker exec -i nexus-postgres psql -U nexus -d nexus_restore_test

# Validate schema & migration head
docker exec nexus-postgres psql -U nexus -d nexus_restore_test -c "SELECT version_num FROM alembic_version;"
docker exec nexus-postgres psql -U nexus -d nexus_restore_test -c "SELECT count(*) FROM users;"
```

## 3. Verified ClickHouse Export & Isolated Restore
```bash
# Export recent spans
docker exec nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "SELECT * FROM otel_traces FORMAT JSONEachRow" > otel_traces_backup.jsonl

# Restore into isolated table for validation
docker exec nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "CREATE TABLE otel_traces_restore_test AS otel_traces"
Get-Content otel_traces_backup.jsonl | docker exec -i nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "INSERT INTO otel_traces_restore_test FORMAT JSONEachRow"
docker exec nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "SELECT count() FROM otel_traces_restore_test"
```

## 4. Scheduling Guidance (Recommended)
Run automated `pg_dump` via cron/systemd timer every hour (`0 * * * *`), compress with `gzip`, verify non-zero file size and `pg_restore`/`psql` dry-run weekly, and ship encrypted backups to off-host object storage.
