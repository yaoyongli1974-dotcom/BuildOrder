#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6.0 外部支付渠道 Sandbox 真实性验证。

没有外部沙箱凭证时只输出 NOT_VERIFIED，不得伪造 REAL PAYMENT 通过。
有凭证时执行真实 HTTP 下单 + 退款，并输出可追溯的渠道支付号/退款号。
完整本地状态机（验签、重放、乱序、并发）由 tests/test_v160_payment_sandbox.py
在本地 HTTP 渠道上验证；该脚本只负责证明「外部渠道可达且返回真实沙箱单号」。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
            stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""

from app.core.config import settings  # noqa: E402
from app.services.payment_adapters import (  # noqa: E402
    EXTERNAL_SANDBOX, get_provider, new_no,
)


def _write(path: str, payload: dict) -> None:
    if not path:
        return
    target = Path(path)
    if not target.is_absolute():
        target = ROOT / target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="外部支付 Sandbox 真实性验证")
    parser.add_argument("--json", default="", help="输出 JSON 证据路径")
    parser.add_argument("--amount-cents", type=int, default=100)
    args = parser.parse_args()

    report: dict = {
        "version": "1.6.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(),
        "provider": EXTERNAL_SANDBOX,
        "env_enabled": bool(settings.PAYMENT_EXTERNAL_SANDBOX_ENABLED),
        "base_url_configured": bool(settings.PAYMENT_EXTERNAL_SANDBOX_BASE_URL.strip()),
        "api_key_configured": bool(settings.PAYMENT_EXTERNAL_SANDBOX_API_KEY.strip()),
        "webhook_secret_configured": bool(
            (settings.PAYMENT_EXTERNAL_SANDBOX_WEBHOOK_SECRET
             or settings.PAYMENT_WEBHOOK_SECRET).strip()),
        "status": "NOT_VERIFIED",
        "reason": "",
    }

    if not report["env_enabled"] or not report["base_url_configured"] or not report["api_key_configured"]:
        report["reason"] = (
            "未配置 PAYMENT_EXTERNAL_SANDBOX_ENABLED/BASE_URL/API_KEY；"
            "REAL PAYMENT 不能判定通过。本地契约测试不能替代外部沙箱证据。"
        )
        _write(args.json, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("REAL_PAYMENT=NOT_VERIFIED")
        return 2

    payment_no = new_no("VERIFY-PAY-")
    order_no = new_no("VERIFY-ORDER-")
    refund_no = new_no("VERIFY-REFUND-")
    try:
        provider = get_provider(EXTERNAL_SANDBOX)
    except Exception as exc:  # noqa: BLE001 - 证据脚本必须输出原始错误
        report.update(status="FAIL", reason=f"渠道初始化失败：{exc}")
        _write(args.json, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("REAL_PAYMENT=FAIL")
        return 1

    try:
        intent = provider.create_payment(
            payment_no=payment_no, order_no=order_no, amount_cents=args.amount_cents,
            currency="CNY", idempotency_key=f"verify-{uuid.uuid4().hex}",
        )
        report["create_payment"] = {
            "payment_no": payment_no,
            "order_no": order_no,
            "provider_payment_no": intent.provider_payment_no,
            "checkout_keys": sorted(intent.checkout),
        }
        refund = provider.refund(
            payment_no=payment_no, refund_no=refund_no, amount_cents=args.amount_cents,
            reason="v1.6.0 external sandbox verification",
        )
        report["refund"] = {
            "refund_no": refund_no,
            "provider_refund_no": refund.provider_refund_no,
            "status": refund.status,
            "detail_keys": sorted(refund.detail),
        }
        if refund.status != "succeeded" or not refund.provider_refund_no:
            report.update(status="FAIL", reason=f"退款未成功或缺少渠道退款号：{refund.status}")
            _write(args.json, report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            print("REAL_PAYMENT=FAIL")
            return 1
        report.update(status="PASS", reason="外部沙箱真实 HTTP 下单与退款均返回渠道单号")
        _write(args.json, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("REAL_PAYMENT=PASS")
        return 0
    except TimeoutError as exc:
        report.update(status="NOT_VERIFIED", reason=f"外部渠道超时/结果未知：{exc}")
        _write(args.json, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("REAL_PAYMENT=NOT_VERIFIED")
        return 2
    except Exception as exc:  # noqa: BLE001
        report.update(status="FAIL", reason=f"外部渠道验证失败：{exc}")
        _write(args.json, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("REAL_PAYMENT=FAIL")
        return 1


if __name__ == "__main__":
    sys.exit(main())
