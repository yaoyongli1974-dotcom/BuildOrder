"""v2.0 P8: 检验批参考表 inspection_lot_items（标准正文结构化，全局共享）.

Revision ID: a9b0c1d2e3f4
Revises: f8a9b0c1d2e3
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a9b0c1d2e3f4"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inspection_lot_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("standard_code", sa.String(64), nullable=False),
        sa.Column("standard_version", sa.String(60), nullable=False, server_default=""),
        sa.Column("division", sa.String(100), nullable=False, server_default=""),
        sa.Column("subdivision", sa.String(100), nullable=False, server_default=""),
        sa.Column("item_work", sa.String(200), nullable=False, server_default=""),
        sa.Column("lot_id", sa.String(300), nullable=False),
        sa.Column("lot_name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("row_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("clause_no", sa.String(32), nullable=False),
        sa.Column("item_name", sa.String(500), nullable=False),
        sa.Column("quality_standard", sa.Text(), nullable=False, server_default=""),
        sa.Column("inspection_method", sa.Text(), nullable=False, server_default=""),
        sa.Column("inspection_quantity", sa.Text(), nullable=False, server_default=""),
        sa.Column("sub_item", sa.String(500), nullable=False, server_default=""),
        sa.Column("allowed_deviation", sa.String(255), nullable=False, server_default=""),
        sa.Column("source_page", sa.String(60), nullable=False, server_default=""),
        sa.Column("verification", sa.String(40), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("row_key", sa.String(64), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("standard_code", "row_key", name="uq_inspection_lot_row_key"),
    )
    op.create_index("ix_inspection_lot_standard", "inspection_lot_items",
                    ["standard_code", "standard_version"])
    op.create_index("ix_inspection_lot_name", "inspection_lot_items", ["lot_name"])
    op.create_index("ix_inspection_lot_clause", "inspection_lot_items", ["clause_no"])
    op.create_index("ix_inspection_lot_items_created_at", "inspection_lot_items",
                    ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_inspection_lot_items_created_at", table_name="inspection_lot_items")
    op.drop_index("ix_inspection_lot_clause", table_name="inspection_lot_items")
    op.drop_index("ix_inspection_lot_name", table_name="inspection_lot_items")
    op.drop_index("ix_inspection_lot_standard", table_name="inspection_lot_items")
    op.drop_table("inspection_lot_items")
