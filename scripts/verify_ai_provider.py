#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6.0 真实 AI 供应商计费验证。

- 配置 AI_MODEL_ENDPOINT / AI_MODEL_TOKEN / AI_MODEL_NAME 后执行一次真实调用；
- 记录 provider request id、usage、平台按价格快照重算的成本；
- 可选 --invoice-json 传入供应商账单（request_id/input_tokens/output_tokens/
  total_tokens/cost_micros/currency），做逐项对比；
- 无真实 Key 时只输出 NOT_VERIFIED，绝不伪造通过。

用法：
    AI_MODEL_ENDPOINT=https://api.example.com/v1/chat/completions \
    AI_MODEL_TOKEN=sk-... AI_MODEL_NAME=gpt-4o-mini \
    python scripts/verify_ai_provider.py --out docs/evidence/v1.6.0/ai_provider.json

    python scripts/verify_ai_provider.py --dry-run --out ...   # 仅检查配置
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
            stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def _write(path: str, report: dict) -> None:
    if not path:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    target = Path(path)
    if not target.is_absolute():
        target = ROOT / target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"AI_VERIFY_REPORT {target}")


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def main() -> int:
    parser = argparse.ArgumentParser(description="筑序 v1.6.0 真实 AI 供应商验证")
    parser.add_argument("--out", default="")
    parser.add_argument("--invoice-json", default="")
    parser.add_argument("--input-price-micros-per-1k", type=int, default=0)
    parser.add_argument("--output-price-micros-per-1k", type=int, default=0)
    parser.add_argument("--tolerance-micros", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    endpoint = (os.getenv("AI_MODEL_ENDPOINT") or "").strip()
    token = (os.getenv("AI_MODEL_TOKEN") or "").strip()
    model = (os.getenv("AI_MODEL_NAME") or "gpt-4o-mini").strip()
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(),
        "provider_endpoint_host": endpoint.split("/")[2] if "://" in endpoint else "",
        "model": model,
        "status": "NOT_VERIFIED",
        "checks": {},
        "evidence": {"token_present": bool(token), "endpoint_present": bool(endpoint)},
    }
    if not endpoint or not token:
        report["reason"] = "缺少真实 AI_MODEL_ENDPOINT 或 AI_MODEL_TOKEN，仅完成适配准备"
        _write(args.out, report)
        return 2
    if args.dry_run:
        report["reason"] = "dry-run：未发起真实调用"
        _write(args.out, report)
        return 2

    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    try:
        from app.core.config import settings
        from app.services.ai_billing_service import calculate_cost_micros
        from app.services.ai_model_adapters import HttpModelProvider

        provider = HttpModelProvider()
        context = {
            "project": {"name": "v1.6.0 计费验证", "engineering_type": "房屋建筑"},
            "document": {"title": "计费验证资料"},
            "fields": [{"field": "test_field", "label": "验证字段"}],
            "clauses": [],
        }
        result = provider.call(
            context, max_attempts=1, idempotency_key=f"v160-verify-{os.getpid()}-{int(datetime.now().timestamp())}")
        usage = result.usage or {}
        input_tokens = _int(usage.get("prompt_tokens") or usage.get("input_tokens"))
        output_tokens = _int(usage.get("completion_tokens") or usage.get("output_tokens"))
        total_tokens = _int(usage.get("total_tokens") or (input_tokens + output_tokens))
        input_price = args.input_price_micros_per_1k or settings.AI_DEFAULT_INPUT_PRICE_MICROS_PER_1K
        output_price = args.output_price_micros_per_1k or settings.AI_DEFAULT_OUTPUT_PRICE_MICROS_PER_1K
        computed = (calculate_cost_micros(input_tokens, input_price)
                    + calculate_cost_micros(output_tokens, output_price))
        report["request_id"] = result.provider_request_id or ""
        report["usage"] = usage
        report["tokens"] = {"input": input_tokens, "output": output_tokens, "total": total_tokens}
        report["price"] = {
            "input_micros_per_1k": input_price,
            "output_micros_per_1k": output_price,
            "currency": "CNY",
            "currency_source": "platform_default",
        }
        report["computed_cost_micros"] = computed
        report["checks"]["usage_present"] = total_tokens > 0
        report["checks"]["request_id_present"] = bool(result.provider_request_id)
        report["checks"]["token_sum_consistent"] = (
            total_tokens == input_tokens + output_tokens if total_tokens else False)
        if not args.invoice_json:
            report["status"] = "PARTIAL" if total_tokens > 0 else "FAIL"
            report["reason"] = "真实调用成功并记录 usage；未提供供应商账单，账单一致性 NOT VERIFIED"
            _write(args.out, report)
            return 1 if report["status"] == "FAIL" else 0

        invoice_path = Path(args.invoice_json)
        if not invoice_path.is_absolute():
            invoice_path = ROOT / invoice_path
        invoice = json.loads(invoice_path.read_text(encoding="utf-8"))
        report["invoice"] = invoice
        inv_request = str(invoice.get("request_id") or "")
        inv_tokens = {
            "input": _int(invoice.get("input_tokens")),
            "output": _int(invoice.get("output_tokens")),
            "total": _int(invoice.get("total_tokens")),
        }
        inv_cost = _int(invoice.get("cost_micros"))
        report["checks"]["invoice_request_id_match"] = (
            bool(inv_request) and inv_request == report["request_id"])
        report["checks"]["invoice_tokens_match"] = (
            inv_tokens["input"] == input_tokens and inv_tokens["output"] == output_tokens
            and (inv_tokens["total"] in (0, total_tokens)))
        deviation = computed - inv_cost
        report["invoice_cost_micros"] = inv_cost
        report["cost_deviation_micros"] = deviation
        report["checks"]["invoice_cost_within_tolerance"] = abs(deviation) <= args.tolerance_micros
        if all(report["checks"].values()):
            report["status"] = "VERIFIED"
            report["reason"] = "真实调用、请求 ID、Token 与供应商账单一致"
            _write(args.out, report)
            return 0
        report["status"] = "FAIL"
        report["reason"] = "真实调用与供应商账单存在差异，需人工复核"
        _write(args.out, report)
        return 1
    except Exception as exc:  # 真实调用失败必须显式失败，不能输出 PASS
        report["status"] = "FAIL"
        report["reason"] = f"真实调用失败：{type(exc).__name__}: {exc}"
        _write(args.out, report)
        return 1


if __name__ == "__main__":
    sys.exit(main())
