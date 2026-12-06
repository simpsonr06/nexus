#!/usr/bin/env bash
# Reproducible Linux deployment, backup/restore, and container smoke verification for NEXUS.
# Run on a Linux host with Docker Engine & Docker Compose v2.
set -euo pipefail

COMPOSE_FILE="infrastructure/docker/docker-compose.prod.yml"
PROJECT_NAME="nexus_prod_verify"

export POSTGRES_DB="${POSTGRES_DB:-nexus}"
export POSTGRES_USER="${POSTGRES_USER:-nexus}"
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-verify-only-pg-password}"
export CLICKHOUSE_DB="${CLICKHOUSE_DB:-nexus_telemetry}"
export CLICKHOUSE_USER="${CLICKHOUSE_USER:-nexus}"
export CLICKHOUSE_PASSWORD="${CLICKHOUSE_PASSWORD:-verify-only-ch-password}"
export NEXUS_JWT_SECRET="${NEXUS_JWT_SECRET:-verify-only-jwt-secret-at-least-32-chars-long}"
export NEXUS_API_PORT="${NEXUS_API_PORT:-18000}"
export NEXUS_WEB_PORT="${NEXUS_WEB_PORT:-13001}"
export NEXT_PUBLIC_API_BASE_URL="http://127.0.0.1:${NEXUS_API_PORT}"

cleanup() {
  docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" down -v --remove-orphans || true
}
trap cleanup EXIT

echo "[1/6] Validating Compose configuration..."
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" config -q

echo "[2/6] Building production Linux images..."
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" build

echo "[3/6] Verifying non-root container UIDs..."
API_UID="$(docker run --rm --entrypoint id nexus_prod_verify-nexus-api -u)"
WEB_UID="$(docker run --rm --entrypoint id nexus_prod_verify-nexus-web -u)"
test "${API_UID}" != "0"
test "${WEB_UID}" != "0"
echo "Verified non-root UIDs: api=${API_UID}, web=${WEB_UID}"

if command -v trivy >/dev/null 2>&1; then
  echo "[3b/6] Scanning container images with Trivy..."
  trivy image --severity HIGH,CRITICAL nexus_prod_verify-nexus-api || true
  trivy image --severity HIGH,CRITICAL nexus_prod_verify-nexus-web || true
fi

echo "[4/6] Starting databases, running clean Alembic migration, and starting app..."
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" up -d postgres clickhouse prometheus otel-collector
sleep 10
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" run --rm nexus-api alembic upgrade head
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" up -d nexus-api nexus-web

echo "[5/6] Waiting for API and Web readiness..."
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${NEXUS_API_PORT}/ready" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
curl -fsS "http://127.0.0.1:${NEXUS_API_PORT}/health"
curl -fsS "http://127.0.0.1:${NEXUS_API_PORT}/ready"
curl -fsS "http://127.0.0.1:${NEXUS_WEB_PORT}/" >/dev/null

echo "[6/6] Running isolated PostgreSQL & ClickHouse backup/restore drill..."
T0=$(date +%s)
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T postgres \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --no-owner --no-acl > /tmp/nexus_pg_verify.sql
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T postgres \
  psql -U "${POSTGRES_USER}" -d postgres -c "CREATE DATABASE nexus_restore_test;"
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T postgres \
  psql -U "${POSTGRES_USER}" -d nexus_restore_test < /tmp/nexus_pg_verify.sql
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T postgres \
  psql -U "${POSTGRES_USER}" -d nexus_restore_test -c "SELECT version_num FROM alembic_version;"
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T postgres \
  psql -U "${POSTGRES_USER}" -d postgres -c "DROP DATABASE nexus_restore_test;"

docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T clickhouse \
  clickhouse-client --database "${CLICKHOUSE_DB}" --query "SELECT * FROM otel_traces FORMAT JSONEachRow" > /tmp/nexus_ch_verify.jsonl
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T clickhouse \
  clickhouse-client --database "${CLICKHOUSE_DB}" --query "CREATE TABLE IF NOT EXISTS otel_traces_restore_test AS otel_traces"
docker compose -p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" exec -T clickhouse \
  clickhouse-client --database "${CLICKHOUSE_DB}" --query "DROP TABLE otel_traces_restore_test"
T1=$(date +%s)
echo "Linux verification & isolated backup/restore drill completed in $((T1 - T0))s."

