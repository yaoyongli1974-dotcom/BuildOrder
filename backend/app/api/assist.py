"""v2.0 P6：AI 辅助（规则推导版）API。

所有端点均为只读：不写业务数据，不产生法定事实字段。
"""
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.assist import (
    AssistUsageOut, ClauseQueryOut, ExplanationOut, PortfolioOut, TemplateRecommendationOut,
)
from app.services import assist_service

router = APIRouter(tags=["AI 辅助"])


@router.get("/projects/{project_id}/assist/template-recommendations",
            response_model=TemplateRecommendationOut, summary="模板推荐（规则匹配）")
def template_recommendations(project_id: str, plan_id: Optional[str] = None,
                             db: Session = Depends(get_db), user=Depends(get_current_user)):
    return assist_service.template_recommendations(db, user, project_id, plan_id=plan_id)


@router.get("/projects/{project_id}/assist/explanations", response_model=ExplanationOut,
            summary="缺项原因与下一步动作")
def missing_explanations(project_id: str, plan_id: Optional[str] = None,
                         db: Session = Depends(get_db), user=Depends(get_current_user)):
    return assist_service.missing_explanations(db, user, project_id, plan_id=plan_id)


@router.get("/projects/{project_id}/assist/conflicts", response_model=ExplanationOut,
            summary="关联/部位冲突解释")
def conflict_explanations(project_id: str, plan_id: Optional[str] = None,
                          db: Session = Depends(get_db), user=Depends(get_current_user)):
    return assist_service.conflict_explanations(db, user, project_id, plan_id=plan_id)


@router.get("/projects/{project_id}/assist/clauses", response_model=ClauseQueryOut,
            summary="标准条文原文查询")
def query_clauses(project_id: str, code: Optional[str] = None, clause_no: Optional[str] = None,
                  q: Optional[str] = None, limit: int = 20,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return assist_service.query_clauses(db, user, project_id, code=code, clause_no=clause_no,
                                        q=q, limit=limit)


@router.get("/projects/{project_id}/assist/usage", response_model=AssistUsageOut,
            summary="AI 预算与用量")
def assist_usage(project_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return assist_service.usage(db, user, project_id)


@router.get("/organizations/{organization_id}/portfolio", response_model=PortfolioOut,
            summary="企业多项目完成度")
def portfolio(organization_id: str, db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    return assist_service.portfolio(db, user, organization_id)
