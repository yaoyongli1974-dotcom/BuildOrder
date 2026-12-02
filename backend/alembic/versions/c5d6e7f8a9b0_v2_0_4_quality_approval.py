"""v2.0 P4: inspection batches, materials, tests, acceptance, approvals, signatures.

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c5d6e7f8a9b0"
down_revision: Union[str, None] = "b4c5d6e7f8a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB, "postgresql")


def _columns() -> list:
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "inspection_batches",
        *_columns(),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("structure_node_id", sa.String(36),
                  sa.ForeignKey("project_structure_nodes.id", ondelete="RESTRICT"),
                  nullable=False, index=True),
        sa.Column("subitem_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("batch_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("quantity", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(16), nullable=False, server_default=""),
        sa.Column("inspection_date", sa.Date(), nullable=True),
        sa.Column("conclusion", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("conclusion_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("concluded_at", sa.DateTime(), nullable=True),
        sa.Column("source_document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("remark", sa.String(1000), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.UniqueConstraint("project_id", "batch_no", name="uq_batch_no"),
    )
    op.create_index("ix_batch_project_node", "inspection_batches",
                    ["project_id", "structure_node_id"])
    op.create_index("ix_batch_project_date", "inspection_batches",
                    ["project_id", "inspection_date"])

    op.create_table(
        "material_records",
        *_columns(),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("material_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("material_name", sa.String(255), nullable=False),
        sa.Column("batch_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("supplier", sa.String(255), nullable=False, server_default=""),
        sa.Column("certificate_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("arrival_date", sa.Date(), nullable=True),
        sa.Column("recheck_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("recheck_result", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("structure_node_id", sa.String(36),
                  sa.ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("remark", sa.String(1000), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=True),
    )
    op.create_index("ix_material_project_name", "material_records",
                    ["project_id", "material_name"])
    op.create_index("ix_material_project_node", "material_records",
                    ["project_id", "structure_node_id"])

    op.create_table(
        "test_records",
        *_columns(),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("test_type", sa.String(64), nullable=False),
        sa.Column("specimen_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("commissioned_at", sa.Date(), nullable=True),
        sa.Column("reported_at", sa.Date(), nullable=True),
        sa.Column("result", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("lab_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("structure_node_id", sa.String(36),
                  sa.ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("material_record_id", sa.String(36),
                  sa.ForeignKey("material_records.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("remark", sa.String(1000), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=True),
    )
    op.create_index("ix_test_project_type", "test_records", ["project_id", "test_type"])
    op.create_index("ix_test_project_material", "test_records",
                    ["project_id", "material_record_id"])

    op.create_table(
        "acceptance_records",
        *_columns(),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("inspection_batch_id", sa.String(36),
                  sa.ForeignKey("inspection_batches.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("acceptance_type", sa.String(32), nullable=False),
        sa.Column("conclusion", sa.String(24), nullable=False),
        sa.Column("accepted_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("source_document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("remark", sa.String(1000), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=True),
    )
    op.create_index("ix_acceptance_project_type", "acceptance_records",
                    ["project_id", "acceptance_type"])

    op.create_table(
        "approval_tasks",
        *_columns(),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("document_version_id", sa.String(36),
                  sa.ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("step_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("step_role", sa.String(32), nullable=False),
        sa.Column("assignee_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("round", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("due_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.UniqueConstraint("document_id", "step_no", "round", name="uq_approval_task_step"),
    )
    op.create_index("ix_approval_assignee", "approval_tasks", ["assignee_id", "status"])
    op.create_index("ix_approval_doc", "approval_tasks", ["document_id", "step_no"])
    op.create_index("ix_approval_project_status", "approval_tasks", ["project_id", "status"])

    op.create_table(
        "approval_records",
        *_columns(),
        sa.Column("task_id", sa.String(36),
                  sa.ForeignKey("approval_tasks.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("document_version_id", sa.String(36), nullable=True),
        sa.Column("round", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index("ix_approval_record_task", "approval_records", ["task_id"])

    op.create_table(
        "signature_records",
        *_columns(),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("document_version_id", sa.String(36),
                  sa.ForeignKey("document_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("signer_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("signer_role", sa.String(32), nullable=False, server_default=""),
        sa.Column("signer_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("signed_at", sa.DateTime(), nullable=True),
        sa.Column("signature_kind", sa.String(24), nullable=False,
                  server_default="business_confirm"),
        sa.Column("evidence", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_by", sa.String(36), nullable=True),
        sa.Column("revoke_reason", sa.String(500), nullable=False, server_default=""),
    )
    op.create_index("ix_signature_document", "signature_records", ["document_id"])

    op.create_index("ix_inspection_batches_created_at", "inspection_batches", ["created_at"])
    op.create_index("ix_material_records_created_at", "material_records", ["created_at"])
    op.create_index("ix_test_records_created_at", "test_records", ["created_at"])
    op.create_index("ix_acceptance_records_created_at", "acceptance_records", ["created_at"])
    op.create_index("ix_approval_tasks_created_at", "approval_tasks", ["created_at"])
    op.create_index("ix_approval_records_created_at", "approval_records", ["created_at"])
    op.create_index("ix_signature_records_created_at", "signature_records", ["created_at"])

    with op.batch_alter_table("documents") as batch:
        batch.add_column(sa.Column("stale_review", sa.Boolean(), nullable=False,
                                   server_default=sa.false()))


def downgrade() -> None:
    op.drop_index("ix_inspection_batches_created_at", table_name="inspection_batches")
    op.drop_index("ix_material_records_created_at", table_name="material_records")
    op.drop_index("ix_test_records_created_at", table_name="test_records")
    op.drop_index("ix_acceptance_records_created_at", table_name="acceptance_records")
    op.drop_index("ix_approval_tasks_created_at", table_name="approval_tasks")
    op.drop_index("ix_approval_records_created_at", table_name="approval_records")
    op.drop_index("ix_signature_records_created_at", table_name="signature_records")

    with op.batch_alter_table("documents") as batch:
        batch.drop_column("stale_review")

    op.drop_index("ix_signature_document", table_name="signature_records")
    op.drop_table("signature_records")

    op.drop_index("ix_approval_record_task", table_name="approval_records")
    op.drop_table("approval_records")

    op.drop_index("ix_approval_project_status", table_name="approval_tasks")
    op.drop_index("ix_approval_doc", table_name="approval_tasks")
    op.drop_index("ix_approval_assignee", table_name="approval_tasks")
    op.drop_table("approval_tasks")

    op.drop_index("ix_acceptance_project_type", table_name="acceptance_records")
    op.drop_table("acceptance_records")

    op.drop_index("ix_test_project_material", table_name="test_records")
    op.drop_index("ix_test_project_type", table_name="test_records")
    op.drop_table("test_records")

    op.drop_index("ix_material_project_node", table_name="material_records")
    op.drop_index("ix_material_project_name", table_name="material_records")
    op.drop_table("material_records")

    op.drop_index("ix_batch_project_date", table_name="inspection_batches")
    op.drop_index("ix_batch_project_node", table_name="inspection_batches")
    op.drop_table("inspection_batches")
