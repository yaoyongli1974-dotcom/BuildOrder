"""v1.6.0 独立账务审计：只读核验交易、退款、流水、订阅与 AI 成本。

该模块不依赖 commerce_service 的自动对账结果，直接从账本表重新计算，
避免「自动修复逻辑掩盖差异」。任何 P0 差异都必须阻断生产准入。
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ai_billing import AiBudget, AiCall, ReconciliationFinding
from app.models.commerce import CommerceLedger, Order, OrderItem, Payment, Refund
from app.models.product import Subscription


@dataclass
class Finding:
    severity: str
    code: str
    message: str
    entity_type: str = ""
    entity_id: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity, "code": self.code, "message": self.message,
            "entity_type": self.entity_type, "entity_id": self.entity_id,
            "evidence": self.evidence,
        }


def _cost(tokens: int, price_per_1k: int) -> int:
    # 必须与 ai_billing_service.calculate_cost_micros 完全一致（整数向下取整）。
    if tokens <= 0 or price_per_1k <= 0:
        return 0
    return (int(tokens) * int(price_per_1k)) // 1000


def _add(findings: list[Finding], severity: str, code: str, message: str,
         entity_type: str = "", entity_id: str = "", **evidence: Any) -> None:
    findings.append(Finding(severity, code, message, entity_type, entity_id, evidence))


def run_financial_audit(db: Session) -> dict[str, Any]:
    """执行只读审计并返回可序列化报告；不修改任何业务数据。"""
    findings: list[Finding] = []
    orders = db.execute(select(Order)).scalars().all()
    items = db.execute(select(OrderItem)).scalars().all()
    payments = db.execute(select(Payment)).scalars().all()
    refunds = db.execute(select(Refund)).scalars().all()
    ledger = db.execute(select(CommerceLedger)).scalars().all()
    calls = db.execute(select(AiCall)).scalars().all()
    budgets = db.execute(select(AiBudget)).scalars().all()
    subscriptions = db.execute(select(Subscription)).scalars().all()
    open_findings = db.execute(select(ReconciliationFinding).where(
        ReconciliationFinding.status == "open")).scalars().all()

    order_by_id = {o.id: o for o in orders}
    payment_by_id = {p.id: p for p in payments}
    refund_by_id = {r.id: r for r in refunds}
    items_by_order: dict[str, list[OrderItem]] = defaultdict(list)
    for item in items:
        items_by_order[item.order_id].append(item)
    refunds_by_payment: dict[str, list[Refund]] = defaultdict(list)
    refunds_by_id = refund_by_id
    for refund in refunds:
        refunds_by_payment[refund.payment_id].append(refund)
    ledger_by_key: dict[str, list[CommerceLedger]] = defaultdict(list)
    for entry in ledger:
        if entry.idempotency_key:
            ledger_by_key[entry.idempotency_key].append(entry)
    sub_by_org = {s.organization_id: s for s in subscriptions if s.organization_id}
    sub_by_user = {s.user_id: s for s in subscriptions if s.user_id}

    # 订单金额与明细
    for order in orders:
        if int(order.total_cents) != int(order.subtotal_cents) - int(order.discount_cents):
            _add(findings, "P0", "ORDER_TOTAL_MISMATCH",
                 "订单总额不等于小计减折扣", "order", order.order_no,
                 total=order.total_cents, subtotal=order.subtotal_cents,
                 discount=order.discount_cents)
        if int(order.total_cents) < 0 or int(order.subtotal_cents) < 0:
            _add(findings, "P0", "ORDER_NEGATIVE_AMOUNT", "订单金额为负",
                 "order", order.order_no)
        item_sum = sum(int(i.amount_cents) for i in items_by_order.get(order.id, []))
        if items_by_order.get(order.id) and item_sum != int(order.subtotal_cents):
            _add(findings, "P0", "ORDER_ITEM_SUM_MISMATCH",
                 "订单明细金额合计与订单小计不一致", "order", order.order_no,
                 item_sum=item_sum, subtotal=order.subtotal_cents)
        if order.status == "paid" and order.paid_at is None:
            _add(findings, "P1", "ORDER_PAID_WITHOUT_TIMESTAMP",
                 "已支付订单缺少 paid_at", "order", order.order_no)
        if order.status == "paid" and order.organization_id and order.organization_id not in sub_by_org:
            _add(findings, "P1", "PAID_ORDER_WITHOUT_ORG_SUBSCRIPTION",
                 "企业订单已支付但缺少企业订阅", "order", order.order_no,
                 organization_id=order.organization_id)
        if order.status == "paid" and not order.organization_id and order.user_id not in sub_by_user:
            _add(findings, "P1", "PAID_ORDER_WITHOUT_USER_SUBSCRIPTION",
                 "个人订单已支付但缺少个人订阅", "order", order.order_no,
                 user_id=order.user_id)

    # 支付与退款
    for payment in payments:
        order = order_by_id.get(payment.order_id)
        if order is None:
            _add(findings, "P0", "PAYMENT_ORPHAN_ORDER", "支付关联订单不存在",
                 "payment", payment.payment_no, order_id=payment.order_id)
        else:
            if int(payment.amount_cents) != int(order.total_cents):
                _add(findings, "P0", "PAYMENT_AMOUNT_MISMATCH",
                     "支付金额与订单金额不一致", "payment", payment.payment_no,
                     payment_amount=payment.amount_cents, order_total=order.total_cents)
            if (payment.currency or "").upper() != (order.currency or "").upper():
                _add(findings, "P0", "PAYMENT_CURRENCY_MISMATCH",
                     "支付币种与订单币种不一致", "payment", payment.payment_no,
                     payment_currency=payment.currency, order_currency=order.currency)
        succeeded = [r for r in refunds_by_payment.get(payment.id, [])
                     if r.status == "succeeded"]
        refunded = sum(int(r.amount_cents) for r in succeeded)
        if int(payment.refunded_cents) != refunded:
            _add(findings, "P0", "PAYMENT_REFUNDED_SUM_MISMATCH",
                 "支付累计退款额与成功退款合计不一致", "payment", payment.payment_no,
                 recorded=payment.refunded_cents, computed=refunded)
        if int(payment.refunded_cents) > int(payment.amount_cents):
            _add(findings, "P0", "PAYMENT_OVER_REFUNDED", "支付退款额超过支付金额",
                 "payment", payment.payment_no, refunded=payment.refunded_cents,
                 amount=payment.amount_cents)
        if payment.status in {"succeeded", "refunded", "partially_refunded"}:
            if payment.paid_at is None:
                _add(findings, "P1", "PAYMENT_SETTLED_WITHOUT_PAID_AT",
                     "已成功支付缺少 paid_at", "payment", payment.payment_no)
            entry = ledger_by_key.get(f"payment_succeeded:{payment.id}", [])
            if not entry:
                _add(findings, "P0", "PAYMENT_LEDGER_MISSING",
                     "成功支付缺少账务流水", "payment", payment.payment_no)
            else:
                row = entry[0]
                if (int(row.amount_cents) != int(payment.amount_cents)
                        or row.direction != "in"
                        or (row.currency or "").upper() != (payment.currency or "").upper()):
                    _add(findings, "P0", "PAYMENT_LEDGER_MISMATCH",
                         "支付账务流水金额/方向/币种不一致", "payment", payment.payment_no,
                         ledger_amount=row.amount_cents, payment_amount=payment.amount_cents,
                         direction=row.direction)
        if payment.status == "refunded" and int(payment.refunded_cents) != int(payment.amount_cents):
            _add(findings, "P1", "PAYMENT_REFUNDED_STATUS_MISMATCH",
                 "支付状态为全额退款但累计退款额不等", "payment", payment.payment_no)

    for refund in refunds:
        payment = payment_by_id.get(refund.payment_id)
        if payment is None:
            _add(findings, "P0", "REFUND_ORPHAN_PAYMENT", "退款关联支付不存在",
                 "refund", refund.refund_no, payment_id=refund.payment_id)
            continue
        if int(refund.amount_cents) <= 0 or int(refund.amount_cents) > int(payment.amount_cents):
            _add(findings, "P0", "REFUND_AMOUNT_INVALID", "退款金额非法或超过支付金额",
                 "refund", refund.refund_no, amount=refund.amount_cents,
                 payment_amount=payment.amount_cents)
        if (refund.currency or "").upper() != (payment.currency or "").upper():
            _add(findings, "P0", "REFUND_CURRENCY_MISMATCH", "退款币种与支付不一致",
                 "refund", refund.refund_no)
        if refund.status == "succeeded":
            if not refund.provider_refund_no:
                _add(findings, "P1", "REFUND_SUCCEEDED_WITHOUT_PROVIDER_NO",
                     "成功退款缺少渠道退款号", "refund", refund.refund_no)
            if refund.processed_at is None:
                _add(findings, "P1", "REFUND_SUCCEEDED_WITHOUT_TIMESTAMP",
                     "成功退款缺少 processed_at", "refund", refund.refund_no)
            entry = ledger_by_key.get(f"refund_succeeded:{refund.id}", [])
            if not entry:
                _add(findings, "P0", "REFUND_LEDGER_MISSING",
                     "成功退款缺少账务流水", "refund", refund.refund_no)
            elif (int(entry[0].amount_cents) != int(refund.amount_cents)
                  or entry[0].direction != "out"):
                _add(findings, "P0", "REFUND_LEDGER_MISMATCH",
                     "退款账务流水金额/方向不一致", "refund", refund.refund_no)

    # 流水引用完整性与重复键
    for entry in ledger:
        if int(entry.amount_cents) < 0:
            _add(findings, "P0", "LEDGER_NEGATIVE_AMOUNT", "账务流水金额为负",
                 "ledger", entry.id)
        if entry.payment_id and entry.payment_id not in payment_by_id:
            _add(findings, "P1", "LEDGER_ORPHAN_PAYMENT", "账务流水引用不存在的支付",
                 "ledger", entry.id, payment_id=entry.payment_id)
        if entry.refund_id and entry.refund_id not in refunds_by_id:
            _add(findings, "P1", "LEDGER_ORPHAN_REFUND", "账务流水引用不存在的退款",
                 "ledger", entry.id, refund_id=entry.refund_id)
        if entry.order_id and entry.order_id not in order_by_id:
            _add(findings, "P1", "LEDGER_ORPHAN_ORDER", "账务流水引用不存在的订单",
                 "ledger", entry.id, order_id=entry.order_id)
    for key, rows in ledger_by_key.items():
        if len(rows) > 1:
            _add(findings, "P0", "LEDGER_IDEMPOTENCY_DUPLICATE",
                 "账务流水幂等键重复", "ledger", key, count=len(rows))

    # AI 成本：账单必须等于价格快照重算值；未知状态不得产生账单
    for call in calls:
        if call.billing_status == "settled":
            snapshot = call.price_snapshot or {}
            expected = (_cost(call.billable_input_tokens,
                              int(snapshot.get("input_price_micros_per_1k") or 0))
                        + _cost(call.billable_output_tokens,
                                int(snapshot.get("output_price_micros_per_1k") or 0)))
            if int(call.billed_cost_micros) != expected or int(call.actual_cost_micros) != expected:
                _add(findings, "P0", "AI_BILLING_COST_MISMATCH",
                     "AI 账单与价格快照重算值不一致", "ai_call", call.request_id,
                     billed=call.billed_cost_micros, actual=call.actual_cost_micros,
                     expected=expected)
            if int(call.total_tokens) != int(call.input_tokens) + int(call.output_tokens):
                _add(findings, "P1", "AI_TOKEN_SUM_MISMATCH",
                     "AI Token 总数与输入/输出不一致", "ai_call", call.request_id,
                     total=call.total_tokens, input=call.input_tokens,
                     output=call.output_tokens)
            if not snapshot.get("price_version_id"):
                _add(findings, "P1", "AI_PRICE_SNAPSHOT_MISSING",
                     "已结算 AI 调用缺少价格版本快照", "ai_call", call.request_id)
        if call.billing_status in {"released", "unknown"} and int(call.billed_cost_micros) != 0:
            _add(findings, "P0", "AI_RELEASED_BUT_BILLED",
                 "释放/未知状态 AI 调用仍产生账单", "ai_call", call.request_id,
                 billing_status=call.billing_status, billed=call.billed_cost_micros)
        if call.billing_status == "settled" and call.status not in {"succeeded"}:
            _add(findings, "P1", "AI_SETTLED_WITHOUT_SUCCESS",
                 "AI 调用已结算但状态非成功", "ai_call", call.request_id,
                 status=call.status)

    for budget in budgets:
        if int(budget.used_micros) + int(budget.reserved_micros) > int(budget.limit_micros):
            _add(findings, "P1", "AI_BUDGET_OVERRUN", "AI 预算已用加预留超过上限",
                 "ai_budget", budget.id, used=budget.used_micros,
                 reserved=budget.reserved_micros, limit=budget.limit_micros)
        if min(budget.used_micros, budget.reserved_micros, budget.limit_micros) < 0:
            _add(findings, "P0", "AI_BUDGET_NEGATIVE", "AI 预算金额为负",
                 "ai_budget", budget.id)

    counts = {
        "orders": len(orders), "order_items": len(items), "payments": len(payments),
        "refunds": len(refunds), "ledger_entries": len(ledger),
        "ai_calls": len(calls), "ai_budgets": len(budgets),
        "subscriptions": len(subscriptions), "reconciliation_open": len(open_findings),
    }
    by_severity = {"P0": 0, "P1": 0, "P2": 0}
    for finding in findings:
        by_severity[finding.severity] = by_severity.get(finding.severity, 0) + 1
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "FAIL" if by_severity["P0"] else ("WARN" if by_severity["P1"] else "PASS"),
        "counts": counts,
        "severity": by_severity,
        "findings": [f.as_dict() for f in findings],
        "open_reconciliation_findings": [{
            "type": f.finding_type, "severity": f.severity, "entity_type": f.entity_type,
            "entity_id": f.entity_id, "evidence": f.evidence,
        } for f in open_findings],
    }


def write_json(report: dict[str, Any], path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(report: dict[str, Any], path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "severity", "code", "message", "entity_type", "entity_id", "evidence"])
        writer.writeheader()
        for row in report.get("findings", []):
            writer.writerow({**row, "evidence": json.dumps(
                row.get("evidence", {}), ensure_ascii=False)})
