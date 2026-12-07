"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for the NEXUS API service."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    nexus_env: str = Field(default="development", alias="NEXUS_ENV")
    nexus_log_level: str = Field(default="INFO", alias="NEXUS_LOG_LEVEL")
    nexus_api_host: str = Field(default="127.0.0.1", alias="NEXUS_API_HOST")
    nexus_api_port: int = Field(default=8000, alias="NEXUS_API_PORT")
    nexus_api_title: str = Field(default="NEXUS API", alias="NEXUS_API_TITLE")
    nexus_api_version: str = Field(default="0.1.0", alias="NEXUS_API_VERSION")

    # Explicit database URL (takes precedence if provided, e.g. in tests or containers)
    database_url: str | None = Field(default=None, alias="DATABASE_URL")

    # PostgreSQL connection components (no hardcoded passwords)
    postgres_host: str | None = Field(default=None, alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    postgres_db: str | None = Field(default=None, alias="POSTGRES_DB")
    postgres_user: str | None = Field(default=None, alias="POSTGRES_USER")
    postgres_password: str | None = Field(default=None, alias="POSTGRES_PASSWORD")

    database_echo: bool = Field(default=False, alias="DATABASE_ECHO")

    # ClickHouse telemetry analytics configuration
    clickhouse_host: str | None = Field(default=None, alias="CLICKHOUSE_HOST")
    clickhouse_port: int = Field(default=8123, alias="CLICKHOUSE_PORT")
    clickhouse_db: str = Field(default="nexus_telemetry", alias="CLICKHOUSE_DB")
    clickhouse_user: str | None = Field(default=None, alias="CLICKHOUSE_USER")
    clickhouse_password: str | None = Field(default=None, alias="CLICKHOUSE_PASSWORD")

    # Prometheus metrics configuration
    prometheus_url: str | None = Field(default=None, alias="PROMETHEUS_URL")

    # CORS origins for frontend
    cors_origins_raw: str = Field(
        default="http://localhost:3001,http://127.0.0.1:3001",
        alias="CORS_ORIGINS",
    )

    # Background alert evaluation (disabled automatically in test env)
    alert_evaluation_enabled: bool = Field(default=True, alias="ALERT_EVALUATION_ENABLED")
    alert_evaluation_interval_sec: int = Field(
        default=30, ge=10, le=3600, alias="ALERT_EVALUATION_INTERVAL_SEC"
    )

    # Minimum sample thresholds and historical SLI rollup configuration
    sli_min_samples_alert: int = Field(default=10, ge=1, le=10000, alias="SLI_MIN_SAMPLES_ALERT")
    sli_min_samples_slo: int = Field(default=20, ge=1, le=100000, alias="SLI_MIN_SAMPLES_SLO")
    sli_rollup_enabled: bool = Field(default=True, alias="SLI_ROLLUP_ENABLED")

    # Platform self-observability (OpenTelemetry & Collector health)
    otel_enabled: bool = Field(default=False, alias="OTEL_ENABLED")
    otel_service_name: str = Field(default="nexus-api", alias="OTEL_SERVICE_NAME")
    otel_exporter_otlp_endpoint: str | None = Field(
        default=None, alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    otel_collector_health_url: str | None = Field(
        default="http://127.0.0.1:13133", alias="OTEL_COLLECTOR_HEALTH_URL"
    )

    # Authentication & API protection (no hardcoded production secret)
    nexus_jwt_secret: str | None = Field(default=None, alias="NEXUS_JWT_SECRET")
    jwt_access_ttl_minutes: int = Field(default=15, ge=1, le=120, alias="JWT_ACCESS_TTL_MINUTES")
    jwt_refresh_ttl_days: int = Field(default=7, ge=1, le=30, alias="JWT_REFRESH_TTL_DAYS")
    max_request_bytes: int = Field(default=1_048_576, ge=1024, alias="MAX_REQUEST_BYTES")
    rate_limit_enabled: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    nexus_metrics_dir: str | None = Field(default=None, alias="NEXUS_METRICS_DIR")

    def require_jwt_secret(self) -> str:
        """Return validated JWT signing secret or fail closed."""
        secret = self.nexus_jwt_secret
        if not secret or len(secret) < 32 or secret.startswith("replace-with-"):
            raise RuntimeError(
                "NEXUS_JWT_SECRET must be configured with at least 32 random characters."
            )
        return secret

    def validate_security_config(self) -> None:
        """Enforce strict secret configuration in production environments."""
        if self.nexus_env.lower() == "production":
            self.require_jwt_secret()

    @property
    def cors_origins(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]

    def resolve_database_url(self) -> str | None:
        """Return configured DATABASE_URL or assemble a psycopg PostgreSQL URL."""
        if self.database_url:
            return self.database_url

        if (
            self.postgres_host
            and self.postgres_db
            and self.postgres_user
            and self.postgres_password is not None
        ):
            user = quote_plus(self.postgres_user)
            password = quote_plus(self.postgres_password)
            return (
                f"postgresql+psycopg://{user}:{password}"
                f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
            )

        return None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()

