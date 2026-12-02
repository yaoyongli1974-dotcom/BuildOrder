"""v1.6.0 外部支付沙箱适配器契约测试。

使用本机真实 HTTP 服务模拟渠道沙箱，验证：下单、退款、带时间戳 HMAC 验签、
重放拒绝、回调金额不一致拒绝、事件幂等。该测试不产生任何真实资金交易。
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core.config import settings
from app.services.payment_adapters import EXTERNAL_SANDBOX, ExternalSandboxProvider

PASSWORD = "StrongPass123!"
BASE = "/api/v1"


class _Handler(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        type(self).requests.append({
            "path": self.path, "body": json.loads(body or b"{}"),
            "idempotency": self.headers.get("Idempotency-Key"),
            "authorization": self.headers.get("Authorization"),
        })
        if self.path == "/payments":
            payload = {"id": "ext_pay_001", "checkout_url": "https://sandbox.example/pay/1",
                       "status": "requires_payment", "internal_secret": "must-not-leak",
                       "customer": {"email": "hidden@example.com"}}
            status = 201
        elif self.path == "/refunds":
            payload = {"id": "ext_refund_001", "status": "succeeded"}
            status = 200
        else:
            payload = {"error": "not found"}
            status = 404
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_args):
        return


@pytest.fixture
def sandbox(monkeypatch):
    _Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(settings, "PAYMENT_EXTERNAL_SANDBOX_ENABLED", True)
    monkeypatch.setattr(settings, "PAYMENT_EXTERNAL_SANDBOX_BASE_URL", base)
    monkeypatch.setattr(settings, "PAYMENT_EXTERNAL_SANDBOX_API_KEY", "test-api-key")
    monkeypatch.setattr(settings, "PAYMENT_EXTERNAL_SANDBOX_WEBHOOK_SECRET", "w" * 32)
    yield base
    server.shutdown()
    server.server_close()


def test_external_sandbox_create_payment_and_refund(sandbox):
    provider = ExternalSandboxProvider()
    intent = provider.create_payment(payment_no="pay-1", order_no="order-1",
                                     amount_cents=9900, currency="CNY",
                                     idempotency_key="idem-1")
    assert intent.provider == EXTERNAL_SANDBOX
    assert intent.provider_payment_no == "ext_pay_001"
    assert intent.checkout["checkout_url"].startswith("https://sandbox.example")
    assert set(intent.checkout) <= {"checkout_url", "url", "expires_at", "status",
                                    "provider", "mode"}
    assert "internal_secret" not in intent.checkout
    created = _Handler.requests[0]
    assert created["path"] == "/payments"
    assert created["body"]["amount_cents"] == 9900
    assert created["idempotency"] == "idem-1"
    assert created["authorization"] == "Bearer test-api-key"

    result = provider.refund(payment_no="pay-1", refund_no="refund-1",
                             amount_cents=1000, reason="test")
    assert result.status == "succeeded"
    assert result.provider_refund_no == "ext_refund_001"
    assert _Handler.requests[1]["body"]["refund_no"] == "refund-1"


def test_external_sandbox_timestamp_signature_and_replay_rejection(sandbox):
    provider = ExternalSandboxProvider()
    body = b'{"id":"evt-1","type":"payment.succeeded"}'
    fresh_ts, signature = provider.sign_with_timestamp(body)
    assert provider.verify_signature(body, {
        "X-Payment-Timestamp": fresh_ts, "X-Payment-Signature": signature})
    stale_ts, stale_sig = provider.sign_with_timestamp(
        body, timestamp=int(time.time()) - settings.PAYMENT_WEBHOOK_TOLERANCE_SECONDS - 5)
    assert not provider.verify_signature(body, {
        "X-Payment-Timestamp": stale_ts, "X-Payment-Signature": stale_sig})
    assert not provider.verify_signature(body + b" ", {
        "X-Payment-Timestamp": fresh_ts, "X-Payment-Signature": signature})
    assert not provider.verify_signature(body, {"X-Payment-Signature": signature})


def test_external_sandbox_refund_unknown_on_bad_status(sandbox, monkeypatch):
    provider = ExternalSandboxProvider()
    original_post = provider._post

    def bad_post(path, payload, idempotency_key):
        return 200, {"id": "x", "status": "mystery"}

    monkeypatch.setattr(provider, "_post", bad_post)
    with pytest.raises(TimeoutError):
        provider.refund(payment_no="pay-1", refund_no="refund-1",
                        amount_cents=100, reason="test")
    monkeypatch.setattr(provider, "_post", original_post)


def _register(client, username):
    r = client.post(f"{BASE}/auth/register", json={
        "email": f"{username}@example.com", "username": username,
        "password": PASSWORD, "full_name": username})
    assert r.status_code == 201, r.text
    return r.json()


def _login(client, username):
    r = client.post(f"{BASE}/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _webhook_external(client, provider, payload, timestamp=None):
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    ts, signature = provider.sign_with_timestamp(body, timestamp=timestamp)
    return client.post(f"{BASE}/commerce/webhooks/{EXTERNAL_SANDBOX}", content=body,
                       headers={"Content-Type": "application/json",
                                "X-Payment-Timestamp": ts,
                                "X-Payment-Signature": signature})


def test_external_sandbox_end_to_end_webhook_idempotent_and_replay_rejected(client, sandbox):
    _register(client, "admin")
    _register(client, "buyer")
    token = _login(client, "buyer")
    order = client.post(f"{BASE}/commerce/orders", json={
        "plan_code": "pro", "provider": EXTERNAL_SANDBOX}, headers=_auth(token))
    assert order.status_code == 201, order.text
    order_no = order.json()["order_no"]
    payment = client.post(f"{BASE}/commerce/orders/{order_no}/payments", json={
        "provider": EXTERNAL_SANDBOX}, headers=_auth(token))
    assert payment.status_code == 201, payment.text
    payment_no = payment.json()["payment_no"]
    amount = payment.json()["amount_cents"]
    provider = ExternalSandboxProvider()

    payload = {"id": "evt-ext-1", "type": "payment.succeeded", "payment_no": payment_no,
               "amount_cents": amount, "currency": "CNY"}
    first = _webhook_external(client, provider, payload)
    assert first.status_code == 200, first.text
    replay = _webhook_external(client, provider, payload)
    assert replay.status_code == 200, replay.text
    assert replay.json().get("duplicate") in (True, "true") or replay.json().get("status") in {
        "processed", "ignored"}

    stale = _webhook_external(
        client, provider, {**payload, "id": "evt-ext-stale"},
        timestamp=int(time.time()) - settings.PAYMENT_WEBHOOK_TOLERANCE_SECONDS - 10)
    assert stale.status_code in (400, 401, 403), stale.text

    # 金额不一致的回调不得开通权益
    mismatch = _webhook_external(client, provider, {
        **payload, "id": "evt-ext-amount", "amount_cents": amount + 1})
    assert mismatch.status_code in (400, 409), mismatch.text
