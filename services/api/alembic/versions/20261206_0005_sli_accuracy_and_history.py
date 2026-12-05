"""Add min_samples to alert_rules/slo_definitions and create sli_hourly_buckets table.

Revision ID: 20261206_0005
Revises: 20261205_0004
Create Date: 2026-12-06
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261206_0005"
down_revision: Union[str, Sequence[str], None] = "20261205_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add minimum sample threshold columns and durable hourly SLI rollup table."""
    with op.batch_alter_table("alert_rules") as batch_op:
        batch_op.add_column(sa.Column("min_samples", sa.Integer(), nullable=True))

    with op.batch_alter_table("slo_definitions") as batch_op:
        batch_op.add_column(sa.Column("min_samples", sa.Integer(), nullable=True))

    op.create_table(
        "sli_hourly_buckets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("service_name", sa.String(length=120), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_requests", sa.Integer(), nullable=False),
        sa.Column("error_requests", sa.Integer(), nullable=False),
        sa.Column("latency_sum_ms", sa.Float(), nullable=False),
        sa.Column("latency_count", sa.Integer(), nullable=False),
        sa.Column("latency_histogram", sa.JSON(), nullable=False),
        sa.Column("aggregated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sli_hourly_buckets")),
        sa.UniqueConstraint(
            "service_name",
            "bucket_start",
            name="uq_sli_hourly_bucket_service_start",
        ),
    )
    op.create_index(
        op.f("ix_sli_hourly_buckets_service_name"),
        "sli_hourly_buckets",
        ["service_name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_sli_hourly_buckets_bucket_start"),
        "sli_hourly_buckets",
        ["bucket_start"],
        unique=False,
    )


def downgrade() -> None:
    """Drop sli_hourly_buckets table and min_samples columns."""
    op.drop_index(op.f("ix_sli_hourly_buckets_bucket_start"), table_name="sli_hourly_buckets")
    op.drop_index(op.f("ix_sli_hourly_buckets_service_name"), table_name="sli_hourly_buckets")
    op.drop_table("sli_hourly_buckets")

    with op.batch_alter_table("slo_definitions") as batch_op:
        batch_op.drop_column("min_samples")

    with op.batch_alter_table("alert_rules") as batch_op:
        batch_op.drop_column("min_samples")

