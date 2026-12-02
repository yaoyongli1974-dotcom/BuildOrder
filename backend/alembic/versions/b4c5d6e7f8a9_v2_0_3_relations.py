"""v2.0 P3: document relations semantics and plan item linkage.

Revision ID: b4c5d6e7f8a9
Revises: f2a3b4c5d6e7
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b4c5d6e7f8a9"
down_revision: Union[str, None] = "f2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB, "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("document_relations") as batch:
        batch.add_column(sa.Column("relation_code", sa.String(30), nullable=False, server_default=""))
        batch.add_column(sa.Column("required", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("meta", _json(), nullable=False, server_default=sa.text("'{}'")))
        batch.add_column(sa.Column("created_by", sa.String(36), nullable=False, server_default=""))
        batch.create_index("ix_relation_from_code", ["from_document_id", "relation_code"])
        batch.create_index("ix_relation_to_code", ["to_document_id", "relation_code"])

    with op.batch_alter_table("documents") as batch:
        batch.add_column(sa.Column("plan_item_id", sa.String(36), nullable=True))
        batch.create_index("ix_documents_plan_item_id", ["plan_item_id"])

    # 历史 copy 关系补语义编码（relation_type 保留不动）
    op.execute("UPDATE document_relations SET relation_code = 'copy' WHERE relation_code = ''")


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.drop_index("ix_documents_plan_item_id")
        batch.drop_column("plan_item_id")

    with op.batch_alter_table("document_relations") as batch:
        batch.drop_index("ix_relation_to_code")
        batch.drop_index("ix_relation_from_code")
        batch.drop_column("created_by")
        batch.drop_column("meta")
        batch.drop_column("required")
        batch.drop_column("relation_code")
