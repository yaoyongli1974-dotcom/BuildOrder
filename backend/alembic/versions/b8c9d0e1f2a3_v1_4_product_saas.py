"""v1.4 product: plans, catalogs, quality checks, batch jobs, onboarding, AI suggestions

Revision ID: b8c9d0e1f2a3
Revises: f7a8b9c0d1e2
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), "postgresql")


def upgrade() -> None:
    # ---------- 模板中心元数据 ----------
    with op.batch_alter_table("templates") as batch:
        batch.add_column(sa.Column("tags", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("stages", sa.String(200), nullable=False, server_default=""))
        batch.add_column(sa.Column("document_category", sa.String(100), nullable=False, server_default=""))
        batch.add_column(sa.Column("usage_notes", sa.Text(), nullable=False, server_default=""))

    with op.batch_alter_table("export_jobs") as batch:
        batch.add_column(sa.Column("batch_id", sa.String(36), nullable=True))
        batch.create_index("ix_export_jobs_batch_id", ["batch_id"])

    # ---------- 套餐与订阅 ----------
    op.create_table(
        "plans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("price_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("billing_period", sa.String(20), nullable=False, server_default="month"),
        sa.Column("trial_days", sa.Integer(), nullable=False, server_default="14"),
        sa.Column("features", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_plans_code", "plans", ["code"], unique=True)
    op.create_index("ix_plans_is_active", "plans", ["is_active"])

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("plan_code", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="trialing"),
        sa.Column("trial_ends_at", sa.DateTime(), nullable=True),
        sa.Column("period_start", sa.DateTime(), nullable=True),
        sa.Column("period_end", sa.DateTime(), nullable=True),
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("organization_id", name="uq_subscription_organization"),
        sa.UniqueConstraint("user_id", name="uq_subscription_user"),
    )
    op.create_index("ix_subscriptions_organization_id", "subscriptions", ["organization_id"])
    op.create_index("ix_subscriptions_user_id", "subscriptions", ["user_id"])
    op.create_index("ix_subscription_status", "subscriptions", ["status"])

    op.create_table(
        "subscription_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("subscription_id", sa.String(36), sa.ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=False, server_default=""),
        sa.Column("to_status", sa.String(20), nullable=False, server_default=""),
        sa.Column("plan_code", sa.String(40), nullable=False, server_default=""),
        sa.Column("actor_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_subscription_events_subscription_id", "subscription_events", ["subscription_id"])
    op.create_index("ix_subscription_event_sub", "subscription_events", ["subscription_id", "created_at"])

    # ---------- 资料目录模板 ----------
    op.create_table(
        "catalog_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("engineering_type", sa.String(100), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("items", _json(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", "version", name="uq_catalog_code_version"),
    )
    op.create_index("ix_catalog_templates_code", "catalog_templates", ["code"])
    op.create_index("ix_catalog_templates_engineering_type", "catalog_templates", ["engineering_type"])
    op.create_index("ix_catalog_templates_status", "catalog_templates", ["status"])
    op.create_index("ix_catalog_code_status", "catalog_templates", ["code", "status"])

    op.create_table(
        "project_catalogs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("catalog_id", sa.String(36), nullable=False),
        sa.Column("catalog_code", sa.String(100), nullable=False, server_default=""),
        sa.Column("catalog_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("snapshot", _json(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("applied_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("project_id", name="uq_project_catalog"),
    )
    op.create_index("ix_project_catalogs_project_id", "project_catalogs", ["project_id"])

    # ---------- 质量检查 ----------
    op.create_table(
        "quality_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("scope", sa.String(20), nullable=False, server_default="document"),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("rule_version", sa.String(20), nullable=False, server_default="1.4.0"),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("warning_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("info_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_quality_runs_project_id", "quality_runs", ["project_id"])
    op.create_index("ix_quality_runs_document_id", "quality_runs", ["document_id"])
    op.create_index("ix_quality_run_project_created", "quality_runs", ["project_id", "created_at"])

    op.create_table(
        "quality_issues",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("quality_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("document_id", sa.String(36), nullable=True),
        sa.Column("document_title", sa.String(255), nullable=False, server_default=""),
        sa.Column("severity", sa.String(20), nullable=False, server_default="error"),
        sa.Column("rule_code", sa.String(80), nullable=False, server_default=""),
        sa.Column("rule_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("field", sa.String(150), nullable=False, server_default=""),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("suggestion", sa.Text(), nullable=False, server_default=""),
        sa.Column("rule_version", sa.String(20), nullable=False, server_default="1.4.0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("resolved_by", sa.String(36), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_quality_issues_run_id", "quality_issues", ["run_id"])
    op.create_index("ix_quality_issues_project_id", "quality_issues", ["project_id"])
    op.create_index("ix_quality_issues_document_id", "quality_issues", ["document_id"])
    op.create_index("ix_quality_issues_severity", "quality_issues", ["severity"])
    op.create_index("ix_quality_issues_status", "quality_issues", ["status"])
    op.create_index("ix_quality_issue_project_status", "quality_issues", ["project_id", "status"])
    op.create_index("ix_quality_issue_document", "quality_issues", ["document_id"])

    # ---------- 批量生成 ----------
    op.create_table(
        "generation_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("template_version_id", sa.String(36), nullable=False),
        sa.Column("category_id", sa.String(36), nullable=True),
        sa.Column("structure_node_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("idempotency_key", sa.String(120), nullable=True, unique=True),
        sa.Column("options", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("total_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(), nullable=True),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="1800"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_generation_jobs_project_id", "generation_jobs", ["project_id"])
    op.create_index("ix_generation_jobs_status", "generation_jobs", ["status"])
    op.create_index("ix_generation_job_project_status", "generation_jobs", ["project_id", "status"])
    op.create_index("ix_generation_job_status_heartbeat", "generation_jobs", ["status", "heartbeat_at"])

    op.create_table(
        "generation_job_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("generation_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(36), nullable=True),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("error_code", sa.String(80), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_generation_job_items_job_id", "generation_job_items", ["job_id"])
    op.create_index("ix_generation_job_items_document_id", "generation_job_items", ["document_id"])
    op.create_index("ix_generation_job_items_status", "generation_job_items", ["status"])
    op.create_index("ix_generation_item_job_status", "generation_job_items", ["job_id", "status"])

    # ---------- 批量导出 ----------
    op.create_table(
        "export_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("export_format", sa.String(20), nullable=False, server_default="pdf"),
        sa.Column("scope", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("total_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_path", sa.String(500), nullable=False, server_default=""),
        sa.Column("file_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("file_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("manifest", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_export_batches_project_id", "export_batches", ["project_id"])
    op.create_index("ix_export_batches_status", "export_batches", ["status"])
    op.create_index("ix_export_batch_project_created", "export_batches", ["project_id", "created_at"])

    # ---------- 引导 ----------
    op.create_table(
        "onboarding_states",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organization_id", sa.String(36), nullable=True),
        sa.Column("steps", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("current_step", sa.String(40), nullable=False, server_default="create_project"),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_onboarding_user"),
    )
    op.create_index("ix_onboarding_states_user_id", "onboarding_states", ["user_id"])

    # ---------- AI 建议 ----------
    op.create_table(
        "ai_suggestions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field", sa.String(150), nullable=False, server_default=""),
        sa.Column("suggestion", sa.Text(), nullable=False, server_default=""),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(40), nullable=False, server_default="heuristic"),
        sa.Column("provider", sa.String(40), nullable=False, server_default="local-rules"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("requested_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("decided_by", sa.String(36), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("applied_version", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_ai_suggestions_project_id", "ai_suggestions", ["project_id"])
    op.create_index("ix_ai_suggestions_document_id", "ai_suggestions", ["document_id"])
    op.create_index("ix_ai_suggestions_status", "ai_suggestions", ["status"])
    op.create_index("ix_ai_suggestion_document", "ai_suggestions", ["document_id", "status"])

    # 与模型 TimestampMixin(index=True) 及各表 index=True 列保持一致
    for table in ("plans", "subscriptions", "catalog_templates", "project_catalogs",
                  "quality_runs", "quality_issues", "generation_jobs", "generation_job_items",
                  "export_batches", "onboarding_states", "ai_suggestions"):
        op.create_index(f"ix_{table}_created_at", table, ["created_at"])
    op.create_index("ix_subscriptions_plan_code", "subscriptions", ["plan_code"])
    op.create_index("ix_subscriptions_status", "subscriptions", ["status"])


def downgrade() -> None:
    op.drop_table("ai_suggestions")
    op.drop_table("onboarding_states")
    op.drop_table("export_batches")
    op.drop_table("generation_job_items")
    op.drop_table("generation_jobs")
    op.drop_table("quality_issues")
    op.drop_table("quality_runs")
    op.drop_table("project_catalogs")
    op.drop_table("catalog_templates")
    op.drop_table("subscription_events")
    op.drop_table("subscriptions")
    op.drop_table("plans")
    with op.batch_alter_table("export_jobs") as batch:
        batch.drop_index("ix_export_jobs_batch_id")
        batch.drop_column("batch_id")
    with op.batch_alter_table("templates") as batch:
        batch.drop_column("usage_notes")
        batch.drop_column("document_category")
        batch.drop_column("stages")
        batch.drop_column("tags")
