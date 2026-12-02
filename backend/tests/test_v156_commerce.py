"""v1.5.6 商业交易最终一致性测试：退款未知态、幂等结算、流水唯一、对账恢复。"""
from __future__ import annotations

import json

from sqlalchemy import func, select

from app.core.base import utcnow
from app.core.database import SessionLocal
from app.models.commerce import CommerceLedger, Order, Payment, Refund
from app.models.product import Subscription
from app.models.user import User
from app.services import commerce_service
from app.services.payment_adapters import RefundResult, WebhookEnvelope, get_provider

BASE = "/api/v1"
PASSWORD = "StrongPass123!"


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register(c, username):
    r = c.post(f"{BASE}/auth/register", json={
        "email": f"{username}@example.com", "username": username,
        "password": PASSWORD, "full_name": username,
    })
    assert r.status_code == 201, r.text
    return r.json()


def _login(c, username):
    r = c.post(f"{BASE}/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _webhook(c, provider, payload):
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    headers = {"Content-Type": "application/json",
               "X-Payment-Signature": get_provider(provider).sign(body)}
    return c.post(f"{BASE}/commerce/webhooks/{provider}", content=body, headers=headers)


def _payload(payment_no, amount, *, event_id="evt-1", kind="payment.succeeded", **extra):
    return {"id": event_id, "type": kind, "payment_no": payment_no,
            "amount_cents": amount, "currency": "CNY", **extra}


def _order(c, token, *, plan="pro", key=None, provider="sandbox"):
    payload = {"plan_code": plan, "provider": provider}
    if key:
        payload["idempotency_key"] = key
    r = c.post(f"{BASE}/commerce/orders", json=payload, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _pay(c, token, order_no, *, key=None):
    payload = {"provider": "sandbox"}
    if key:
        payload["idempotency_key"] = key
    r = c.post(f"{BASE}/commerce/orders/{order_no}/payments", json=payload,
               headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _succeed(c, payment, *, event_id="evt-success"):
    r = _webhook(c, "sandbox", _payload(
        payment["payment_no"], payment["amount_cents"], event_id=event_id))
    assert r.status_code == 200, r.text
    return r.json()


def _users(c):
    _register(c, "admin")
    _register(c, "bob")
    return _login(c, "admin"), _login(c, "bob")


def _paid_payment(client, token):
    order = _order(client, token)
    payment = _pay(client, token, order["order_no"])
    _succeed(client, payment)
    return order, payment


class _TimeoutProvider:
    name = "sandbox"

    def refund(self, **_kwargs):
        raise TimeoutError("upstream read timeout")


class _UnknownProvider:
    name = "sandbox"

    def refund(self, *, payment_no, refund_no, amount_cents, reason):
        return RefundResult(provider_refund_no=f"sandbox_refund_{refund_no}",
                            status="unknown",
                            detail={"payment_no": payment_no, "amount": amount_cents})


class _SuccessProvider:
    name = "sandbox"

    def refund(self, *, payment_no, refund_no, amount_cents, reason):
        return RefundResult(provider_refund_no=f"sandbox_refund_{refund_no}",
                            status="succeeded",
                            detail={"payment_no": payment_no, "amount": amount_cents})


def _refund(client, token, payment_no, amount, key):
    r = client.post(f"{BASE}/commerce/payments/{payment_no}/refunds",
                    json={"amount_cents": amount, "reason": "test",
                          "idempotency_key": key}, headers=_auth(token))
    return r


# ---------- 退款 unknown / 资金占用 ----------

def test_refund_timeout_enters_unknown_and_keeps_funds_reserved(client, monkeypatch):
    _admin, bob = _users(client)
    _order_row, payment = _paid_payment(client, bob)
    monkeypatch.setattr(commerce_service, "get_provider", lambda _name: _TimeoutProvider())

    r = _refund(client, bob, payment["payment_no"], 4000, "timeout-1")
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "unknown"

    db = SessionLocal()
    try:
        refund = db.execute(select(Refund).where(
            Refund.id == r.json()["id"])).scalar_one()
        assert refund.status == "unknown"
        assert refund.processed_at is None
        pay = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        assert pay.refunded_cents == 0  # 资金仍占用，未结算
        types = db.execute(select(CommerceLedger.entry_type).where(
            CommerceLedger.refund_id == refund.id)).scalars().all()
        assert types.count("refund_unknown") == 1
        assert "refund_succeeded" not in types
    finally:
        db.close()

    # unknown 占用余额：9900 - 4000，只能再退 5900
    assert _refund(client, bob, payment["payment_no"], 5901, "next-too-much").status_code == 409


def test_unknown_refund_can_be_verified_success_or_failed(client, monkeypatch):
    _admin, bob = _users(client)
    _order_row, payment = _paid_payment(client, bob)
    monkeypatch.setattr(commerce_service, "get_provider", lambda _name: _UnknownProvider())
    r = _refund(client, bob, payment["payment_no"], 3000, "unknown-1")
    assert r.status_code == 201 and r.json()["status"] == "unknown"
    refund_no = r.json()["refund_no"]

    # 渠道核实为成功：按 provider_refund_no 结算，资金只扣一次
    db = SessionLocal()
    try:
        refund = db.execute(select(Refund).where(Refund.refund_no == refund_no)).scalar_one()
        commerce_service._settle_refund(
            db, refund, provider_refund_no="sandbox_refund_verified")
        db.commit()
    finally:
        db.close()
    r = client.get(f"{BASE}/commerce/refunds/{refund_no}", headers=_auth(bob))
    assert r.json()["status"] == "succeeded"
    db = SessionLocal()
    try:
        pay = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        assert pay.refunded_cents == 3000
    finally:
        db.close()

    # 重复结算幂等：不会再累加 refunded_cents，也不会新增第二条 refund_succeeded
    db = SessionLocal()
    try:
        refund = db.execute(select(Refund).where(Refund.refund_no == refund_no)).scalar_one()
        before = db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.entry_type == "refund_succeeded",
            CommerceLedger.refund_id == refund.id)).scalar_one()
        commerce_service._settle_refund(db, refund, provider_refund_no="sandbox_refund_verified")
        commerce_service._settle_refund(db, refund, provider_refund_no="sandbox_refund_verified")
        db.commit()
        after = db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.entry_type == "refund_succeeded",
            CommerceLedger.refund_id == refund.id)).scalar_one()
        pay = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        assert before == 1 and after == 1
        assert pay.refunded_cents == 3000
    finally:
        db.close()


