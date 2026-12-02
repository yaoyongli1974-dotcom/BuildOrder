"""v1.5.6 AI billing, budgets and reconciliation runs

Revision ID: a1b2c3d4e5f9
Revises: a1b2c3d4e5f8
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f9"
down_revision: Union[str, None] = "a1b2c3d4e5f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), "postgresql")


def _columns():
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "ai_price_versions",
        *_columns(),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("version", sa.String(60), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("input_price_micros_per_1k", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("output_price_micros_per_1k", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("effective_at", sa.DateTime(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.UniqueConstraint("provider", "model", "version",
                            name="uq_ai_price_provider_model_version"),
    )
    op.create_index("ix_ai_price_lookup", "ai_price_versions",
                    ["provider", "model", "effective_at"])
    op.create_index("ix_ai_price_versions_created_at", "ai_price_versions", ["created_at"])

    op.create_table(
        "ai_calls",
        *_columns(),
        sa.Column("request_id", sa.String(120), nullable=False),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("organization_id", sa.String(36),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("project_id", sa.String(36), nullable=True),
        sa.Column("document_id", sa.String(36), nullable=True),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("model", sa.String(120), nullable=False, server_default=""),
        sa.Column("provider_request_id", sa.String(120), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("error_type", sa.String(60), nullable=False, server_default=""),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_usage", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("billable_input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("billable_output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("price_version_id", sa.String(36),
                  sa.ForeignKey("ai_price_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("price_snapshot", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("estimated_cost_micros", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("actual_cost_micros", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("billed_cost_micros", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("billing_status", sa.String(20), nullable=False, server_default="reserved"),
        sa.Column("result_summary", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
    )
    op.create_index("uq_ai_call_request", "ai_calls", ["request_id"], unique=True)
    op.create_index("ix_ai_call_user_time", "ai_calls", ["user_id", "created_at"])
    op.create_index("ix_ai_call_org_time", "ai_calls", ["organization_id", "created_at"])
    op.create_index("ix_ai_call_provider_time", "ai_calls", ["provider", "created_at"])
    op.create_index("ix_ai_call_status", "ai_calls", ["status"])
    op.create_index("ix_ai_call_billing", "ai_calls", ["billing_status"])
    op.create_index("ix_ai_calls_created_at", "ai_calls", ["created_at"])

    op.create_table(
        "ai_budgets",
        *_columns(),
        sa.Column("scope_type", sa.String(20), nullable=False),
        sa.Column("scope_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("period", sa.String(20), nullable=False, server_default="daily"),
        sa.Column("period_start", sa.String(10), nullable=False),
        sa.Column("limit_micros", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("used_micros", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("reserved_micros", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.UniqueConstraint("scope_type", "scope_id", "period", "period_start",
                            name="uq_ai_budget_scope_period"),
    )
    op.create_index("ix_ai_budget_scope", "ai_budgets",
                    ["scope_type", "scope_id", "period"])
    op.create_index("ix_ai_budgets_created_at", "ai_budgets", ["created_at"])

    op.create_table(
        "reconciliation_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_no", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("trigger", sa.String(40), nullable=False, server_default="manual"),
        sa.Column("auto_fix", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cursor", sa.String(120), nullable=False, server_default=""),
        sa.Column("checked_counts", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("finding_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fixed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("manual_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )
    op.create_index("uq_reconciliation_run_no", "reconciliation_runs", ["run_no"], unique=True)
    op.create_index("ix_reconciliation_status", "reconciliation_runs",
                    ["status", "started_at"])

    op.create_table(
        "reconciliation_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36),
                  sa.ForeignKey("reconciliation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("finding_type", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="warning"),
        sa.Column("entity_type", sa.String(40), nullable=False, server_default=""),
        sa.Column("entity_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("evidence", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("action", sa.String(200), nullable=False, server_default=""),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_reconciliation_finding_run", "reconciliation_findings",
                    ["run_id", "status"])
    op.create_index("ix_reconciliation_finding_entity", "reconciliation_findings",
                    ["entity_type", "entity_id"])

    with op.batch_alter_table("ai_suggestions") as batch:
        batch.add_column(sa.Column("ai_call_id", sa.String(36), nullable=True))
        batch.create_foreign_key("fk_ai_suggestion_call", "ai_calls",
                                 ["ai_call_id"], ["id"], ondelete="SET NULL")
        batch.create_index("ix_ai_suggestions_ai_call_id", ["ai_call_id"])

    with op.batch_alter_table("commerce_ledger") as batch:
        batch.add_column(sa.Column("idempotency_key", sa.String(120), nullable=True))
        batch.create_index("uq_ledger_idempotency", ["idempotency_key"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("commerce_ledger") as batch:
        batch.drop_index("uq_ledger_idempotency")
        batch.drop_column("idempotency_key")
    with op.batch_alter_table("ai_suggestions") as batch:
        batch.drop_index("ix_ai_suggestions_ai_call_id")
        batch.drop_constraint("fk_ai_suggestion_call", type_="foreignkey")
        batch.drop_column("ai_call_id")
    op.drop_index("ix_ai_budgets_created_at", table_name="ai_budgets")
    op.drop_index("ix_ai_calls_created_at", table_name="ai_calls")
    op.drop_index("ix_ai_price_versions_created_at", table_name="ai_price_versions")
    op.drop_table("reconciliation_findings")
    op.drop_table("reconciliation_runs")
    op.drop_table("ai_budgets")
    op.drop_table("ai_calls")
    op.drop_table("ai_price_versions")
