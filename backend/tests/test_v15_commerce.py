"""v1.5 商业交易真实测试：订单、验签回调、幂等、退款、并发、跨租户。"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.base import utcnow
from app.core.database import SessionLocal
from app.models.commerce import CommerceLedger, Order, Payment, PaymentWebhookEvent, Refund
from app.models.product import Subscription, SubscriptionEvent
from app.models.user import User
from app.services import commerce_service
from app.services.payment_adapters import get_provider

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


def _webhook(c, provider, payload, *, sign=True):
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    headers = {"Content-Type": "application/json"}
    if sign:
        headers["X-Payment-Signature"] = get_provider(provider).sign(body)
    return c.post(f"{BASE}/commerce/webhooks/{provider}", content=body, headers=headers)


def _payload(payment_no, amount, *, event_id="evt-1", kind="payment.succeeded", **extra):
    return {"id": event_id, "type": kind, "payment_no": payment_no,
            "amount_cents": amount, "currency": "CNY", **extra}


def _order(c, token, *, plan="pro", key=None, provider="sandbox", qty=1):
    payload = {"plan_code": plan, "quantity": qty, "provider": provider}
    if key:
        payload["idempotency_key"] = key
    r = c.post(f"{BASE}/commerce/orders", json=payload, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _pay(c, token, order_no, *, key=None):
    payload = {"provider": "sandbox"}
    if key:
        payload["idempotency_key"] = key
    r = c.post(f"{BASE}/commerce/orders/{order_no}/payments", json=payload, headers=_auth(token))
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


# ---------- 订单 ----------

def test_order_integer_amount_snapshot_and_idempotency(client):
    admin, bob = _users(client)
    order = _order(client, bob, plan="pro", key="idem-order-1", qty=2)
    assert order["total_cents"] == 9900 * 2  # 整数分，无浮点
    assert order["status"] == "pending"
    again = _order(client, bob, plan="pro", key="idem-order-1", qty=2)
    assert again["id"] == order["id"]
    detail = client.get(f"{BASE}/commerce/orders/{order['order_no']}", headers=_auth(bob))
    assert detail.status_code == 200
    with SessionLocal() as db:
        items = db.execute(select(CommerceLedger).where(
            CommerceLedger.order_id == order["id"])).scalars().all()
        rows = db.execute(select(Order).where(Order.id == order["id"])).scalar_one()
        assert len(items) == 1
        assert rows.total_cents == rows.subtotal_cents == 19800


def test_other_tenant_cannot_read_or_pay_order(client):
    _register(client, "admin")
    _register(client, "bob")
    _register(client, "carol")
    bob, carol = _login(client, "bob"), _login(client, "carol")
    order = _order(client, bob)
    r = client.get(f"{BASE}/commerce/orders/{order['order_no']}", headers=_auth(carol))
    assert r.status_code == 403, r.text
    r = client.post(f"{BASE}/commerce/orders/{order['order_no']}/payments",
                    json={}, headers=_auth(carol))
    assert r.status_code == 403, r.text


def test_cancel_and_expire_order(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    r = client.post(f"{BASE}/commerce/orders/{order['order_no']}/cancel", headers=_auth(bob))
    assert r.status_code == 200 and r.json()["status"] == "canceled"
    r = client.post(f"{BASE}/commerce/orders/{order['order_no']}/payments",
                    json={}, headers=_auth(bob))
    assert r.status_code == 409
    order2 = _order(client, bob)
    with SessionLocal() as db:
        row = db.get(Order, order2["id"])
        row.expires_at = utcnow() - timedelta(minutes=1)
        db.add(row)
        db.commit()
    r = client.post(f"{BASE}/commerce/admin/tasks/run", headers=_auth(admin))
    assert r.status_code == 200 and r.json()["orders_expired"] >= 1


# ---------- 验签与回调 ----------

def test_unsigned_or_bad_signature_never_activates_entitlement(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    bad = _webhook(client, "sandbox",
                   _payload(payment["payment_no"], payment["amount_cents"]), sign=False)
    assert bad.status_code == 401, bad.text
    with SessionLocal() as db:
        row = db.get(Payment, payment["id"])
        assert row.status == "pending"
        assert db.execute(select(func.count(Subscription.id))).scalar_one() == 0
    good = _webhook(client, "sandbox",
                    _payload(payment["payment_no"], payment["amount_cents"]),
                    sign=False)
    assert good.status_code == 401
    status = client.get(f"{BASE}/billing/entitlements", headers=_auth(bob)).json()
    assert status["plan_code"] == "free"


def test_verified_webhook_activates_subscription_once(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    result = _succeed(client, payment, event_id="evt-pay-1")
    assert result["status"] == "processed"
    entitle = client.get(f"{BASE}/billing/entitlements", headers=_auth(bob)).json()
    assert entitle["plan_code"] == "pro" and entitle["features"]["ai_suggestions"] is True
    again = _succeed(client, payment, event_id="evt-pay-1")
    assert again["status"] == "ignored"
    new_id = _succeed(client, payment, event_id="evt-pay-2")
    assert new_id["status"] == "processed"
    with SessionLocal() as db:
        assert db.execute(select(func.count(Subscription.id))).scalar_one() == 1
        events = db.execute(select(SubscriptionEvent).where(
            SubscriptionEvent.event == "payment_activated")).scalars().all()
        assert len(events) == 1  # 重复成功回调不重复延长
        assert db.execute(select(func.count(PaymentWebhookEvent.id)).where(
            PaymentWebhookEvent.status == "processed")).scalar_one() == 2
        assert db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.entry_type == "payment_succeeded")).scalar_one() == 1


def test_order_payment_and_refund_history_scoped(client):
    admin, bob = _users(client)
    _register(client, "carol")
    carol = _login(client, "carol")
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    _succeed(client, payment, event_id="evt-history-1")
    r = client.get(f"{BASE}/commerce/orders/{order['order_no']}/payments", headers=_auth(bob))
    assert r.status_code == 200, r.text
    assert [p["payment_no"] for p in r.json()] == [payment["payment_no"]]
    assert r.json()[0]["status"] == "succeeded"
    refund = client.post(f"{BASE}/commerce/payments/{payment['payment_no']}/refunds",
                         json={"amount_cents": 100, "reason": "部分退款"}, headers=_auth(bob))
    assert refund.status_code == 201, refund.text
    r = client.get(f"{BASE}/commerce/payments/{payment['payment_no']}/refunds", headers=_auth(bob))
    assert r.status_code == 200 and len(r.json()) == 1
    assert r.json()[0]["status"] == "succeeded"
    for path in (f"/commerce/orders/{order['order_no']}/payments",
                 f"/commerce/payments/{payment['payment_no']}/refunds"):
        assert client.get(f"{BASE}{path}", headers=_auth(carol)).status_code == 403


def test_webhook_amount_mismatch_rejected(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    r = _webhook(client, "sandbox", _payload(
        payment["payment_no"], 1, event_id="evt-mismatch"))
    assert r.status_code == 409, r.text
    with SessionLocal() as db:
        assert db.get(Payment, payment["id"]).status == "pending"
        ev = db.execute(select(PaymentWebhookEvent).where(
            PaymentWebhookEvent.event_id == "evt-mismatch")).scalar_one()
        assert ev.status == "failed"


def test_webhook_payload_structure_rejected(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    r = _webhook(client, "sandbox", {"id": "bad", "type": "payment.succeeded",
                                     "payment_no": payment["payment_no"],
                                     "amount_cents": 1.5})
    assert r.status_code == 400, r.text


# ---------- 退款 ----------

def test_refund_state_machine_idempotency_and_subscription_cancel(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    _succeed(client, payment, event_id="evt-refund-src")
    r = client.post(f"{BASE}/commerce/payments/{payment['payment_no']}/refunds",
                    json={"amount_cents": 9900 + 1, "reason": "超额"}, headers=_auth(bob))
    assert r.status_code == 409, r.text
    body = {"amount_cents": 9900, "reason": "用户取消", "idempotency_key": "refund-idem-1"}
    first = client.post(f"{BASE}/commerce/payments/{payment['payment_no']}/refunds",
                        json=body, headers=_auth(bob))
    assert first.status_code == 201, first.text
    second = client.post(f"{BASE}/commerce/payments/{payment['payment_no']}/refunds",
                         json=body, headers=_auth(bob))
    assert second.json()["id"] == first.json()["id"]
    detail = client.get(f"{BASE}/commerce/refunds/{first.json()['refund_no']}",
                        headers=_auth(bob)).json()
    assert detail["status"] == "succeeded"
    pay = client.get(f"{BASE}/commerce/payments/{payment['payment_no']}",
                     headers=_auth(bob)).json()
    assert pay["status"] == "refunded" and pay["refunded_cents"] == 9900
    ent = client.get(f"{BASE}/billing/entitlements", headers=_auth(bob)).json()
    assert ent["plan_code"] == "free"
    with SessionLocal() as db:
        assert db.execute(select(func.count(Refund.id))).scalar_one() == 1
        assert db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.entry_type == "refund_succeeded")).scalar_one() == 1


def test_refund_webhook_is_idempotent_with_synchronous_sandbox(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    _succeed(client, payment, event_id="evt-rweb")
    refund = client.post(f"{BASE}/commerce/payments/{payment['payment_no']}/refunds",
                         json={"amount_cents": 9900, "reason": "沙箱退款"},
                         headers=_auth(bob)).json()
    with SessionLocal() as db:
        row = db.get(Refund, refund["id"])
        provider_no = row.provider_refund_no
    r = _webhook(client, "sandbox", _payload(
        payment["payment_no"], 9900, event_id="evt-refund-webhook",
        kind="refund.succeeded", refund_no=provider_no))
    assert r.status_code == 200 and r.json()["status"] == "processed"
    with SessionLocal() as db:
        assert db.execute(select(func.count(CommerceLedger.id)).where(
            CommerceLedger.entry_type == "refund_succeeded")).scalar_one() == 1


# ---------- 订阅与对账 ----------

def test_pause_resume_and_expiry_change_effective_plan(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    _succeed(client, payment, event_id="evt-pause")
    r = client.post(f"{BASE}/commerce/subscriptions/pause", headers=_auth(bob))
    assert r.status_code == 200 and r.json() == "paused"
    ent = client.get(f"{BASE}/billing/entitlements", headers=_auth(bob)).json()
    assert ent["plan_code"] == "free"
    r = client.post(f"{BASE}/commerce/subscriptions/resume", headers=_auth(bob))
    assert r.status_code == 200 and r.json() == "active"
    with SessionLocal() as db:
        sub = db.execute(select(Subscription)).scalar_one()
        sub.period_end = utcnow() - timedelta(seconds=1)
        db.add(sub)
        db.commit()
    r = client.post(f"{BASE}/commerce/admin/tasks/run", headers=_auth(admin))
    assert r.status_code == 200 and r.json()["subscriptions_expired"] >= 1
    ent = client.get(f"{BASE}/billing/entitlements", headers=_auth(bob)).json()
    assert ent["plan_code"] == "free"


def test_reconciliation_and_ledger_admin_only(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    _succeed(client, payment, event_id="evt-recon")
    r = client.get(f"{BASE}/commerce/admin/reconciliation", headers=_auth(bob))
    assert r.status_code == 403
    r = client.get(f"{BASE}/commerce/admin/reconciliation", headers=_auth(admin))
    assert r.status_code == 200 and r.json()["consistent"] is True
    assert r.json()["paid_cents"] == 9900
    r = client.get(f"{BASE}/commerce/admin/ledger", headers=_auth(admin))
    assert r.status_code == 200 and len(r.json()) >= 4


@pytest.mark.skipif(
    __import__("app.core.config", fromlist=["settings"]).settings.DATABASE_URL.startswith("sqlite"),
    reason="SQLite 无真实行锁；并发订单幂等在 PostgreSQL CI Job 中验证",
)
def test_concurrent_order_idempotency_postgres(client):
    _register(client, "bob")
    with SessionLocal() as db:
        user = db.execute(select(User).where(User.username == "bob")).scalar_one()
        user_id = user.id

    def create(_):
        with SessionLocal() as session:
            u = session.get(User, user_id)
            return commerce_service.create_order(
                session, u, plan_code="pro", idempotency_key="concurrent-order-key").id

    with ThreadPoolExecutor(max_workers=5) as pool:
        ids = list(pool.map(create, range(5)))
    assert len(set(ids)) == 1


@pytest.mark.skipif(
    __import__("app.core.config", fromlist=["settings"]).settings.DATABASE_URL.startswith("sqlite"),
    reason="SQLite 无真实行锁；并发回调幂等在 PostgreSQL CI Job 中验证",
)
def test_concurrent_webhook_idempotency_postgres(client):
    admin, bob = _users(client)
    order = _order(client, bob)
    payment = _pay(client, bob, order["order_no"])
    body = json.dumps(_payload(payment["payment_no"], payment["amount_cents"],
                               event_id="evt-concurrent"), separators=(",", ":")).encode()
    sig = get_provider("sandbox").sign(body)

    def hook(_):
        with SessionLocal() as db:
            return commerce_service.handle_webhook(
                db, provider_name="sandbox", raw_body=body,
                headers={"x-payment-signature": sig})["status"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(hook, range(5)))
    assert results.count("processed") == 1
    assert results.count("ignored") == 4
    with SessionLocal() as db:
        assert db.execute(select(func.count(Subscription.id))).scalar_one() == 1
