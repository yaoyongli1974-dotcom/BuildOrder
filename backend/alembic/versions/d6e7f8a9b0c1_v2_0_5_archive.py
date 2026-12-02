"""v2.0 P5: archive volumes and items (组卷 / 卷内目录 / 移交).

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d6e7f8a9b0c1"
down_revision = "c5d6e7f8a9b0"
branch_labels = None
depends_on = None

TABLES = ("archive_volumes", "archive_items")


def _json():
    return sa.JSON().with_variant(postgresql.JSONB, "postgresql")


def _created_index(table: str) -> None:
    op.create_index(f"ix_{table}_created_at", table, ["created_at"])


def upgrade() -> None:
    op.create_table(
        "archive_volumes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36),
                  sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("volume_no", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("category", sa.String(64), nullable=False, server_default="construction"),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("handover_to", sa.String(255), nullable=False, server_default=""),
        sa.Column("handover_at", sa.String(32), nullable=False, server_default=""),
        sa.Column("handover_evidence", _json(), nullable=False, server_default="{}"),
        sa.Column("remark", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("project_id", "volume_no", name="uq_archive_volume_no"),
    )
    op.create_index("ix_archive_volume_project_status", "archive_volumes",
                    ["project_id", "status"])
    _created_index("archive_volumes")

    op.create_table(
        "archive_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("volume_id", sa.String(36),
                  sa.ForeignKey("archive_volumes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("document_version_id", sa.String(36),
                  sa.ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("order_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("archive_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("title_snapshot", sa.String(255), nullable=False, server_default=""),
        sa.Column("version_snapshot", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("volume_id", "document_id", "archive_code",
                            name="uq_archive_item_document_code"),
    )
    op.create_index("ix_archive_item_volume_order", "archive_items", ["volume_id", "order_no"])
    op.create_index("ix_archive_item_document", "archive_items", ["document_id"])
    _created_index("archive_items")


def downgrade() -> None:
    op.drop_index("ix_archive_items_created_at", table_name="archive_items")
    op.drop_index("ix_archive_item_document", table_name="archive_items")
    op.drop_index("ix_archive_item_volume_order", table_name="archive_items")
    op.drop_table("archive_items")

    op.drop_index("ix_archive_volumes_created_at", table_name="archive_volumes")
    op.drop_index("ix_archive_volume_project_status", table_name="archive_volumes")
    op.drop_table("archive_volumes")