def test_unknown_refund_failed_releases_reserved_funds(client, monkeypatch):
    _admin, bob = _users(client)
    _order_row, payment = _paid_payment(client, bob)
    monkeypatch.setattr(commerce_service, "get_provider", lambda _name: _TimeoutProvider())
    r = _refund(client, bob, payment["payment_no"], 9900, "all-unknown")
    assert r.json()["status"] == "unknown"
    # 全额 unknown 时不能再退
    assert _refund(client, bob, payment["payment_no"], 1, "blocked").status_code == 409

    # 渠道确认未执行 → failed，释放全部可退余额
    db = SessionLocal()
    try:
        commerce_service._refund_failed(
            db, get_provider("sandbox"), WebhookEnvelope(
                event_id="verify-failed", event_type="refund.failed",
                payment_no=payment["payment_no"], amount_cents=9900,
                currency="CNY", status="failed", reason="provider_declined"))
        db.commit()
    finally:
        db.close()
    assert client.get(f"{BASE}/commerce/refunds/{r.json()['refund_no']}",
                      headers=_auth(bob)).json()["status"] == "failed"

    monkeypatch.setattr(commerce_service, "get_provider", lambda _name: _SuccessProvider())
    retry = _refund(client, bob, payment["payment_no"], 9900, "retry-after-fail")
    assert retry.status_code == 201 and retry.json()["status"] == "succeeded"


# ---------- 流水唯一约束 ----------

def test_ledger_idempotency_key_prevents_duplicate_rows(client):
    _admin, bob = _users(client)
    _order_row, payment = _paid_payment(client, bob)
    db = SessionLocal()
    try:
        pay = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        key = f"manual:{pay.id}"
        first = commerce_service._ledger(
            db, "payment_succeeded", pay.amount_cents, payment_id=pay.id,
            idempotency_key=key)
        db.commit()
        second = commerce_service._ledger(
            db, "payment_succeeded", pay.amount_cents, payment_id=pay.id,
            idempotency_key=key)
        db.commit()
        assert first.id == second.id
        count = db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.idempotency_key == key)).scalar_one()
        assert count == 1
    finally:
        db.close()


