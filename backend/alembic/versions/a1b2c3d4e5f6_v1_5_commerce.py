"""v1.5 commerce: orders, payments, refunds, webhook dedup and ledger

Revision ID: a1b2c3d4e5f6
Revises: b8c9d0e1f2a3
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=Text()), "postgresql")


def _columns():
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "orders",
        *_columns(),
        sa.Column("order_no", sa.String(40), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True),
        sa.Column("plan_code", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("subtotal_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("discount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("provider", sa.String(40), nullable=False, server_default="sandbox"),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.Column("canceled_at", sa.DateTime(), nullable=True),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_index("uq_order_no", "orders", ["order_no"], unique=True)
    op.create_index("uq_order_idempotency", "orders", ["idempotency_key"], unique=True)
    op.create_index("ix_order_buyer_status", "orders", ["user_id", "status"])
    op.create_index("ix_order_org_status", "orders", ["organization_id", "status"])

    op.create_table(
        "order_items",
        *_columns(),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_code", sa.String(40), nullable=False),
        sa.Column("plan_name", sa.String(100), nullable=False, server_default=""),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("unit_price_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("billing_period", sa.String(20), nullable=False, server_default="month"),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_index("ix_order_item_order", "order_items", ["order_id"])

    op.create_table(
        "payments",
        *_columns(),
        sa.Column("payment_no", sa.String(40), nullable=False),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False, server_default="sandbox"),
        sa.Column("provider_payment_no", sa.String(120), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("refunded_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_index("uq_payment_no", "payments", ["payment_no"], unique=True)
    op.create_index("uq_payment_idempotency", "payments", ["idempotency_key"], unique=True)
    op.create_index("uq_payment_provider_no", "payments", ["provider", "provider_payment_no"], unique=True)
    op.create_index("ix_payment_order", "payments", ["order_id"])
    op.create_index("ix_payment_status", "payments", ["status"])

    op.create_table(
        "refunds",
        *_columns(),
        sa.Column("refund_no", sa.String(40), nullable=False),
        sa.Column("payment_id", sa.String(36), sa.ForeignKey("payments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.String(36), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("provider", sa.String(40), nullable=False, server_default="sandbox"),
        sa.Column("provider_refund_no", sa.String(120), nullable=True),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("requested_by", sa.String(36), nullable=False, server_default=""),
        sa.Column("approved_by", sa.String(36), nullable=True),
        sa.Column("processed_at", sa.DateTime(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_index("uq_refund_no", "refunds", ["refund_no"], unique=True)
    op.create_index("uq_refund_idempotency", "refunds", ["idempotency_key"], unique=True)
    op.create_index("uq_refund_provider_no", "refunds", ["provider", "provider_refund_no"], unique=True)
    op.create_index("ix_refund_payment", "refunds", ["payment_id"])

    op.create_table(
        "payment_webhook_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("event_id", sa.String(120), nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False, server_default=""),
        sa.Column("payment_no", sa.String(40), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="received"),
        sa.Column("signature_valid", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("processed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("uq_webhook_provider_event", "payment_webhook_events",
                    ["provider", "event_id"], unique=True)
    op.create_index("ix_webhook_status", "payment_webhook_events", ["status"])

    op.create_table(
        "commerce_ledger",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("entry_type", sa.String(40), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False, server_default="in"),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("order_id", sa.String(36), nullable=True),
        sa.Column("payment_id", sa.String(36), nullable=True),
        sa.Column("refund_id", sa.String(36), nullable=True),
        sa.Column("subscription_id", sa.String(36), nullable=True),
        sa.Column("actor_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("detail", _json(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_ledger_order", "commerce_ledger", ["order_id"])
    op.create_index("ix_ledger_payment", "commerce_ledger", ["payment_id"])
    op.create_index("ix_ledger_created", "commerce_ledger", ["created_at"])


def downgrade() -> None:
    op.drop_table("commerce_ledger")
    op.drop_table("payment_webhook_events")
    op.drop_table("refunds")
    op.drop_table("payments")
    op.drop_table("order_items")
    op.drop_table("orders")
