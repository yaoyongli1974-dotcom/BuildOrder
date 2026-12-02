"""v1.5.6 AI 计费、预算、价格快照与供应商可靠性（真实本地 HTTP，不使用供应商 Mock 假实现）。"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.ai_billing import AiBudget, AiCall
from app.models.user import User
from app.services import ai_billing_service as billing
from app.services.ai_model_adapters import (
    HttpModelProvider,
    ProviderCircuitOpen,
    ProviderRateLimited,
    ProviderRetryable,
    ProviderUnknown,
)

BASE = "/api/v1"
PASSWORD = "StrongPass123!"


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register(c, username):
    r = c.post(f"{BASE}/auth/register", json={
        "username": username, "email": f"{username}@example.com",
        "password": PASSWORD, "full_name": username})
    assert r.status_code == 201, r.text
    return r.json()


def _login(c, username):
    r = c.post(f"{BASE}/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _user_id(username: str) -> str:
    with SessionLocal() as db:
        return db.execute(select(User.id).where(User.username == username)).scalar_one()


class _Server:
    """可编排响应的本地 HTTP 供应商，用于真实网络故障注入。"""

    def __init__(self):
        self.responses: list[tuple[int, dict, bytes, float]] = []
        self.hits: list[float] = []
        self.headers_seen: list[dict[str, str]] = []
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                with outer.lock:
                    outer.hits.append(time.monotonic())
                    outer.headers_seen.append(
                        {str(k).lower(): str(v) for k, v in self.headers.items()})
                    status, headers, body, delay = (outer.responses.pop(0)
                                                    if outer.responses
                                                    else (500, {}, b"{}", 0.0))
                if delay:
                    time.sleep(delay)
                try:
                    self.send_response(status)
                    for key, value in headers.items():
                        self.send_header(key, value)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):  # 保持测试输出干净
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1/chat/completions"

    def push(self, status=200, body=None, headers=None, delay=0.0):
        raw = json.dumps(body or {}).encode("utf-8")
        with self.lock:
            self.responses.append((status, headers or {}, raw, delay))

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def upstream():
    server = _Server()
    yield server
    server.close()


def _success_body(field="project_name", value="测试工程"):
    content = json.dumps({"suggestions": [{
        "field": field, "value": value, "rationale": "来自项目档案",
        "source_type": "project_profile", "confidence": 0.9,
    }]}, ensure_ascii=False)
    return {
        "id": "req-upstream-1",
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
    }


def _provider(upstream, monkeypatch, *, timeout=1.0, attempts=3,
              threshold=5, reset=60.0, rate=120):
    monkeypatch.setenv("AI_MODEL_ENDPOINT", upstream.url)
    monkeypatch.setenv("AI_MODEL_TOKEN", "test-token")
    monkeypatch.setenv("AI_MODEL_NAME", "test-model")
    monkeypatch.setattr(settings, "AI_TIMEOUT_SECONDS", timeout)
    monkeypatch.setattr(settings, "AI_MODEL_MAX_ATTEMPTS", attempts)
    monkeypatch.setattr(settings, "AI_CIRCUIT_FAILURE_THRESHOLD", threshold)
    monkeypatch.setattr(settings, "AI_CIRCUIT_RESET_SECONDS", reset)
    monkeypatch.setattr(settings, "AI_RATE_LIMIT_PER_MINUTE", rate)
    monkeypatch.setattr(settings, "AI_RETRY_BASE_SECONDS", 0.01)
    monkeypatch.setattr(settings, "AI_RETRY_MAX_SECONDS", 0.05)
    return HttpModelProvider()


# ---------- 供应商可靠性：真实 HTTP 故障注入 ----------

def test_retry_on_429_honors_retry_after_and_uses_usage(upstream, monkeypatch):
    provider = _provider(upstream, monkeypatch, attempts=3)
    upstream.push(429, {"error": "slow down"}, {"Retry-After": "0"})
    upstream.push(200, _success_body())
    result = provider.call({"fields": ["project_name"]}, max_attempts=3)
    assert len(upstream.hits) == 2
    assert result.attempts == 2
    assert result.usage["total_tokens"] == 160
    assert result.provider_request_id == "req-upstream-1"
    assert result.suggestions[0]["field"] == "project_name"


def test_retry_reuses_idempotency_key(upstream, monkeypatch):
    provider = _provider(upstream, monkeypatch, attempts=3)
    upstream.push(503, {"error": "unavailable"})
    upstream.push(200, _success_body())
    provider.call({"fields": ["project_name"]}, max_attempts=3,
                  idempotency_key="req-idem-123")
    assert len(upstream.hits) == 2
    assert [h.get("idempotency-key") for h in upstream.headers_seen] == [
        "req-idem-123", "req-idem-123"]


def test_5xx_retry_is_bounded_and_counts_attempts(upstream, monkeypatch):
    provider = _provider(upstream, monkeypatch, attempts=3)
    for _ in range(3):
        upstream.push(503, {"error": "unavailable"})
    with pytest.raises(ProviderRetryable):
        provider.call({"fields": ["project_name"]}, max_attempts=3)
    assert len(upstream.hits) == 3


def test_read_timeout_is_unknown_and_not_retried(upstream, monkeypatch):
    provider = _provider(upstream, monkeypatch, timeout=0.1, attempts=3)
    upstream.push(200, _success_body(), delay=0.5)
    with pytest.raises(ProviderUnknown):
        provider.call({"fields": ["project_name"]}, max_attempts=3)
    assert len(upstream.hits) == 1


def test_circuit_opens_then_half_open_recovers(upstream, monkeypatch):
    provider = _provider(upstream, monkeypatch, attempts=1, threshold=2, reset=0.2)
    upstream.push(500, {})
    upstream.push(500, {})
    with pytest.raises(ProviderRetryable):
        provider.call({}, max_attempts=1)
    with pytest.raises(ProviderRetryable):
        provider.call({}, max_attempts=1)
    assert provider.reliability_state()["circuit"] == "open"
    with pytest.raises(ProviderCircuitOpen):
        provider.call({}, max_attempts=1)
    time.sleep(0.25)
    upstream.push(200, _success_body())
    result = provider.call({}, max_attempts=1)
    assert result.attempts == 1
    assert provider.reliability_state()["circuit"] == "closed"


def test_rate_limit_rejects_before_upstream_call(upstream, monkeypatch):
    provider = _provider(upstream, monkeypatch, rate=1)
    upstream.push(200, _success_body())
    provider.call({}, max_attempts=1)
    with pytest.raises(ProviderRateLimited):
        provider.call({}, max_attempts=1)
    assert len(upstream.hits) == 1


# ---------- 计费闭环：预算、价格快照、幂等、汇总 ----------

def _reserve(db, user, request_id, *, model="test-model", provider="http-model",
             context=None):
    return billing.reserve_call(
        db, user=user, organization_id=None, project_id="p1", document_id="d1",
        provider=provider, model=model, request_id=request_id,
        context=context or {"fields": ["project_name"]},
    )


def _settle(db, call):
    return billing.settle_success(db, call, usage={
        "prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500,
    }, result_summary={"suggestion_count": 1})


def test_budget_rejection_does_not_leak_reservation(client, monkeypatch):
    _register(client, "v156_budget")
    user_id = _user_id("v156_budget")
    monkeypatch.setattr(settings, "AI_USER_DAILY_BUDGET_MICROS", 1)
    with SessionLocal() as db:
        user = db.get(User, user_id)
        with pytest.raises(billing.AiBudgetExceeded) as exc:
            _reserve(db, user, "budget-1")
        assert exc.value.scope == "user"
        call = db.execute(select(AiCall).where(
            AiCall.request_id == "budget-1")).scalar_one()
        assert call.status == "failed" and call.billing_status == "released"
        assert call.billed_cost_micros == 0
        budgets = db.execute(select(AiBudget)).scalars().all()
        assert budgets and all(b.reserved_micros == 0 for b in budgets)


def test_price_change_does_not_rewrite_history(client, monkeypatch):
    _register(client, "v156_price")
    user_id = _user_id("v156_price")
    with SessionLocal() as db:
        user = db.get(User, user_id)
        first, _ = _reserve(db, user, "price-1")
        _settle(db, first)
        original = first.billed_cost_micros
        assert original == 1000 * 30000 // 1000 + 500 * 60000 // 1000
        time.sleep(0.01)
        billing.create_price_version(
            db, provider="http-model", model="test-model", version="v2",
            input_price_micros_per_1k=90000, output_price_micros_per_1k=180000,
            created_by=user_id,
        )
        second, _ = _reserve(db, user, "price-2")
        assert second.price_snapshot["version"] == "v2"
        _settle(db, second)
        assert second.billed_cost_micros == 1000 * 90000 // 1000 + 500 * 180000 // 1000
        db.refresh(first)
        assert first.billed_cost_micros == original
        assert first.price_snapshot["version"] == billing.DEFAULT_PRICE_VERSION


def test_duplicate_request_id_is_not_billed_twice(client):
    _register(client, "v156_dup")
    user_id = _user_id("v156_dup")
    with SessionLocal() as db:
        user = db.get(User, user_id)
        first, _ = _reserve(db, user, "dup-1")
        _settle(db, first)
        with pytest.raises(billing.AiRequestDuplicate) as exc:
            _reserve(db, user, "dup-1")
        assert exc.value.call.id == first.id
        count = db.execute(select(func.count(AiCall.id)).where(
            AiCall.request_id == "dup-1")).scalar_one()
        assert count == 1
        summary = billing.usage_summary(db, user_id=user_id)
        assert summary["total_calls"] == 1
        assert summary["total_cost_micros"] == first.billed_cost_micros


def test_settlement_is_idempotent(client):
    _register(client, "v156_settle_twice")
    user_id = _user_id("v156_settle_twice")
    with SessionLocal() as db:
        user = db.get(User, user_id)
        call, budgets = _reserve(db, user, "settle-twice")
        _settle(db, call)
        billed = call.billed_cost_micros
        used = sorted((b.scope_type, b.period, b.used_micros) for b in budgets)
        _settle(db, call)
        db.refresh(call)
        assert call.billed_cost_micros == billed
        assert call.billing_status == "settled"
        for budget in budgets:
            db.refresh(budget)
        assert sorted((b.scope_type, b.period, b.used_micros) for b in budgets) == used


def test_unknown_call_keeps_budget_reserved_until_verified(client):
    _register(client, "v156_unknown")
    user_id = _user_id("v156_unknown")
    with SessionLocal() as db:
        user = db.get(User, user_id)
        call, budgets = _reserve(db, user, "unknown-1")
        reserved = sum(b.reserved_micros for b in budgets)
        assert reserved > 0
        billing.mark_unknown(db, call, error_type="timeout")
        db.refresh(call)
        assert call.status == "unknown" and call.billing_status == "unknown"
        assert sum(b.reserved_micros for b in budgets) == reserved
        billing.release_call(db, call, status="failed", error_type="verified_failed")
        db.refresh(call)
        assert call.billing_status == "released"
        assert sum(b.reserved_micros for b in budgets) == 0


@pytest.mark.skipif(
    (__import__("os").environ.get("DATABASE_URL") or "").startswith("sqlite"),
    reason="需要 PostgreSQL 行锁验证并发预算",
)
def test_concurrent_budget_reservation_postgres(client, monkeypatch):
    _register(client, "v156_concurrent")
    user_id = _user_id("v156_concurrent")
    monkeypatch.setattr(settings, "AI_USER_DAILY_BUDGET_MICROS", 50_000)
    results: list[str] = []
    barrier = threading.Barrier(2)

    def worker(request_id: str):
        with SessionLocal() as db:
            user = db.get(User, user_id)
            barrier.wait(timeout=10)
            try:
                _reserve(db, user, request_id)
                results.append("ok")
            except billing.AiBudgetExceeded:
                db.rollback()
                results.append("budget")

    threads = [threading.Thread(target=worker, args=(f"concurrent-{i}",)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["budget", "ok"]
    with SessionLocal() as db:
        calls = db.execute(select(AiCall).where(
            AiCall.request_id.like("concurrent-%"))).scalars().all()
        assert len(calls) == 2
        assert sum(1 for c in calls if c.billing_status == "reserved") == 1
        assert sum(1 for c in calls if c.billing_status == "released") == 1
