"""v1.6.0 独立账务审计回归：一致账本 PASS，支付/AI 偏差必须被识别。"""
from __future__ import annotations

from datetime import timedelta

from app.core.base import utcnow
from app.core.database import SessionLocal
from app.models.ai_billing import (
    AiBudget, AiCall, AiPriceVersion, ReconciliationFinding, ReconciliationRun,
)
from app.models.commerce import CommerceLedger, Order, OrderItem, Payment, Refund
from app.models.product import Plan, Subscription
from app.models.user import Organization, User
from app.services.financial_audit import run_financial_audit


def _seed(db):
    now = utcnow()
    user = User(email="audit@example.com", username="audit", hashed_password="x")
    db.add(user)
    db.flush()
    org = Organization(name="审计组织", code="AUDIT-ORG", created_by=user.id)
    db.add(org)
    db.flush()
    plan = Plan(code="audit-plan", name="审计套餐", price_cents=9900)
    db.add(plan)
    db.flush()
    order = Order(order_no="AUDIT-ORDER", user_id=user.id, organization_id=org.id,
                  plan_code=plan.code, status="paid", currency="CNY",
                  subtotal_cents=9900, discount_cents=0, total_cents=9900,
                  provider="external-sandbox", paid_at=now)
    db.add(order)
    db.flush()
    db.add(OrderItem(order_id=order.id, plan_code=plan.code, plan_name=plan.name,
                     quantity=1, unit_price_cents=9900, amount_cents=9900))
    payment = Payment(payment_no="AUDIT-PAY", order_id=order.id,
                      provider="external-sandbox", provider_payment_no="EXT-1",
                      status="partially_refunded", amount_cents=9900, currency="CNY",
                      refunded_cents=1000, paid_at=now)
    db.add(payment)
    db.flush()
    refund = Refund(refund_no="AUDIT-REFUND", payment_id=payment.id, order_id=order.id,
                    amount_cents=1000, currency="CNY", status="succeeded",
                    provider="external-sandbox", provider_refund_no="EXT-R-1",
                    processed_at=now)
    db.add(refund)
    db.flush()
    db.add_all([
        CommerceLedger(entry_type="payment_succeeded",
                       idempotency_key=f"payment_succeeded:{payment.id}", direction="in",
                       amount_cents=9900, currency="CNY", order_id=order.id,
                       payment_id=payment.id),
        CommerceLedger(entry_type="refund_succeeded",
                       idempotency_key=f"refund_succeeded:{refund.id}", direction="out",
                       amount_cents=1000, currency="CNY", order_id=order.id,
                       payment_id=payment.id, refund_id=refund.id),
    ])
    db.add(Subscription(organization_id=org.id, plan_code=plan.code, status="active",
                        period_start=now, period_end=now + timedelta(days=30)))
    price = AiPriceVersion(provider="http-model", model="audit-model", version="v1",
                           input_price_micros_per_1k=30000,
                           output_price_micros_per_1k=60000, effective_at=now)
    db.add(price)
    db.flush()
    cost = (1000 * 30000) // 1000 + (500 * 60000) // 1000
    call = AiCall(request_id="audit-ai", user_id=user.id, organization_id=org.id,
                  provider="http-model", model="audit-model", status="succeeded",
                  input_tokens=1000, output_tokens=500, total_tokens=1500,
                  billable_input_tokens=1000, billable_output_tokens=500,
                  price_version_id=price.id,
                  price_snapshot={"price_version_id": price.id,
                                  "input_price_micros_per_1k": 30000,
                                  "output_price_micros_per_1k": 60000},
                  estimated_cost_micros=cost, actual_cost_micros=cost,
                  billed_cost_micros=cost, billing_status="settled",
                  completed_at=now)
    db.add(call)
    db.add(AiBudget(scope_type="global", scope_id="", period="daily",
                    period_start=now.strftime("%Y-%m-%d"),
                    limit_micros=5_000_000_000, used_micros=cost))
    db.commit()
    return {"order": order, "payment": payment, "refund": refund, "call": call}


def test_financial_audit_passes_consistent_ledger():
    db = SessionLocal()
    try:
        _seed(db)
        report = run_financial_audit(db)
        assert report["status"] == "PASS", report
        assert report["severity"]["P0"] == 0
        assert report["counts"]["orders"] == 1
        assert report["counts"]["ai_calls"] == 1
    finally:
        db.close()


def test_financial_audit_detects_payment_amount_and_ledger_drift():
    db = SessionLocal()
    try:
        rows = _seed(db)
        rows["payment"].amount_cents = 9800
        db.commit()
        report = run_financial_audit(db)
        codes = {f["code"] for f in report["findings"]}
        assert "PAYMENT_AMOUNT_MISMATCH" in codes
        assert "PAYMENT_LEDGER_MISMATCH" in codes
        assert report["status"] == "FAIL"
    finally:
        db.close()


def test_financial_audit_detects_ai_price_snapshot_drift():
    db = SessionLocal()
    try:
        rows = _seed(db)
        rows["call"].billed_cost_micros = 1
        db.commit()
        report = run_financial_audit(db)
        codes = {f["code"] for f in report["findings"]}
        assert "AI_BILLING_COST_MISMATCH" in codes
        assert report["severity"]["P0"] >= 1
    finally:
        db.close()


def test_open_reconciliation_findings_are_not_hidden():
    db = SessionLocal()
    try:
        _seed(db)
        run = ReconciliationRun(run_no="AUDIT-RUN", status="completed",
                                auto_fix=True, finding_count=1)
        db.add(run)
        db.flush()
        db.add(ReconciliationFinding(run_id=run.id, finding_type="payment_ledger",
                                     severity="critical", entity_type="payment",
                                     entity_id="AUDIT-PAY", status="open",
                                     evidence={"kept": True}))
        db.commit()
        report = run_financial_audit(db)
        assert report["counts"]["reconciliation_open"] == 1
        assert report["open_reconciliation_findings"][0]["entity_id"] == "AUDIT-PAY"
    finally:
        db.close()
