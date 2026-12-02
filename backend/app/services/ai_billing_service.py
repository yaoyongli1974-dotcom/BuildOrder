"""v1.5.6 AI 商业计费：价格快照、调用账本、预算预留/结算与用量统计。

计费口径：
- provider_usage 保存供应商原始 usage，不修改；
- billable_* 是平台实际计费 Token（当前等于供应商 usage，缺失时按字符估算并标注）；
- billed_cost_micros 是写入 AiCall 的最终账单，引用 price_snapshot，后续调价不回写历史。
- 金额单位 micro-cents（1 分 = 1_000_000 micros），全部整数运算。
"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.config import settings
from app.models.ai_billing import AiBudget, AiCall, AiPriceVersion
from app.services.ai_model_adapters import ProviderUnknown

DEFAULT_PRICE_VERSION = "default-2026-12"
PRICE_PER_1K = 1000
MICROS_PER_CENT = 1_000_000


class AiBudgetExceeded(RuntimeError):
    def __init__(self, message: str, *, scope: str = "", limit_micros: int = 0,
                 used_micros: int = 0, reserved_micros: int = 0):
        super().__init__(message)
        self.scope = scope
        self.limit_micros = limit_micros
        self.used_micros = used_micros
        self.reserved_micros = reserved_micros


class AiRequestDuplicate(RuntimeError):
    def __init__(self, call: AiCall):
        super().__init__("request_id 已存在")
        self.call = call


def calculate_cost_micros(tokens: int, price_micros_per_1k: int) -> int:
    if tokens <= 0 or price_micros_per_1k <= 0:
        return 0
    return (int(tokens) * int(price_micros_per_1k)) // PRICE_PER_1K


def estimate_tokens(context: dict, output_reserve: int = 800) -> tuple[int, int]:
    """粗略估算：JSON 字符数 / 4；仅用于预算预留，结算以供应商 usage 为准。"""
    chars = len(json.dumps(context, ensure_ascii=False, separators=(",", ":")))
    return max(1, chars // 4 + 1), max(1, int(output_reserve))


def _day_start(now: datetime) -> str:
    return now.strftime("%Y-%m-%d")


def _month_start(now: datetime) -> str:
    return now.strftime("%Y-%m")


def get_price(db: Session, provider: str, model: str) -> AiPriceVersion:
    row = db.execute(select(AiPriceVersion).where(
        AiPriceVersion.provider == provider, AiPriceVersion.model == model,
        AiPriceVersion.is_active.is_(True)).order_by(
        AiPriceVersion.effective_at.desc())).scalars().first()
    if row:
        return row
    row = AiPriceVersion(
        provider=provider, model=model, version=DEFAULT_PRICE_VERSION, currency="CNY",
        input_price_micros_per_1k=(0 if provider == "local-rules"
                                   else settings.AI_DEFAULT_INPUT_PRICE_MICROS_PER_1K),
        output_price_micros_per_1k=(0 if provider == "local-rules"
                                    else settings.AI_DEFAULT_OUTPUT_PRICE_MICROS_PER_1K),
        effective_at=utcnow(), is_active=True, created_by="system",
        detail={"source": "config_default"},
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        # 并发首次调用：只回滚当前 savepoint，保留外层已创建的预算与账本。
        row = db.execute(select(AiPriceVersion).where(
            AiPriceVersion.provider == provider, AiPriceVersion.model == model,
            AiPriceVersion.version == DEFAULT_PRICE_VERSION)).scalar_one()
    return row


def create_price_version(db: Session, *, provider: str, model: str, version: str,
                         input_price_micros_per_1k: int, output_price_micros_per_1k: int,
                         created_by: str, currency: str = "CNY") -> AiPriceVersion:
    if input_price_micros_per_1k < 0 or output_price_micros_per_1k < 0:
        raise ValueError("价格不能为负数")
    row = AiPriceVersion(
        provider=provider, model=model, version=version, currency=currency,
        input_price_micros_per_1k=int(input_price_micros_per_1k),
        output_price_micros_per_1k=int(output_price_micros_per_1k),
        effective_at=utcnow(), is_active=True, created_by=created_by,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _budget_specs(user, organization_id: str | None, now: datetime) -> list[dict]:
    specs = [
        {"scope_type": "global", "scope_id": "", "period": "daily",
         "period_start": _day_start(now), "limit": settings.AI_DAILY_BUDGET_MICROS},
        {"scope_type": "global", "scope_id": "", "period": "monthly",
         "period_start": _month_start(now), "limit": settings.AI_MONTHLY_BUDGET_MICROS},
        {"scope_type": "user", "scope_id": user.id, "period": "daily",
         "period_start": _day_start(now), "limit": settings.AI_USER_DAILY_BUDGET_MICROS},
    ]
    if organization_id:
        specs.append({"scope_type": "organization", "scope_id": organization_id,
                      "period": "daily", "period_start": _day_start(now),
                      "limit": settings.AI_DAILY_BUDGET_MICROS})
    return specs


def _get_or_create_budget(db: Session, spec: dict) -> AiBudget:
    row = db.execute(select(AiBudget).where(
        AiBudget.scope_type == spec["scope_type"], AiBudget.scope_id == spec["scope_id"],
        AiBudget.period == spec["period"], AiBudget.period_start == spec["period_start"],
    ).with_for_update()).scalar_one_or_none()
    if row:
        return row
    row = AiBudget(scope_type=spec["scope_type"], scope_id=spec["scope_id"],
                   period=spec["period"], period_start=spec["period_start"],
                   limit_micros=int(spec["limit"]), used_micros=0, reserved_micros=0)
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        row = db.execute(select(AiBudget).where(
            AiBudget.scope_type == spec["scope_type"], AiBudget.scope_id == spec["scope_id"],
            AiBudget.period == spec["period"],
            AiBudget.period_start == spec["period_start"])).scalar_one()
    return row


def reserve_call(db: Session, *, user, organization_id: str | None, project_id: str | None,
                 document_id: str | None, provider: str, model: str, request_id: str,
                 context: dict, idempotency_key: str | None = None,
                 output_reserve: int = 800) -> tuple[AiCall, list[AiBudget]]:
    """先落账本与预算预留，再调用外部供应商；保证进程中断也有未知状态可对账。"""
    existing = db.execute(select(AiCall).where(
        AiCall.request_id == request_id)).scalar_one_or_none()
    if existing:
        raise AiRequestDuplicate(existing)
    price = get_price(db, provider, model)
    est_in, est_out = estimate_tokens(context, output_reserve)
    estimated = (calculate_cost_micros(est_in, price.input_price_micros_per_1k)
                 + calculate_cost_micros(est_out, price.output_price_micros_per_1k))
    now = utcnow()
    budgets = [_get_or_create_budget(db, spec)
               for spec in _budget_specs(user, organization_id, now)]
    # 先完整检查所有预算，再统一预留；否则中途超限会泄漏前面预算的 reserved。
    for budget in budgets:
        if budget.limit_micros > 0 and (
                budget.used_micros + budget.reserved_micros + estimated
                > budget.limit_micros):
            call = AiCall(
                request_id=request_id, idempotency_key=idempotency_key, user_id=user.id,
                organization_id=organization_id, project_id=project_id,
                document_id=document_id, provider=provider, model=model, status="failed",
                error_type="budget_exceeded", attempts=0, price_version_id=price.id,
                price_snapshot=_price_snapshot(price), currency=price.currency,
                estimated_cost_micros=estimated, actual_cost_micros=0,
                billed_cost_micros=0, billing_status="released",
                result_summary={"scope": budget.scope_type, "period": budget.period},
                completed_at=utcnow(),
            )
            db.add(call)
            db.commit()
            raise AiBudgetExceeded(
                f"AI {budget.period} 预算不足", scope=budget.scope_type,
                limit_micros=budget.limit_micros, used_micros=budget.used_micros,
                reserved_micros=budget.reserved_micros)
    for budget in budgets:
        budget.reserved_micros = int(budget.reserved_micros) + estimated
        db.add(budget)
    call = AiCall(
        request_id=request_id, idempotency_key=idempotency_key, user_id=user.id,
        organization_id=organization_id, project_id=project_id, document_id=document_id,
        provider=provider, model=model, status="pending", attempts=0,
        price_version_id=price.id, price_snapshot=_price_snapshot(price),
        currency=price.currency, estimated_cost_micros=estimated,
        billing_status="reserved", result_summary={"estimated_input_tokens": est_in,
                                                   "estimated_output_tokens": est_out},
    )
    db.add(call)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.execute(select(AiCall).where(
            AiCall.request_id == request_id)).scalar_one_or_none()
        if existing:
            raise AiRequestDuplicate(existing) from None
        raise
    db.refresh(call)
    return call, budgets


def _price_snapshot(price: AiPriceVersion) -> dict:
    return {
        "price_version_id": price.id, "version": price.version,
        "input_price_micros_per_1k": price.input_price_micros_per_1k,
        "output_price_micros_per_1k": price.output_price_micros_per_1k,
        "currency": price.currency,
    }


def _budget_rows_for(db: Session, call: AiCall) -> list[AiBudget]:
    now = call.created_at or utcnow()
    specs = [
        ("global", "", _day_start(now)),
        ("global", "", _month_start(now)),
        ("user", call.user_id, _day_start(now)),
    ]
    if call.organization_id:
        specs.append(("organization", call.organization_id, _day_start(now)))
    rows = []
    for scope_type, scope_id, period_start in specs:
        row = db.execute(select(AiBudget).where(
            AiBudget.scope_type == scope_type, AiBudget.scope_id == scope_id,
            AiBudget.period_start == period_start).with_for_update()).scalar_one_or_none()
        if row:
            rows.append(row)
    return rows


def settle_success(db: Session, call: AiCall, *, usage: dict | None,
                   result_summary: dict | None = None) -> AiCall:
    # 结算必须幂等：重复回调/重试不能再次累加 used_micros 或改写账单。
    if call.billing_status == "settled":
        return call
    usage = usage or {}
    input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or (input_tokens + output_tokens))
    estimated = call.result_summary or {}
    if input_tokens <= 0:
        input_tokens = int(estimated.get("estimated_input_tokens") or 0)
    if output_tokens <= 0:
        output_tokens = int(estimated.get("estimated_output_tokens") or 0)
    if total_tokens <= 0:
        total_tokens = input_tokens + output_tokens
    snapshot = call.price_snapshot or {}
    cost = (calculate_cost_micros(input_tokens, int(snapshot.get(
                "input_price_micros_per_1k") or 0))
            + calculate_cost_micros(output_tokens, int(snapshot.get(
                "output_price_micros_per_1k") or 0)))
    call.status = "succeeded"
    call.provider_usage = usage
    call.input_tokens = input_tokens
    call.output_tokens = output_tokens
    call.total_tokens = total_tokens
    call.billable_input_tokens = input_tokens
    call.billable_output_tokens = output_tokens
    call.actual_cost_micros = cost
    call.billed_cost_micros = cost
    call.billing_status = "settled"
    call.completed_at = utcnow()
    call.result_summary = {**estimated, **(result_summary or {})}
    if result_summary:
        call.attempts = int(result_summary.get("attempts") or call.attempts or 0)
        call.latency_ms = int(result_summary.get("latency_ms") or call.latency_ms or 0)
        if result_summary.get("provider_request_id"):
            call.provider_request_id = str(
                result_summary["provider_request_id"])[:120]
    for budget in _budget_rows_for(db, call):
        budget.reserved_micros = max(0, int(budget.reserved_micros)
                                     - int(call.estimated_cost_micros))
        budget.used_micros = int(budget.used_micros) + cost
        db.add(budget)
    db.add(call)
    db.commit()
    db.refresh(call)
    return call


def release_call(db: Session, call: AiCall, *, status: str = "failed",
                 error_type: str = "") -> AiCall:
    """仅对 reserved 或已核实为失败的 unknown 调用释放预算。

    unknown 必须由渠道/管理员确认未执行后才能释放；未核实时不得调用本函数。
    """
    if call.billing_status not in {"reserved", "unknown"}:
        return call
    call.status = status
    call.error_type = (error_type or status)[:60]
    call.billing_status = "released"
    call.actual_cost_micros = 0
    call.billed_cost_micros = 0
    call.completed_at = utcnow()
    for budget in _budget_rows_for(db, call):
        budget.reserved_micros = max(0, int(budget.reserved_micros)
                                     - int(call.estimated_cost_micros))
        db.add(budget)
    db.add(call)
    db.commit()
    db.refresh(call)
    return call


def mark_unknown(db: Session, call: AiCall, *, error_type: str = "unknown") -> AiCall:
    """读超时/连接重置：供应商可能已执行，预算继续占用，禁止自动重放。"""
    call.status = "unknown"
    call.error_type = error_type[:60]
    call.billing_status = "unknown"
    call.completed_at = utcnow()
    db.add(call)
    db.commit()
    db.refresh(call)
    return call


def is_unknown_error(exc: Exception) -> bool:
    return isinstance(exc, ProviderUnknown)


def usage_summary(db: Session, *, user_id: str | None = None,
                  organization_id: str | None = None, provider: str | None = None,
                  model: str | None = None, since: datetime | None = None,
                  until: datetime | None = None) -> dict:
    conditions = []
    if user_id:
        conditions.append(AiCall.user_id == user_id)
    if organization_id:
        conditions.append(AiCall.organization_id == organization_id)
    if provider:
        conditions.append(AiCall.provider == provider)
    if model:
        conditions.append(AiCall.model == model)
    if since:
        conditions.append(AiCall.created_at >= since)
    if until:
        conditions.append(AiCall.created_at <= until)
    base = select(
        AiCall.provider, AiCall.model, AiCall.status,
        func.count(AiCall.id), func.coalesce(func.sum(AiCall.input_tokens), 0),
        func.coalesce(func.sum(AiCall.output_tokens), 0),
        func.coalesce(func.sum(AiCall.billed_cost_micros), 0),
    ).where(*conditions).group_by(AiCall.provider, AiCall.model, AiCall.status)
    rows = db.execute(base).all()
    items = [{"provider": r[0], "model": r[1], "status": r[2], "calls": int(r[3]),
              "input_tokens": int(r[4]), "output_tokens": int(r[5]),
              "cost_micros": int(r[6])} for r in rows]
    return {
        "items": items,
        "total_calls": sum(i["calls"] for i in items),
        "total_input_tokens": sum(i["input_tokens"] for i in items),
        "total_output_tokens": sum(i["output_tokens"] for i in items),
        "total_cost_micros": sum(i["cost_micros"] for i in items),
    }


def budget_usage(db: Session, *, user_id: str | None = None,
                 organization_id: str | None = None) -> list[dict]:
    rows = db.execute(select(AiBudget).where(
        (AiBudget.scope_type == "global")
        | ((AiBudget.scope_type == "user") & (AiBudget.scope_id == (user_id or "")))
        | ((AiBudget.scope_type == "organization")
           & (AiBudget.scope_id == (organization_id or "")))
    ).order_by(AiBudget.period_start.desc())).scalars().all()
    return [{"scope_type": r.scope_type, "scope_id": r.scope_id, "period": r.period,
             "period_start": r.period_start, "limit_micros": r.limit_micros,
             "used_micros": r.used_micros, "reserved_micros": r.reserved_micros}
            for r in rows]
