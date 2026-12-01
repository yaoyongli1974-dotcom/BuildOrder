"""告警外发单元测试。"""
from __future__ import annotations

import httpx

from app.services import alert_notifier


class _Resp:
    def __init__(self, status_code: int):
        self.status_code = status_code


def test_build_payload_filters_ok():
    payload = alert_notifier.build_payload([
        {"code": "OK", "severity": "info", "message": "未发现活跃告警"},
        {"code": "ATTACHMENT_MISSING", "severity": "critical", "message": "1 个附件缺失"},
    ])
    assert [a["code"] for a in payload["alerts"]] == ["ATTACHMENT_MISSING"]
    assert "ATTACHMENT_MISSING" in payload["text"]


def test_deliver_skips_without_active_alerts(monkeypatch):
    called = []
    monkeypatch.setattr(alert_notifier.httpx, "post", lambda *a, **k: called.append(a) or _Resp(200))
    result = alert_notifier.deliver([{"code": "OK"}], url="http://127.0.0.1:9/hook")
    assert result["sent"] is False
    assert result["reason"] == "no_active_alerts"
    assert called == []


def test_deliver_requires_url(monkeypatch):
    monkeypatch.setattr(alert_notifier.settings, "ALERT_WEBHOOK_URL", "")
    result = alert_notifier.deliver([{"code": "STORAGE_UNAVAILABLE"}])
    assert result == {"sent": False, "reason": "ALERT_WEBHOOK_URL not configured"}


def test_deliver_posts_and_reports_status(monkeypatch):
    seen = {}

    def fake_post(url, json=None, timeout=None):
        seen.update(url=url, json=json)
        return _Resp(204)

    monkeypatch.setattr(alert_notifier.httpx, "post", fake_post)
    result = alert_notifier.deliver(
        [{"code": "HTTP_ERROR_RATE", "severity": "critical", "message": "5xx 超阈值"}],
        url="http://hook.local/alerts")
    assert result == {"sent": True, "status_code": 204}
    assert seen["url"] == "http://hook.local/alerts"
    assert seen["json"]["alerts"][0]["code"] == "HTTP_ERROR_RATE"


def test_deliver_swallows_network_error(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(alert_notifier.httpx, "post", boom)
    result = alert_notifier.deliver([{"code": "STORAGE_UNAVAILABLE"}], url="http://127.0.0.1:9/hook")
    assert result["sent"] is False
    assert "refused" in result["reason"]


def test_deliver_reports_non_2xx(monkeypatch):
    monkeypatch.setattr(alert_notifier.httpx, "post", lambda *a, **k: _Resp(500))
    result = alert_notifier.deliver([{"code": "STORAGE_UNAVAILABLE"}], url="http://hook.local/alerts")
    assert result == {"sent": False, "status_code": 500}
