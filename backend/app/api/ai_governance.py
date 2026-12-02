"""v1.5 AI 治理：上下文、质量检查、模型状态与规范条文来源库。"""
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_system_admin
from app.schemas.ai_governance import (
    AiCheckOut, AiContextOut, ClauseImportIn, ClauseOut,
)
from app.services import ai_service
from app.services.ai_model_adapters import providers_info

router = APIRouter(prefix="/ai", tags=["v1.5 AI 编制"])


@router.get("/providers", summary="AI 模型适配器状态（不暴露密钥）")
def list_providers(user=Depends(get_current_user)):
    return {"providers": providers_info(), "default": "local-rules",
            "note": "未配置模型端点时仅使用本地规则；模型输出必须人工确认。"}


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


@router.post("/clauses/import", summary="导入规范条文（仅系统管理员，需提供来源）")
def import_clauses(payload: ClauseImportIn, request: Request,
                   db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    return ai_service.import_clauses(
        db, admin, [row.model_dump() for row in payload.clauses], request=request)
