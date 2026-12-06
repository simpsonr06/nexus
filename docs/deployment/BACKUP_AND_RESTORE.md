# NEXUS — Backup & Restore Procedures

## 1. Backup Scope & Retention Policy
| Store | Contents | Retention Target | Backup Method |
|---|---|---|---|
| PostgreSQL (`nexus`) | Users, refresh tokens, projects, deployments, alert rules, incidents, SLOs, `sli_hourly_buckets` | 30 daily + 12 monthly (recommended) | `pg_dump` custom/plain SQL |
| ClickHouse (`nexus_telemetry`) | Raw `otel_traces` (72h TTL) | 72h rolling (optional snapshot) | `clickhouse-client` Native/JSONEachRow export |

*Targets vs. Measurements*: Proposed **RPO = 1 hour** and **RTO = 15 minutes** remain **design targets** for large-scale production volumes. Isolated CI container drills on `ubuntu-latest` (Run `47696424737`) measured full-schema PostgreSQL `pg_dump` (`122 ms`, `14,629 bytes`) + `psql` restore (`115 ms`, `alembic_version=20261206_0005`) and ClickHouse `SHOW CREATE TABLE` + `Native` export (`152 ms`, `371 bytes`) + restore (`155 ms`, `2/2` rows, `TTL` preserved) with `sha256sum` verification.

## 2. Isolated PostgreSQL Backup & Restore Procedure
```bash
# 1. Create non-blocking snapshot
docker exec nexus-postgres pg_dump -U nexus -d nexus --no-owner --no-acl > nexus_pg_backup.sql

# 2. Verify non-empty backup & restore into an ISOLATED database
test -s nexus_pg_backup.sql
docker exec nexus-postgres psql -U nexus -d postgres -c "CREATE DATABASE nexus_restore_test;"
docker exec -i nexus-postgres psql -U nexus -d nexus_restore_test < nexus_pg_backup.sql

# 3. Validate schema, migration head, and representative records
docker exec nexus-postgres psql -U nexus -d nexus_restore_test -c "SELECT version_num FROM alembic_version;"
docker exec nexus-postgres psql -U nexus -d nexus_restore_test -c "SELECT count(*) FROM users;"
docker exec nexus-postgres psql -U nexus -d postgres -c "DROP DATABASE nexus_restore_test;"
```

## 3. Isolated ClickHouse Export & Restore Procedure
```bash
# 1. Export raw spans (ClickHouse 24.8-alpine)
docker exec nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "SELECT * FROM otel_traces FORMAT JSONEachRow" > otel_traces_backup.jsonl

# 2. Restore into isolated table for validation
docker exec nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "CREATE TABLE IF NOT EXISTS otel_traces_restore_test AS otel_traces"
docker exec -i nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "INSERT INTO otel_traces_restore_test FORMAT JSONEachRow" < otel_traces_backup.jsonl
docker exec nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "SELECT count() FROM otel_traces_restore_test"
docker exec nexus-clickhouse clickhouse-client --database nexus_telemetry \
  --query "DROP TABLE otel_traces_restore_test"
```

## 4. Scheduling Guidance (Recommended)
Run automated `pg_dump` via cron/systemd timer every hour (`0 * * * *`), compress with `gzip`, verify non-zero file size and isolated `psql` restore weekly, and ship encrypted backups to off-host object storage.
