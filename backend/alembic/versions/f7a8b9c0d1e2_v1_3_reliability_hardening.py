"""v1.3 reliability hardening: review optimistic lock + single active review.

Revision ID: f7a8b9c0d1e2
Revises: c3f4a1b2d6e7
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, None] = "c3f4a1b2d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "template_reviews",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    # 升级前收敛历史脏数据：同一模板若存在多条进行中审核，保留最新一条，
    # 其余取消（不是 approved 历史，可安全终止），否则部分唯一索引无法创建。
    op.execute(sa.text("""
        WITH ranked AS (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY template_id
                       ORDER BY version_no DESC, id DESC
                   ) AS rn
            FROM template_reviews
            WHERE state IN ('submitted', 'reviewing')
        )
        UPDATE template_reviews
        SET state = 'cancelled',
            decision_reason = 'v1.3 迁移：同一模板仅保留最新进行中审核',
            decided_at = CURRENT_TIMESTAMP
        WHERE id IN (SELECT id FROM ranked WHERE rn > 1)
    """))
    # SQLite 与 PostgreSQL 都支持部分唯一索引：同一模板只能有一个进行中审核。
    op.create_index(
        "uq_template_review_active",
        "template_reviews",
        ["template_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('submitted','reviewing')"),
        sqlite_where=sa.text("state IN ('submitted','reviewing')"),
    )
    # PostgreSQL 严格校验 VARCHAR 长度；用户名（≤100）作为审计 target_id 时
    # 旧的 36 字符列会 500，超长 X-Request-ID 同理。
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column("target_id", type_=sa.String(150), existing_type=sa.String(36))
        batch.alter_column("request_id", type_=sa.String(128), existing_type=sa.String(64))


def downgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column("request_id", type_=sa.String(64), existing_type=sa.String(128))
        batch.alter_column("target_id", type_=sa.String(36), existing_type=sa.String(150))
    op.drop_index("uq_template_review_active", table_name="template_reviews")
    op.drop_column("template_reviews", "version")
