"""v2.1 P1: 资料员模式派生字段来源与人工覆盖标记.

Revision ID: c1d2e3f4a5b6
Revises: b0c1d2e3f4a5
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c1d2e3f4a5b6"
down_revision = "b0c1d2e3f4a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "form_field_origins",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_key", sa.String(120), nullable=False),
        sa.Column("source_form_code", sa.String(40), nullable=False, server_default=""),
        sa.Column("source_document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_field", sa.String(120), nullable=False, server_default=""),
        sa.Column("source_value", sa.String(2000), nullable=False, server_default=""),
        sa.Column("overridden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("document_id", "field_key", name="uq_form_origin_document_field"),
    )
    op.create_index("ix_form_field_origins_document_id", "form_field_origins", ["document_id"])
    op.create_index("ix_form_field_origins_source_document_id", "form_field_origins",
                    ["source_document_id"])


def downgrade() -> None:
    op.drop_index("ix_form_field_origins_source_document_id", table_name="form_field_origins")
    op.drop_index("ix_form_field_origins_document_id", table_name="form_field_origins")
    op.drop_table("form_field_origins")
