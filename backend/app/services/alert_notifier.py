"""告警外发：把 evaluate_alerts 的结果推送到外部通知渠道。

生产部署通过 cron 每 5 分钟执行一次：

    cd backend && PYTHONPATH=. .venv/bin/python scripts/notify_alerts.py

未配置 ALERT_WEBHOOK_URL 时只打印告警，不发起网络请求，退出码 0。
仅发送非 OK 告警，避免空告警刷屏。
"""
from __future__ import annotations

import json
import logging

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services import alert_service

logger = logging.getLogger(__name__)


def active_alerts(alerts: list[dict]) -> list[dict]:
    return [a for a in alerts if a.get("code") != "OK"]


def build_payload(alerts: list[dict]) -> dict:
    active = active_alerts(alerts)
    return {
        "service": "buildorder",
        "environment": settings.ENVIRONMENT,
        "alerts": active,
        "text": "筑序告警：" + "；".join(
            f"[{a.get('severity', 'warning')}] {a.get('code')} {a.get('message')}" for a in active),
    }


def deliver(alerts: list[dict], url: str | None = None, timeout: float = 10.0) -> dict:
    """发送告警。返回 {sent: bool, status_code, reason}。"""
    payload = build_payload(alerts)
    target = url if url is not None else settings.ALERT_WEBHOOK_URL
    if not payload["alerts"]:
        return {"sent": False, "reason": "no_active_alerts"}
    if not target:
        return {"sent": False, "reason": "ALERT_WEBHOOK_URL not configured"}
    try:
        response = httpx.post(target, json=payload, timeout=timeout)
        ok = 200 <= response.status_code < 300
        if not ok:
            logger.warning("alert webhook returned %s", response.status_code)
        return {"sent": ok, "status_code": response.status_code}
    except httpx.HTTPError as exc:
        logger.error("alert webhook delivery failed: %s", exc)
        return {"sent": False, "reason": str(exc)}


def notify_once(db: Session, url: str | None = None) -> dict:
    alerts = alert_service.evaluate_alerts(db)
    result = deliver(alerts, url=url)
    result["alerts"] = alerts
    return result


def main() -> int:
    from app.core.database import SessionLocal

    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as db:
        result = notify_once(db)
    print(json.dumps(result, ensure_ascii=False))
    active = active_alerts(result["alerts"])
    if active and not result.get("sent"):
        # 有真实告警但通知未送出：非零退出，便于 cron/监控发现通知链路故障。
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