# ---------- 对账：自动修复 / 断点 / 差异队列 ----------

def test_reconciliation_backfills_missing_ledger_once(client):
    admin, bob = _users(client)
    _order_row, payment = _paid_payment(client, bob)
    db = SessionLocal()
    try:
        pay = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        db.execute(CommerceLedger.__table__.delete().where(
            CommerceLedger.entry_type == "payment_succeeded",
            CommerceLedger.payment_id == pay.id))
        db.commit()
        payment_id = pay.id
    finally:
        db.close()

    r = client.post(f"{BASE}/commerce/admin/reconciliation/runs",
                    json={"auto_fix": True}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "completed"
    assert run["fixed_count"] >= 1
    assert run["cursor"] == ""

    db = SessionLocal()
    try:
        count = db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.entry_type == "payment_succeeded",
            CommerceLedger.payment_id == payment_id)).scalar_one()
        assert count == 1
    finally:
        db.close()

    detail = client.get(f"{BASE}/commerce/admin/reconciliation/runs/{run['id']}",
                        headers=_auth(admin)).json()
    types = [f["finding_type"] for f in detail["findings"]]
    assert "payment_ledger_missing" in types

    # 再跑一次不会重复补流水
    r2 = client.post(f"{BASE}/commerce/admin/reconciliation/runs",
                     json={"auto_fix": True}, headers=_auth(admin))
    assert r2.status_code == 201
    db = SessionLocal()
    try:
        count = db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.entry_type == "payment_succeeded",
            CommerceLedger.payment_id == payment_id)).scalar_one()
        assert count == 1
    finally:
        db.close()


