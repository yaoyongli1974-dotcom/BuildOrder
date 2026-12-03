"""v2.0 P8: 组卷条目关联归档目录条目（archive_items.catalog_item_id）.

把"实际归档的这份资料"与"归档目录要求的那个条目"显式连起来，
用于计算项目级归档覆盖率与缺项清单。不做名称模糊匹配，
匹配不上就是匹配不上，宁可报缺项也不猜。

Revision ID: f8a9b0c1d2e3
Revises: e7f8a9b0c1d2
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f8a9b0c1d2e3"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("archive_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("catalog_item_id", sa.String(36), nullable=True))
        batch_op.create_foreign_key(
            "fk_archive_item_catalog_item", "archive_catalog_items",
            ["catalog_item_id"], ["id"], ondelete="SET NULL")
        batch_op.create_index("ix_archive_item_catalog", ["catalog_item_id"])


def downgrade() -> None:
    with op.batch_alter_table("archive_items", schema=None) as batch_op:
        batch_op.drop_index("ix_archive_item_catalog")
        batch_op.drop_constraint("fk_archive_item_catalog_item", type_="foreignkey")
        batch_op.drop_column("catalog_item_id")
