"""v1.5 AI governance: clause sources, suggestion provenance and audit columns

Revision ID: a1b2c3d4e5f7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "standard_clauses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("clause_no", sa.String(60), nullable=False, server_default=""),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_document", sa.String(255), nullable=False),
        sa.Column("source_url", sa.String(500), nullable=False, server_default=""),
        sa.Column("version", sa.String(60), nullable=False, server_default=""),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("imported_by", sa.String(36), nullable=False, server_default=""),
        sa.UniqueConstraint("code", "clause_no", "version", name="uq_standard_clause_version"),
    )
    op.create_index("ix_standard_clause_code", "standard_clauses", ["code", "clause_no"])

    with op.batch_alter_table("ai_suggestions") as batch:
        batch.add_column(sa.Column("original_value", sa.Text(), nullable=False,
                                   server_default=""))
        batch.add_column(sa.Column("decision_reason", sa.Text(), nullable=False,
                                   server_default=""))
        batch.add_column(sa.Column("source_ref", _json(), nullable=False,
                                   server_default=sa.text("'{}'")))
        batch.add_column(sa.Column("model_version", sa.String(60), nullable=False,
                                   server_default=""))
        batch.add_column(sa.Column("context_hash", sa.String(64), nullable=False,
                                   server_default=""))
        batch.add_column(sa.Column("confidence", sa.Float(), nullable=False,
                                   server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("ai_suggestions") as batch:
        for column in ("confidence", "context_hash", "model_version", "source_ref",
                       "decision_reason", "original_value"):
            batch.drop_column(column)
    op.drop_index("ix_standard_clause_code", table_name="standard_clauses")
    op.drop_table("standard_clauses")