def test_reconciliation_resumes_from_cursor(client):
    admin, bob = _users(client)
    _order_row, _payment = _paid_payment(client, bob)
    run_id = "run-resume-v156"
    db = SessionLocal()
    try:
        from app.models.ai_billing import ReconciliationRun
        db.add(ReconciliationRun(
            id=run_id, run_no="REC-RESUME-V156", status="running", trigger="manual",
            auto_fix=False, cursor="payment_ledger", checked_counts={},
            detail={"checks": ["payment_ledger"]}, started_at=utcnow(),
        ))
        db.commit()
    finally:
        db.close()

    r = client.post(f"{BASE}/commerce/admin/reconciliation/runs",
                    json={"auto_fix": False, "run_id": run_id}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "completed"
    assert "payment_ledger" not in run["checked_counts"]
    db = SessionLocal()
    try:
        from app.models.ai_billing import ReconciliationRun
        stored = db.get(ReconciliationRun, run_id)
        assert stored.detail["checks"].count("payment_ledger") == 1
        assert set(stored.detail["checks"]) == set(commerce_service.RECONCILIATION_CHECKS)
    finally:
        db.close()


def test_reconciliation_flags_over_refund_and_entitlement_without_source(client):
    admin, bob = _users(client)
    _order_row, payment = _paid_payment(client, bob)
    db = SessionLocal()
    try:
        pay = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        pay.refunded_cents = pay.amount_cents + 1  # 人为制造超额退款
        user = db.execute(select(User).where(User.username == "bob")).scalar_one()
        sub = db.execute(select(Subscription).where(
            Subscription.user_id == user.id)).scalar_one()
        from app.models.product import SubscriptionEvent
        db.execute(SubscriptionEvent.__table__.delete().where(
            SubscriptionEvent.subscription_id == sub.id))
        sub.status = "active"
        db.add(sub)  # 删除 payment_activated 事件 → 无来源权益
        db.commit()
    finally:
        db.close()

    r = client.post(f"{BASE}/commerce/admin/reconciliation/runs",
                    json={"auto_fix": False}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    detail = client.get(f"{BASE}/commerce/admin/reconciliation/runs/{r.json()['id']}",
                        headers=_auth(admin)).json()
    types = {f["finding_type"] for f in detail["findings"]}
    assert "refund_exceeds_paid" in types
    assert "entitlement_without_source" in types
    manual = [f for f in detail["findings"] if f["status"] == "manual"]
    assert any(f["finding_type"] == "refund_exceeds_paid" for f in manual)


def test_reconciliation_flags_ai_budget_reservation_leak(client):
    admin, _bob = _users(client)
    from app.models.ai_billing import AiBudget
    db = SessionLocal()
    try:
        user = db.execute(select(User).where(User.username == "admin")).scalar_one()
        db.add(AiBudget(
            scope_type="user", scope_id=user.id, period="daily",
            period_start=utcnow().strftime("%Y-%m-%d"),
            limit_micros=1_000_000, used_micros=0, reserved_micros=12_345,
        ))
        db.commit()
    finally:
        db.close()

    r = client.post(f"{BASE}/commerce/admin/reconciliation/runs",
                    json={"auto_fix": True}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    detail = client.get(f"{BASE}/commerce/admin/reconciliation/runs/{r.json()['id']}",
                        headers=_auth(admin)).json()
    leaks = [f for f in detail["findings"] if f["finding_type"] == "ai_budget_leak"]
    assert leaks, detail
    assert leaks[0]["severity"] == "high"
    assert leaks[0]["status"] == "manual"
    assert leaks[0]["evidence"]["reserved_micros"] == 12_345
    assert leaks[0]["evidence"]["expected_micros"] == 0


def test_monthly_budget_ignores_previous_month_calls(client):
    """月度预算边界：上月未结算调用不得被计入本月预期占用。"""
    admin, _bob = _users(client)
    from datetime import timedelta

    from app.models.ai_billing import AiBudget, AiCall
    db = SessionLocal()
    try:
        user = db.execute(select(User).where(User.username == "admin")).scalar_one()
        db.add(AiCall(
            request_id="prev-month-reserved", user_id=user.id, provider="http-model",
            model="gpt-4o-mini", status="pending", billing_status="reserved",
            estimated_cost_micros=5_000, actual_cost_micros=0, billed_cost_micros=0,
            created_at=utcnow() - timedelta(days=40),
        ))
        db.add(AiBudget(
            scope_type="user", scope_id=user.id, period="monthly",
            period_start=utcnow().strftime("%Y-%m"),
            limit_micros=1_000_000, used_micros=0, reserved_micros=0,
        ))
        db.commit()
    finally:
        db.close()

    r = client.post(f"{BASE}/commerce/admin/reconciliation/runs",
                    json={"auto_fix": True}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    detail = client.get(f"{BASE}/commerce/admin/reconciliation/runs/{r.json()['id']}",
                        headers=_auth(admin)).json()
    leaks = [f for f in detail["findings"] if f["finding_type"] == "ai_budget_leak"]
    assert not leaks, leaks


def test_refund_before_payment_is_settled_after_payment(client):
    """乱序回调：退款先到不得在未支付状态结算，支付成功后再结算并撤销权益。"""
    from app.models.product import Subscription

    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    db = SessionLocal()
    try:
        row = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        refund = Refund(
            refund_no="RF-LATE-1", payment_id=row.id, order_id=row.order_id,
            amount_cents=row.amount_cents, status="pending", provider="sandbox",
            provider_refund_no="prov-refund-late", requested_by="late-refund-test",
        )
        db.add(refund)
        db.commit()
        commerce_service._settle_refund(
            db, refund, provider_refund_no="prov-refund-late")
        db.commit()
        db.refresh(refund)
        db.refresh(row)
        assert refund.status == "unknown"
        assert refund.failure_reason == "payment_not_settled"
        assert row.status == "pending"
        assert row.refunded_cents == 0
    finally:
        db.close()

    _succeed(client, payment, event_id="evt-late-pay")
    db = SessionLocal()
    try:
        row = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        refund = db.execute(select(Refund).where(
            Refund.refund_no == "RF-LATE-1")).scalar_one()
        order_row = db.get(Order, row.order_id)
        sub = db.execute(select(Subscription).where(
            Subscription.user_id == order_row.user_id)).scalar_one_or_none()
        assert row.status == "refunded"
        assert row.refunded_cents == row.amount_cents
        assert refund.status == "succeeded"
        assert sub is not None and sub.status == "canceled"
    finally:
        db.close()

    # 重复支付成功回调不得重复结算退款。
    _succeed(client, payment, event_id="evt-late-pay-2")
    db = SessionLocal()
    try:
        row = db.execute(select(Payment).where(
            Payment.payment_no == payment["payment_no"])).scalar_one()
        assert row.refunded_cents == row.amount_cents
        assert db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.refund_id.is_not(None))).scalar_one() >= 2
    finally:
        db.close()
