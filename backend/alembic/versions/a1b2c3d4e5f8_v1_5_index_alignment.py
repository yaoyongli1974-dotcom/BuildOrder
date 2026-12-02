"""v1.5 index alignment: created_at / refund query indexes

Revision ID: a1b2c3d4e5f8
Revises: a1b2c3d4e5f7
Create Date: 2026-12-02

v1.5 的 commerce / AI 迁移漏建了 TimestampMixin 默认的 created_at 索引，
refunds 也缺少按订单与状态查询的索引。补齐后 `alembic check` 与 ORM 元数据一致。
"""
from typing import Sequence, Union

from alembic import op

revision: str = "a1b2c3d4e5f8"
down_revision: Union[str, None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEXES = (
    ("ix_orders_created_at", "orders", ["created_at"]),
    ("ix_order_items_created_at", "order_items", ["created_at"]),
    ("ix_payments_created_at", "payments", ["created_at"]),
    ("ix_refunds_created_at", "refunds", ["created_at"]),
    ("ix_refunds_order_id", "refunds", ["order_id"]),
    ("ix_refunds_status", "refunds", ["status"]),
    ("ix_standard_clauses_created_at", "standard_clauses", ["created_at"]),
)


def upgrade() -> None:
    for name, table, columns in _INDEXES:
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _columns in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
