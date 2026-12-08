"""v2.0 P10: 检验批 ↔ 检验批库显式关联.

Revision ID: b0c1d2e3f4a5
Revises: a9b0c1d2e3f4
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b0c1d2e3f4a5"
down_revision = "a9b0c1d2e3f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("inspection_batches") as batch:
        batch.add_column(sa.Column("inspection_lot_item_id", sa.String(36), nullable=True))
        batch.create_foreign_key(
            "fk_batch_inspection_lot_item", "inspection_lot_items",
            ["inspection_lot_item_id"], ["id"], ondelete="SET NULL")
        batch.create_index("ix_batch_inspection_lot", ["inspection_lot_item_id"])


def downgrade() -> None:
    with op.batch_alter_table("inspection_batches") as batch:
        batch.drop_index("ix_batch_inspection_lot")
        batch.drop_constraint("fk_batch_inspection_lot_item", type_="foreignkey")
        batch.drop_column("inspection_lot_item_id")
