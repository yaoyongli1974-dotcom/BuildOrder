"""v1.5 交易 API。回调入口不做用户认证，仅依赖 HMAC 验签与事件去重。"""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_system_admin
from app.models.ai_billing import ReconciliationFinding
from app.models.commerce import CommerceLedger, Order, Payment, Refund
from app.schemas.commerce import (
    LedgerOut, OrderCreateIn, OrderOut, PaymentCreateIn, PaymentOut,
    ReconciliationFindingOut, ReconciliationRunIn, ReconciliationRunOut,
    RefundCreateIn, RefundOut,
)
from app.services import commerce_service
from app.services.payment_adapters import payment_mode, supported_providers

router = APIRouter(prefix="/commerce", tags=["v1.5 商业交易"])


def _idem(request: Request, explicit: Optional[str]) -> Optional[str]:
    return explicit or request.headers.get("Idempotency-Key") or None


# ---------- 订单 ----------
@router.post("/orders", response_model=OrderOut, status_code=201, summary="创建订单（幂等）")
def create_order(payload: OrderCreateIn, request: Request, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    return OrderOut.model_validate(commerce_service.create_order(
        db, user, plan_code=payload.plan_code, organization_id=payload.organization_id,
        quantity=payload.quantity, idempotency_key=_idem(request, payload.idempotency_key),
        provider=payload.provider, request=request))


@router.get("/orders", response_model=list[OrderOut], summary="我的订单")
def list_orders(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    return [OrderOut.model_validate(o) for o in commerce_service.list_orders(db, user, limit)]


@router.get("/orders/{order_no}", response_model=OrderOut, summary="订单详情")
def get_order(order_no: str, db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    return OrderOut.model_validate(commerce_service.get_order(db, user, order_no))


@router.post("/orders/{order_no}/cancel", response_model=OrderOut, summary="取消待支付订单")
def cancel_order(order_no: str, request: Request, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    return OrderOut.model_validate(commerce_service.cancel_order(
        db, user, order_no, request=request))


@router.get("/orders/{order_no}/payments", response_model=list[PaymentOut],
            summary="订单支付记录")
def list_order_payments(order_no: str, db: Session = Depends(get_db),
                        user=Depends(get_current_user)):
    return [_payment_out(db, p) for p in commerce_service.list_payments(db, user, order_no)]


# ---------- 支付 ----------
@router.get("/providers", summary="可用支付渠道")
def providers():
    providers = supported_providers()
    mode = payment_mode()
    note = ("未配置真实商户账户；仅沙箱/模拟验证，权益只通过验签回调开通。"
            if mode == "sandbox" else
            "未配置可用支付渠道；生产环境不得使用沙箱支付开通权益。"
            if mode == "unavailable" else
            "已配置真实商户渠道，权益只通过验签回调开通。")
    return {"providers": providers, "mode": mode, "note": note}


@router.post("/orders/{order_no}/payments", response_model=PaymentOut, status_code=201,
             summary="发起支付（幂等）")
def initiate_payment(order_no: str, payload: PaymentCreateIn, request: Request,
                     db: Session = Depends(get_db), user=Depends(get_current_user)):
    payment = commerce_service.initiate_payment(
        db, user, order_no, provider_name=payload.provider,
        idempotency_key=_idem(request, payload.idempotency_key), request=request)
    return _payment_out(db, payment)


@router.get("/payments/{payment_no}", response_model=PaymentOut, summary="支付状态")
def get_payment(payment_no: str, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    return _payment_out(db, commerce_service.get_payment(db, user, payment_no))


def _payment_out(db: Session, payment: Payment) -> PaymentOut:
    order = db.get(Order, payment.order_id)
    fields = {k: getattr(payment, k) for k in PaymentOut.model_fields
              if k not in {"order_no", "checkout"} and hasattr(payment, k)}
    fields["order_no"] = order.order_no if order else ""
    fields["checkout"] = (payment.detail or {}).get("checkout", payment.detail or {})
    return PaymentOut(**fields)


def _refund_out(db: Session, refund: Refund) -> RefundOut:
    payment = db.get(Payment, refund.payment_id)
    fields = {k: getattr(refund, k) for k in RefundOut.model_fields
              if k not in {"payment_no", "order_no"} and hasattr(refund, k)}
    fields["payment_no"] = payment.payment_no if payment else ""
    fields["order_no"] = refund.order_id
    return RefundOut(**fields)


@router.get("/payments/{payment_no}/refunds", response_model=list[RefundOut],
            summary="支付退款记录")
def list_payment_refunds(payment_no: str, db: Session = Depends(get_db),
                         user=Depends(get_current_user)):
    return [_refund_out(db, r) for r in commerce_service.list_refunds(db, user, payment_no)]


@router.post("/payments/{payment_no}/refunds", response_model=RefundOut, status_code=201,
             summary="申请退款（幂等）")
def request_refund(payment_no: str, payload: RefundCreateIn, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    return _refund_out(db, commerce_service.request_refund(
        db, user, payment_no, amount_cents=payload.amount_cents, reason=payload.reason,
        idempotency_key=_idem(request, payload.idempotency_key), request=request))


@router.get("/refunds/{refund_no}", response_model=RefundOut, summary="退款详情")
def get_refund(refund_no: str, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return _refund_out(db, commerce_service.get_refund(db, user, refund_no))


# ---------- 回调（无用户认证，仅验签） ----------
@router.post("/webhooks/{provider}", summary="支付渠道回调：验签 + 幂等 + 状态机")
async def webhook(provider: str, request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    return commerce_service.handle_webhook(
        db, provider_name=provider, raw_body=raw,
        headers={k: v for k, v in request.headers.items()}, request=request)


# ---------- 订阅 ----------
@router.post("/subscriptions/pause", summary="暂停订阅")
def pause_subscription(request: Request, organization_id: Optional[str] = None,
                       db: Session = Depends(get_db), user=Depends(get_current_user)):
    return commerce_service.pause_subscription(
        db, user, organization_id, request=request).status


@router.post("/subscriptions/resume", summary="恢复订阅")
def resume_subscription(request: Request, organization_id: Optional[str] = None,
                        db: Session = Depends(get_db), user=Depends(get_current_user)):
    return commerce_service.resume_subscription(
        db, user, organization_id, request=request).status


# ---------- 运维 / 对账 ----------
@router.get("/admin/reconciliation", summary="资金与订单对账（系统管理员）")
def reconciliation(db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    return commerce_service.reconciliation_report(db)


@router.post("/admin/reconciliation/runs", response_model=ReconciliationRunOut,
             status_code=201, summary="执行可断点恢复的自动对账（系统管理员）")
def create_reconciliation_run(payload: ReconciliationRunIn, request: Request,
                              db: Session = Depends(get_db),
                              admin=Depends(require_system_admin)):
    return ReconciliationRunOut.model_validate(commerce_service.run_reconciliation(
        db, trigger="manual", auto_fix=payload.auto_fix, run_id=payload.run_id,
        actor_id=admin.id))


@router.get("/admin/reconciliation/runs", response_model=list[ReconciliationRunOut],
            summary="对账任务历史（系统管理员）")
def list_reconciliation_runs(limit: int = Query(20, ge=1, le=200),
                             db: Session = Depends(get_db),
                             admin=Depends(require_system_admin)):
    from app.models.ai_billing import ReconciliationRun
    return [ReconciliationRunOut.model_validate(r) for r in db.execute(
        select(ReconciliationRun).order_by(
            ReconciliationRun.started_at.desc()).limit(limit)).scalars().all()]


@router.get("/admin/reconciliation/runs/{run_id}",
            summary="对账任务详情与差异队列（系统管理员）")
def get_reconciliation_run(run_id: str, db: Session = Depends(get_db),
                           admin=Depends(require_system_admin)):
    from app.models.ai_billing import ReconciliationRun
    run = db.get(ReconciliationRun, run_id)
    if run is None:
        from app.core.errors import err
        err(404, "RECONCILIATION_RUN_NOT_FOUND", "对账任务不存在")
    findings = db.execute(select(ReconciliationFinding).where(
        ReconciliationFinding.run_id == run_id).order_by(
        ReconciliationFinding.created_at.asc()).limit(1000)).scalars().all()
    return {"run": ReconciliationRunOut.model_validate(run).model_dump(),
            "findings": [ReconciliationFindingOut.model_validate(f).model_dump()
                         for f in findings]}


@router.post("/admin/tasks/run", summary="执行订单/订阅到期任务（系统管理员）")
def run_tasks(request: Request, db: Session = Depends(get_db),
              admin=Depends(require_system_admin)):
    return commerce_service.run_scheduled_tasks(db)


@router.get("/admin/ledger", response_model=list[LedgerOut], summary="交易流水（系统管理员）")
def ledger(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db),
           admin=Depends(require_system_admin)):
    rows = db.execute(select(CommerceLedger).order_by(
        CommerceLedger.created_at.desc()).limit(limit)).scalars().all()
    return [LedgerOut.model_validate(r) for r in rows]
