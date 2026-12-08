"""v1.5 AI 治理：上下文、质量检查、模型状态与规范条文来源库。"""
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_system_admin
from app.models.ai_billing import AiPriceVersion
from app.schemas.ai_governance import (
    AiBudgetOut, AiCheckOut, AiContextOut, AiPriceIn, AiPriceOut, AiUsageOut,
    ClauseImportIn, ClauseImportReportOut, ClauseOut,
)
from app.services import ai_billing_service, ai_service
from app.services.ai_model_adapters import REGISTRY, providers_info
from app.services.organization_service import check_org_access

router = APIRouter(prefix="/ai", tags=["v1.5 AI 编制"])


@router.get("/providers", summary="AI 模型适配器状态（不暴露密钥）")
def list_providers(user=Depends(get_current_user)):
    from app.core.config import settings
    return {"providers": providers_info(),
            "default": settings.AI_MODEL_PROVIDER or "local-rules",
            "note": "未配置模型端点时仅使用本地规则；模型输出必须人工确认。"}


@router.post("/providers/test", summary="测试已配置模型连通性（系统管理员）")
def test_provider(admin=Depends(require_system_admin)):
    from app.services.ai_model_adapters import ProviderUnavailable
    provider = REGISTRY.get("http-model")
    if provider is None or not provider.available():
        return {"ok": False, "error": "AI_MODEL_ENDPOINT 未配置"}
    try:
        return provider.ping()
    except ProviderUnavailable as exc:
        return {"ok": False, "error": str(exc)[:300]}
    except Exception as exc:  # 上游错误原样返回给管理员排查，不暴露密钥
        return {"ok": False, "error": str(exc)[:300]}


@router.get("/usage", response_model=AiUsageOut, summary="AI 调用量与费用统计")
def usage(since: datetime | None = None, until: datetime | None = None,
          provider: str | None = None, model: str | None = None,
          user_id: str | None = None, organization_id: str | None = None,
          db: Session = Depends(get_db), user=Depends(get_current_user)):
    target_user = user_id or user.id
    if target_user != user.id and user.role != "system_admin":
        from app.core.errors import err
        err(403, "ADMIN_REQUIRED", "仅系统管理员可查看其他用户用量")
    if organization_id:
        check_org_access(db, user, organization_id, "admin")
        target_user = user_id  # 组织维度统计时不强制限定个人
    return ai_billing_service.usage_summary(
        db, user_id=target_user, organization_id=organization_id,
        provider=provider, model=model, since=since, until=until)


@router.get("/budgets", response_model=list[AiBudgetOut], summary="AI 预算使用情况")
def budgets(organization_id: str | None = None, db: Session = Depends(get_db),
            user=Depends(get_current_user)):
    if organization_id:
        check_org_access(db, user, organization_id, "admin")
    return ai_billing_service.budget_usage(
        db, user_id=user.id, organization_id=organization_id)


@router.get("/prices", response_model=list[AiPriceOut], summary="AI 模型价格版本")
def list_prices(provider: str | None = None, model: str | None = None,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    stmt = select(AiPriceVersion).order_by(AiPriceVersion.effective_at.desc())
    if provider:
        stmt = stmt.where(AiPriceVersion.provider == provider)
    if model:
        stmt = stmt.where(AiPriceVersion.model == model)
    return list(db.execute(stmt.limit(200)).scalars().all())


@router.post("/prices", response_model=AiPriceOut, status_code=201,
             summary="新增 AI 模型价格版本（仅系统管理员）")
def create_price(payload: AiPriceIn, request: Request,
                 db: Session = Depends(get_db),
                 admin=Depends(require_system_admin)):
    return ai_billing_service.create_price_version(
        db, provider=payload.provider, model=payload.model, version=payload.version,
        input_price_micros_per_1k=payload.input_price_micros_per_1k,
        output_price_micros_per_1k=payload.output_price_micros_per_1k,
        currency=payload.currency, created_by=admin.id)


@router.get("/projects/{project_id}/documents/{document_id}/context",
            response_model=AiContextOut, summary="资料 AI 上下文快照")
def get_context(project_id: str, document_id: str, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    return ai_service.context_snapshot(db, user, project_id, document_id)


@router.post("/projects/{project_id}/documents/{document_id}/check",
             response_model=AiCheckOut, summary="资料缺项/冲突/格式检查（只读）")
def check_document(project_id: str, document_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return ai_service.check_document(db, user, project_id, document_id)


@router.get("/clauses", response_model=list[ClauseOut], summary="规范条文来源列表")
def list_clauses(code: str | None = None, limit: int = Query(100, ge=1, le=500),
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    return ai_service.list_clauses(db, user, code, limit)


@router.post("/clauses/import", response_model=ClauseImportReportOut,
             summary="导入规范条文（仅系统管理员，需提供来源；支持 dry_run/strict/overwrite）")
def import_clauses(payload: ClauseImportIn, request: Request,
                   db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    return ai_service.import_clauses(
        db, admin, [row.model_dump() for row in payload.clauses], request=request,
        dry_run=payload.dry_run, strict=payload.strict, overwrite=payload.overwrite)
