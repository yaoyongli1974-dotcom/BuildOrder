"""v1.3 review workflow, migration jobs, organization, storage reliability

Revision ID: c3f4a1b2d6e7
Revises: 8b2b6070485b
Create Date: 2026-12-01 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "c3f4a1b2d6e7"
down_revision: Union[str, None] = "8b2b6070485b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), "postgresql")


def upgrade() -> None:
    # ---------- 组织 / 配额 / 用量 ----------
    with op.batch_alter_table("organizations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))
        batch_op.add_column(sa.Column("plan", sa.String(30), nullable=False, server_default="standard"))
        batch_op.add_column(sa.Column("license_status", sa.String(20), nullable=False, server_default="active"))
        batch_op.add_column(sa.Column("settings", _json(), nullable=False, server_default=sa.text("'{}'")))
        batch_op.add_column(sa.Column("created_by", sa.String(36), nullable=True))
        batch_op.create_index(batch_op.f("ix_organizations_status"), ["status"], unique=False)

    op.create_table(
        "organization_members",
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default="member"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("invited_by", sa.String(36), nullable=True),
        sa.Column("joined_at", sa.DateTime(), nullable=True),
        sa.Column("invitation_token_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("invitation_expires_at", sa.DateTime(), nullable=True),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_organization_user"),
    )
    with op.batch_alter_table("organization_members", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_organization_members_organization_id"), ["organization_id"])
        batch_op.create_index(batch_op.f("ix_organization_members_user_id"), ["user_id"])
        batch_op.create_index(batch_op.f("ix_organization_members_role"), ["role"])
        batch_op.create_index(batch_op.f("ix_organization_members_status"), ["status"])
        batch_op.create_index("ix_org_member_user_status", ["user_id", "status"])
        batch_op.create_index(batch_op.f("ix_organization_members_created_at"), ["created_at"])

    op.create_table(
        "quota_policies",
        sa.Column("organization_id", sa.String(36), nullable=False),
        sa.Column("max_users", sa.Integer(), nullable=True),
        sa.Column("max_projects", sa.Integer(), nullable=True),
        sa.Column("max_documents", sa.Integer(), nullable=True),
        sa.Column("max_storage_bytes", sa.Integer(), nullable=True),
        sa.Column("max_api_calls_per_day", sa.Integer(), nullable=True),
        sa.Column("template_library", sa.String(30), nullable=False, server_default="public"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("metadata_snapshot", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", name="uq_quota_organization"),
    )
    with op.batch_alter_table("quota_policies", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_quota_policies_organization_id"), ["organization_id"])
        batch_op.create_index(batch_op.f("ix_quota_policies_created_at"), ["created_at"])

    op.create_table(
        "usage_metrics",
        sa.Column("organization_id", sa.String(36), nullable=True),
        sa.Column("project_id", sa.String(36), nullable=True),
        sa.Column("metric", sa.String(60), nullable=False),
        sa.Column("value", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("period", sa.String(20), nullable=False, server_default=""),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.String(36), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("usage_metrics", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_usage_metrics_organization_id"), ["organization_id"])
        batch_op.create_index(batch_op.f("ix_usage_metrics_project_id"), ["project_id"])
        batch_op.create_index("ix_usage_org_metric_period", ["organization_id", "metric", "period"])

    # ---------- 项目组织归属 / 细粒度权限 ----------
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("organization_id", sa.String(36), nullable=True))
        batch_op.create_index(batch_op.f("ix_projects_organization_id"), ["organization_id"], unique=False)
        batch_op.create_foreign_key("fk_projects_organization", "organizations", ["organization_id"], ["id"], ondelete="SET NULL")
    with op.batch_alter_table("project_members", schema=None) as batch_op:
        batch_op.add_column(sa.Column("permissions", _json(), nullable=False, server_default=sa.text("'{}'")))

    # ---------- 模板审核 ----------
    with op.batch_alter_table("templates", schema=None) as batch_op:
        batch_op.add_column(sa.Column("review_state", sa.String(20), nullable=False, server_default="none"))
        batch_op.add_column(sa.Column("review_version_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("approved_review_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("approved_content_hash", sa.String(64), nullable=False, server_default=""))
        batch_op.create_index(batch_op.f("ix_templates_review_state"), ["review_state"], unique=False)

    op.create_table(
        "template_reviews",
        sa.Column("template_id", sa.String(36), nullable=False),
        sa.Column("template_version_id", sa.String(36), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("state", sa.String(20), nullable=False, server_default="submitted"),
        sa.Column("mode", sa.String(20), nullable=False, server_default="parallel"),
        sa.Column("required_approvals", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("flow_version", sa.String(30), nullable=False, server_default="1.3"),
        sa.Column("submitted_by", sa.String(36), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.Column("due_at", sa.DateTime(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata_snapshot", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["template_id"], ["templates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["template_version_id"], ["template_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("template_id", "version_no", name="uq_template_review_version_no"),
    )
    with op.batch_alter_table("template_reviews", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_template_reviews_template_id"), ["template_id"])
        batch_op.create_index(batch_op.f("ix_template_reviews_state"), ["state"])
        batch_op.create_index("ix_template_review_template_state", ["template_id", "state"])
        batch_op.create_index("ix_template_review_version", ["template_version_id"])
        batch_op.create_index(batch_op.f("ix_template_reviews_created_at"), ["created_at"])

    op.create_table(
        "review_steps",
        sa.Column("review_id", sa.String(36), nullable=False),
        sa.Column("reviewer_id", sa.String(36), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["review_id"], ["template_reviews.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("review_id", "reviewer_id", name="uq_review_step_reviewer"),
    )
    with op.batch_alter_table("review_steps", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_review_steps_review_id"), ["review_id"])
        batch_op.create_index(batch_op.f("ix_review_steps_status"), ["status"])
        batch_op.create_index("ix_review_step_reviewer_status", ["reviewer_id", "status"])
        batch_op.create_index(batch_op.f("ix_review_steps_created_at"), ["created_at"])

    op.create_table(
        "review_comments",
        sa.Column("review_id", sa.String(36), nullable=False),
        sa.Column("step_id", sa.String(36), nullable=True),
        sa.Column("author_id", sa.String(36), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.String(36), nullable=False),
        sa.ForeignKeyConstraint(["review_id"], ["template_reviews.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["step_id"], ["review_steps.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("review_comments", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_review_comments_review_id"), ["review_id"])
        batch_op.create_index("ix_review_comment_review_created", ["review_id", "created_at"])

    # ---------- 迁移任务 ----------
    op.create_table(
        "migration_jobs",
        sa.Column("project_id", sa.String(36), nullable=False),
        sa.Column("target_template_version_id", sa.String(36), nullable=False),
        sa.Column("mapping", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("total_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("succeeded_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conflict_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cancelled_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="1800"),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("result_summary", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(), nullable=True),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    with op.batch_alter_table("migration_jobs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_migration_jobs_project_id"), ["project_id"])
        batch_op.create_index(batch_op.f("ix_migration_jobs_status"), ["status"])
        batch_op.create_index("ix_migration_job_project_status", ["project_id", "status"])
        batch_op.create_index("ix_migration_job_status_heartbeat", ["status", "heartbeat_at"])
        batch_op.create_index(batch_op.f("ix_migration_jobs_created_at"), ["created_at"])

    op.create_table(
        "migration_job_items",
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("document_id", sa.String(36), nullable=False),
        sa.Column("document_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(80), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("result", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["migration_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", "document_id", name="uq_migration_job_document"),
    )
    with op.batch_alter_table("migration_job_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_migration_job_items_job_id"), ["job_id"])
        batch_op.create_index(batch_op.f("ix_migration_job_items_document_id"), ["document_id"])
        batch_op.create_index(batch_op.f("ix_migration_job_items_status"), ["status"])
        batch_op.create_index("ix_migration_item_job_status", ["job_id", "status"])
        batch_op.create_index(batch_op.f("ix_migration_job_items_created_at"), ["created_at"])

    # ---------- 文件存储 ----------
    with op.batch_alter_table("document_attachments", schema=None) as batch_op:
        batch_op.add_column(sa.Column("storage_backend", sa.String(30), nullable=False, server_default="local"))
        batch_op.add_column(sa.Column("storage_status", sa.String(20), nullable=False, server_default="active"))
        batch_op.add_column(sa.Column("verified_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("verified_size", sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f("ix_document_attachments_storage_status"), ["storage_status"], unique=False)

    op.create_table(
        "storage_integrity_reports",
        sa.Column("project_id", sa.String(36), nullable=True),
        sa.Column("scope", sa.String(30), nullable=False, server_default="project"),
        sa.Column("status", sa.String(20), nullable=False, server_default="completed"),
        sa.Column("checked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("missing_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("orphan_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("size_mismatch_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hash_mismatch_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("details", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("storage_integrity_reports", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_storage_integrity_reports_project_id"), ["project_id"])
        batch_op.create_index(batch_op.f("ix_storage_integrity_reports_status"), ["status"])
        batch_op.create_index(batch_op.f("ix_storage_integrity_reports_created_at"), ["created_at"])

    # ---------- 资料增量计算缓存 ----------
    with op.batch_alter_table("document_data", schema=None) as batch_op:
        batch_op.add_column(sa.Column("formula_cache", _json(), nullable=False, server_default=sa.text("'{}'")))
        batch_op.add_column(sa.Column("formula_context", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("document_data", schema=None) as batch_op:
        batch_op.drop_column("formula_context")
        batch_op.drop_column("formula_cache")

    with op.batch_alter_table("storage_integrity_reports", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_storage_integrity_reports_created_at"))
        batch_op.drop_index(batch_op.f("ix_storage_integrity_reports_status"))
        batch_op.drop_index(batch_op.f("ix_storage_integrity_reports_project_id"))
    op.drop_table("storage_integrity_reports")

    with op.batch_alter_table("document_attachments", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_document_attachments_storage_status"))
        batch_op.drop_column("verified_size")
        batch_op.drop_column("verified_at")
        batch_op.drop_column("storage_status")
        batch_op.drop_column("storage_backend")

    with op.batch_alter_table("migration_job_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_migration_job_items_created_at"))
        batch_op.drop_index("ix_migration_item_job_status")
        batch_op.drop_index(batch_op.f("ix_migration_job_items_status"))
        batch_op.drop_index(batch_op.f("ix_migration_job_items_document_id"))
        batch_op.drop_index(batch_op.f("ix_migration_job_items_job_id"))
    op.drop_table("migration_job_items")

    with op.batch_alter_table("migration_jobs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_migration_jobs_created_at"))
        batch_op.drop_index("ix_migration_job_status_heartbeat")
        batch_op.drop_index("ix_migration_job_project_status")
        batch_op.drop_index(batch_op.f("ix_migration_jobs_status"))
        batch_op.drop_index(batch_op.f("ix_migration_jobs_project_id"))
    op.drop_table("migration_jobs")

    with op.batch_alter_table("review_comments", schema=None) as batch_op:
        batch_op.drop_index("ix_review_comment_review_created")
        batch_op.drop_index(batch_op.f("ix_review_comments_review_id"))
    op.drop_table("review_comments")

    with op.batch_alter_table("review_steps", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_review_steps_created_at"))
        batch_op.drop_index("ix_review_step_reviewer_status")
        batch_op.drop_index(batch_op.f("ix_review_steps_status"))
        batch_op.drop_index(batch_op.f("ix_review_steps_review_id"))
    op.drop_table("review_steps")

    with op.batch_alter_table("template_reviews", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_template_reviews_created_at"))
        batch_op.drop_index("ix_template_review_version")
        batch_op.drop_index("ix_template_review_template_state")
        batch_op.drop_index(batch_op.f("ix_template_reviews_state"))
        batch_op.drop_index(batch_op.f("ix_template_reviews_template_id"))
    op.drop_table("template_reviews")

    with op.batch_alter_table("templates", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_templates_review_state"))
        batch_op.drop_column("approved_content_hash")
        batch_op.drop_column("approved_review_id")
        batch_op.drop_column("review_version_id")
        batch_op.drop_column("review_state")

    with op.batch_alter_table("project_members", schema=None) as batch_op:
        batch_op.drop_column("permissions")

    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_constraint("fk_projects_organization", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_projects_organization_id"))
        batch_op.drop_column("organization_id")

    with op.batch_alter_table("usage_metrics", schema=None) as batch_op:
        batch_op.drop_index("ix_usage_org_metric_period")
        batch_op.drop_index(batch_op.f("ix_usage_metrics_project_id"))
        batch_op.drop_index(batch_op.f("ix_usage_metrics_organization_id"))
    op.drop_table("usage_metrics")

    with op.batch_alter_table("quota_policies", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_quota_policies_created_at"))
        batch_op.drop_index(batch_op.f("ix_quota_policies_organization_id"))
    op.drop_table("quota_policies")

    with op.batch_alter_table("organization_members", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_organization_members_created_at"))
        batch_op.drop_index("ix_org_member_user_status")
        batch_op.drop_index(batch_op.f("ix_organization_members_status"))
        batch_op.drop_index(batch_op.f("ix_organization_members_role"))
        batch_op.drop_index(batch_op.f("ix_organization_members_user_id"))
        batch_op.drop_index(batch_op.f("ix_organization_members_organization_id"))
    op.drop_table("organization_members")

    with op.batch_alter_table("organizations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_organizations_status"))
        batch_op.drop_column("created_by")
        batch_op.drop_column("settings")
        batch_op.drop_column("license_status")
        batch_op.drop_column("plan")
        batch_op.drop_column("status")
