"""v2.0 P1: standards, standard sets and semantic document categories

Revision ID: e1f2a3b4c5d6
Revises: a1b2c3d4e5f9
Create Date: 2026-12-03

说明：
- 仅新增表与可空/带默认值的列（Expand 阶段），不删除任何既有列或数据。
- 所有新列均带 server_default，历史行可安全回填默认值。
- PostgreSQL 使用 JSONB，SQLite 使用 JSON，与既有迁移保持一致。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, None] = "a1b2c3d4e5f9"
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
    # ---------------------------------------------------------------- 标准主数据
    op.create_table(
        "standards",
        *_columns(),
        sa.Column("code", sa.String(120), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("category", sa.String(20), nullable=False, server_default="local"),
        sa.Column("issuer", sa.String(255), nullable=False, server_default=""),
        sa.Column("region_code", sa.String(12), nullable=False, server_default=""),
        sa.Column("professional", sa.String(50), nullable=False, server_default=""),
        sa.Column("engineering_type", sa.String(100), nullable=False, server_default=""),
        sa.Column("publication_date", sa.Date(), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("verification_state", sa.String(20), nullable=False, server_default="unverified"),
        sa.Column("verification_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_url", sa.String(500), nullable=False, server_default=""),
        sa.Column("scope_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=False, server_default=""),
        sa.UniqueConstraint("code", name="uq_standard_code"),
    )
    op.create_index("ix_standards_code", "standards", ["code"])
    op.create_index("ix_standards_category", "standards", ["category"])
    op.create_index("ix_standards_region_code", "standards", ["region_code"])
    op.create_index("ix_standards_professional", "standards", ["professional"])
    op.create_index("ix_standards_status", "standards", ["status"])
    op.create_index("ix_standards_verification_state", "standards", ["verification_state"])
    op.create_index("ix_standard_region_professional", "standards",
                    ["region_code", "professional"])
    op.create_index("ix_standards_created_at", "standards", ["created_at"])

    op.create_table(
        "standard_versions",
        *_columns(),
        sa.Column("standard_id", sa.String(36),
                  sa.ForeignKey("standards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_label", sa.String(60), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("content_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("published_by", sa.String(36), nullable=True),
        sa.UniqueConstraint("standard_id", "version_label", name="uq_standard_version_label"),
    )
    op.create_index("ix_standard_versions_standard_id", "standard_versions", ["standard_id"])
    op.create_index("ix_standard_versions_status", "standard_versions", ["status"])
    op.create_index("ix_standard_version_status", "standard_versions",
                    ["standard_id", "status"])
    op.create_index("ix_standard_versions_created_at", "standard_versions", ["created_at"])

    op.create_table(
        "standard_applicability",
        *_columns(),
        sa.Column("standard_id", sa.String(36),
                  sa.ForeignKey("standards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("engineering_type", sa.String(100), nullable=False, server_default=""),
        sa.Column("professional", sa.String(50), nullable=False, server_default=""),
        sa.Column("mandatory", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.UniqueConstraint("standard_id", "engineering_type", "professional",
                            name="uq_standard_applicability"),
    )
    op.create_index("ix_standard_applicability_standard_id", "standard_applicability",
                    ["standard_id"])
    op.create_index("ix_standard_applicability_created_at", "standard_applicability",
                    ["created_at"])

    # ---------------------------------------------------------------- 标准包
    op.create_table(
        "standard_sets",
        *_columns(),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("region_code", sa.String(12), nullable=False, server_default=""),
        sa.Column("professional", sa.String(50), nullable=False, server_default=""),
        sa.Column("engineering_type", sa.String(100), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=False, server_default=""),
        sa.UniqueConstraint("code", "version", name="uq_standard_set_code_version"),
    )
    op.create_index("ix_standard_sets_code", "standard_sets", ["code"])
    op.create_index("ix_standard_sets_region_code", "standard_sets", ["region_code"])
    op.create_index("ix_standard_sets_professional", "standard_sets", ["professional"])
    op.create_index("ix_standard_sets_status", "standard_sets", ["status"])
    op.create_index("ix_standard_set_region", "standard_sets",
                    ["region_code", "professional", "status"])
    op.create_index("ix_standard_sets_created_at", "standard_sets", ["created_at"])

    op.create_table(
        "standard_set_members",
        *_columns(),
        sa.Column("set_id", sa.String(36),
                  sa.ForeignKey("standard_sets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("standard_id", sa.String(36),
                  sa.ForeignKey("standards.id", ondelete="SET NULL"), nullable=True),
        sa.Column("standard_code", sa.String(120), nullable=False),
        sa.Column("standard_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("mandatory", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.UniqueConstraint("set_id", "standard_code", name="uq_standard_set_member_code"),
    )
    op.create_index("ix_standard_set_members_set_id", "standard_set_members", ["set_id"])
    op.create_index("ix_standard_set_member_set", "standard_set_members",
                    ["set_id", "sort_order"])
    op.create_index("ix_standard_set_members_created_at", "standard_set_members",
                    ["created_at"])

    # ---------------------------------------------------------------- 既有表扩展
    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(sa.Column("region_code", sa.String(12), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("professional_category", sa.String(50), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("standard_set_id", sa.String(36), nullable=True))
        batch_op.create_foreign_key(
            "fk_projects_standard_set_id", "standard_sets",
            ["standard_set_id"], ["id"], ondelete="SET NULL")
        batch_op.create_index("ix_projects_region_code", ["region_code"])
        batch_op.create_index("ix_projects_professional_category", ["professional_category"])
        batch_op.create_index("ix_projects_standard_set_id", ["standard_set_id"])

    with op.batch_alter_table("project_structure_nodes") as batch_op:
        batch_op.add_column(sa.Column("attributes", _json(), nullable=False,
                                      server_default=sa.text("'{}'")))

    with op.batch_alter_table("document_categories") as batch_op:
        batch_op.add_column(sa.Column("catalog_node_code", sa.String(100), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("required_qty", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("default_template_code", sa.String(100), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("standard_clause_refs", _json(), nullable=False,
                                      server_default=sa.text("'[]'")))

    with op.batch_alter_table("templates") as batch_op:
        batch_op.add_column(sa.Column("standard_id", sa.String(36), nullable=True))
        batch_op.create_foreign_key(
            "fk_templates_standard_id", "standards",
            ["standard_id"], ["id"], ondelete="SET NULL")
        batch_op.create_index("ix_templates_standard_id", ["standard_id"])

    with op.batch_alter_table("catalog_templates") as batch_op:
        batch_op.add_column(sa.Column("standard_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("region_code", sa.String(12), nullable=False,
                                      server_default=""))
        batch_op.add_column(sa.Column("professional_category", sa.String(50), nullable=False,
                                      server_default=""))
        batch_op.create_foreign_key(
            "fk_catalog_templates_standard_id", "standards",
            ["standard_id"], ["id"], ondelete="SET NULL")
        batch_op.create_index("ix_catalog_templates_standard_id", ["standard_id"])
        batch_op.create_index("ix_catalog_templates_region_code", ["region_code"])
        batch_op.create_index("ix_catalog_templates_professional_category",
                              ["professional_category"])


def downgrade() -> None:
    with op.batch_alter_table("catalog_templates") as batch_op:
        batch_op.drop_index("ix_catalog_templates_professional_category")
        batch_op.drop_index("ix_catalog_templates_region_code")
        batch_op.drop_index("ix_catalog_templates_standard_id")
        batch_op.drop_constraint("fk_catalog_templates_standard_id", type_="foreignkey")
        batch_op.drop_column("professional_category")
        batch_op.drop_column("region_code")
        batch_op.drop_column("standard_id")

    with op.batch_alter_table("templates") as batch_op:
        batch_op.drop_index("ix_templates_standard_id")
        batch_op.drop_constraint("fk_templates_standard_id", type_="foreignkey")
        batch_op.drop_column("standard_id")

    with op.batch_alter_table("document_categories") as batch_op:
        batch_op.drop_column("standard_clause_refs")
        batch_op.drop_column("default_template_code")
        batch_op.drop_column("required_qty")
        batch_op.drop_column("catalog_node_code")

    with op.batch_alter_table("project_structure_nodes") as batch_op:
        batch_op.drop_column("attributes")

    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_index("ix_projects_standard_set_id")
        batch_op.drop_index("ix_projects_professional_category")
        batch_op.drop_index("ix_projects_region_code")
        batch_op.drop_constraint("fk_projects_standard_set_id", type_="foreignkey")
        batch_op.drop_column("standard_set_id")
        batch_op.drop_column("professional_category")
        batch_op.drop_column("region_code")

    op.drop_table("standard_set_members")
    op.drop_table("standard_sets")
    op.drop_table("standard_applicability")
    op.drop_table("standard_versions")
    op.drop_table("standards")
