"""v2.0 P2: construction processes, process rules and document plans

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-03

说明：
- 仅新增表（Expand），不修改任何既有列或数据。
- `document_plan_items.location_key` 用空串镜像 structure_node_id，保证唯一约束在
  SQLite 与 PostgreSQL 上语义一致（NULL 在唯一索引中互不相等）。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, None] = "e1f2a3b4c5d6"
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
    # ------------------------------------------------------------ 施工工序
    op.create_table(
        "construction_processes",
        *_columns(),
        sa.Column("project_id", sa.String(36),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(50), nullable=False, server_default=""),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("stage", sa.String(50), nullable=False, server_default=""),
        sa.Column("process_type", sa.String(50), nullable=False, server_default=""),
        sa.Column("structure_node_id", sa.String(36),
                  sa.ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("planned_start_date", sa.Date(), nullable=True),
        sa.Column("planned_end_date", sa.Date(), nullable=True),
        sa.Column("actual_start_date", sa.Date(), nullable=True),
        sa.Column("actual_end_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("responsible_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("attributes", _json(), nullable=False, server_default="{}"),
        sa.Column("created_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("project_id", "code", name="uq_process_project_code"),
    )
    op.create_index("ix_construction_processes_project_id", "construction_processes",
                    ["project_id"])
    op.create_index("ix_construction_processes_status", "construction_processes", ["status"])
    op.create_index("ix_process_project_status", "construction_processes",
                    ["project_id", "status"])
    op.create_index("ix_process_project_node", "construction_processes",
                    ["project_id", "structure_node_id"])
    op.create_index("ix_process_project_stage", "construction_processes",
                    ["project_id", "stage"])
    op.create_index("ix_construction_processes_created_at", "construction_processes",
                    ["created_at"])

    # ------------------------------------------------------------ 工序依赖
    op.create_table(
        "process_dependencies",
        *_columns(),
        sa.Column("process_id", sa.String(36),
                  sa.ForeignKey("construction_processes.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("depends_on_process_id", sa.String(36),
                  sa.ForeignKey("construction_processes.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("dependency_type", sa.String(20), nullable=False,
                  server_default="finish_to_start"),
        sa.Column("lag_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.UniqueConstraint("process_id", "depends_on_process_id",
                            name="uq_process_dependency"),
    )
    op.create_index("ix_process_dependencies_process_id", "process_dependencies",
                    ["process_id"])
    op.create_index("ix_process_dep_process", "process_dependencies", ["process_id"])
    op.create_index("ix_process_dependencies_created_at", "process_dependencies",
                    ["created_at"])

    # -------------------------------------------------------- 工序-资料规则
    op.create_table(
        "process_document_rules",
        *_columns(),
        sa.Column("project_id", sa.String(36),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("process_id", sa.String(36),
                  sa.ForeignKey("construction_processes.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("trigger", sa.String(20), nullable=False, server_default="on_finish"),
        sa.Column("category_code", sa.String(100), nullable=False, server_default=""),
        sa.Column("template_code", sa.String(100), nullable=False, server_default=""),
        sa.Column("required_qty", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("offset_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("condition", _json(), nullable=False, server_default="{}"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("standard_clause_refs", _json(), nullable=False, server_default="[]"),
        sa.Column("created_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_process_document_rules_project_id", "process_document_rules",
                    ["project_id"])
    op.create_index("ix_process_document_rules_category_code", "process_document_rules",
                    ["category_code"])
    op.create_index("ix_process_document_rules_active", "process_document_rules", ["active"])
    op.create_index("ix_process_rule_project_active", "process_document_rules",
                    ["project_id", "active"])
    op.create_index("ix_process_rule_process", "process_document_rules", ["process_id"])
    op.create_index("ix_process_document_rules_created_at", "process_document_rules",
                    ["created_at"])

    # ------------------------------------------------------------ 资料计划
    op.create_table(
        "document_plans",
        *_columns(),
        sa.Column("project_id", sa.String(36),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("standard_set_id", sa.String(36),
                  sa.ForeignKey("standard_sets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("catalog_id", sa.String(36),
                  sa.ForeignKey("catalog_templates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("code", sa.String(50), nullable=False, server_default="PLAN"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("summary", _json(), nullable=False, server_default="{}"),
        sa.Column("generated_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("generated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("project_id", "code", "version", name="uq_document_plan_version"),
    )
    op.create_index("ix_document_plans_project_id", "document_plans", ["project_id"])
    op.create_index("ix_document_plans_status", "document_plans", ["status"])
    op.create_index("ix_document_plan_project_status", "document_plans",
                    ["project_id", "status"])
    op.create_index("ix_document_plans_created_at", "document_plans", ["created_at"])

    op.create_table(
        "document_plan_items",
        *_columns(),
        sa.Column("plan_id", sa.String(36),
                  sa.ForeignKey("document_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(36),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category_id", sa.String(36),
                  sa.ForeignKey("document_categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("category_code", sa.String(100), nullable=False, server_default=""),
        sa.Column("category_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("structure_node_id", sa.String(36),
                  sa.ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("location_key", sa.String(36), nullable=False, server_default=""),
        sa.Column("location_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("process_id", sa.String(36),
                  sa.ForeignKey("construction_processes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rule_id", sa.String(36),
                  sa.ForeignKey("process_document_rules.id", ondelete="SET NULL"), nullable=True),
        sa.Column("template_code", sa.String(100), nullable=False, server_default=""),
        sa.Column("required_qty", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("source", sa.String(20), nullable=False, server_default="catalog"),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("owner_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("waiver_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attributes", _json(), nullable=False, server_default="{}"),
        sa.UniqueConstraint("plan_id", "category_code", "location_key", name="uq_plan_item"),
    )
    op.create_index("ix_document_plan_items_plan_id", "document_plan_items", ["plan_id"])
    op.create_index("ix_document_plan_items_project_id", "document_plan_items", ["project_id"])
    op.create_index("ix_document_plan_items_category_code", "document_plan_items",
                    ["category_code"])
    op.create_index("ix_document_plan_items_status", "document_plan_items", ["status"])
    op.create_index("ix_plan_item_plan_status", "document_plan_items", ["plan_id", "status"])
    op.create_index("ix_plan_item_project_owner", "document_plan_items",
                    ["project_id", "owner_id"])
    op.create_index("ix_plan_item_due", "document_plan_items", ["plan_id", "due_date"])
    op.create_index("ix_document_plan_items_created_at", "document_plan_items",
                    ["created_at"])

    op.create_table(
        "plan_change_logs",
        *_columns(),
        sa.Column("plan_id", sa.String(36),
                  sa.ForeignKey("document_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("before", _json(), nullable=False, server_default="{}"),
        sa.Column("after", _json(), nullable=False, server_default="{}"),
        sa.Column("actor_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_plan_change_logs_plan_id", "plan_change_logs", ["plan_id"])
    op.create_index("ix_plan_change_plan_created", "plan_change_logs",
                    ["plan_id", "created_at"])
    op.create_index("ix_plan_change_logs_created_at", "plan_change_logs", ["created_at"])


def downgrade() -> None:
    op.drop_table("plan_change_logs")
    op.drop_table("document_plan_items")
    op.drop_table("document_plans")
    op.drop_table("process_document_rules")
    op.drop_table("process_dependencies")
    op.drop_table("construction_processes")
