"""v2.0 P7: 归档目录参考表 archive_catalog_items（标准建议目录，全局共享）.

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7f8a9b0c1d2"
down_revision = "d6e7f8a9b0c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "archive_catalog_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("catalog_code", sa.String(64), nullable=False),
        sa.Column("catalog_version", sa.String(60), nullable=False, server_default=""),
        sa.Column("item_no", sa.Integer(), nullable=False),
        sa.Column("page_no", sa.Integer(), nullable=True),
        sa.Column("category_code", sa.String(16), nullable=False, server_default=""),
        sa.Column("category_name", sa.String(100), nullable=False, server_default=""),
        sa.Column("group_title", sa.String(100), nullable=False, server_default=""),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("source", sa.String(255), nullable=False, server_default=""),
        sa.Column("construction_state", sa.String(16), nullable=False, server_default="none"),
        sa.Column("supervision_state", sa.String(16), nullable=False, server_default="none"),
        sa.Column("owner_state", sa.String(16), nullable=False, server_default="none"),
        sa.Column("archive_state", sa.String(16), nullable=False, server_default="none"),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.Column("checksum", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("catalog_code", "catalog_version", "item_no",
                            name="uq_archive_catalog_item_no"),
    )
    op.create_index("ix_archive_catalog_code_category", "archive_catalog_items",
                    ["catalog_code", "catalog_version", "category_code"])
    op.create_index("ix_archive_catalog_name", "archive_catalog_items", ["name"])
    op.create_index("ix_archive_catalog_items_created_at", "archive_catalog_items",
                    ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_archive_catalog_items_created_at", table_name="archive_catalog_items")
    op.drop_index("ix_archive_catalog_name", table_name="archive_catalog_items")
    op.drop_index("ix_archive_catalog_code_category", table_name="archive_catalog_items")
    op.drop_table("archive_catalog_items")
