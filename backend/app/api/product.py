from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.product import (
    AiDecisionIn, AiSuggestIn, AiSuggestionOut, CatalogApplyIn, CatalogIn, CatalogOut,
    ExportBatchIn, ExportBatchOut, GenerationJobDetail, GenerationJobIn, GenerationJobOut,
    OnboardingOut, OnboardingStepIn, QualityCheckIn, QualityIssueOut, QualityResultOut,
    QualityRunOut, WorkbenchOut,
)
from app.services import (
    ai_service, catalog_service, export_batch_service, generation_service,
    product_ops_service, quality_service, workbench_service,
)
from app.services.storage import storage

router = APIRouter(tags=["v1.4 产品能力"])


# ---------- 工程工作台 ----------
@router.get("/projects/{project_id}/workbench", response_model=WorkbenchOut, summary="工程工作台")
def project_workbench(project_id: str, db: Session = Depends(get_db),
                      user=Depends(get_current_user)):
    return workbench_service.build_workbench(db, user, project_id)


@router.get("/projects/{project_id}/template-usage", summary="项目模板引用统计")
def project_template_usage(project_id: str, db: Session = Depends(get_db),
                           user=Depends(get_current_user)):
    return workbench_service.template_usage(db, user, project_id)


# ---------- 目录模板 ----------
@router.get("/catalogs", response_model=list[CatalogOut], summary="资料目录模板列表")
def list_catalogs(search: str = "", engineering_type: str = "",
                  region_code: str = "", professional_category: str = "",
                  include_drafts: bool = False, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    rows = catalog_service.list_catalogs(db, search=search,
                                         engineering_type=engineering_type,
                                         region_code=region_code,
                                         professional_category=professional_category,
                                         include_drafts=include_drafts)
    return [CatalogOut(**row) for row in rows]


@router.post("/catalogs", response_model=CatalogOut, status_code=201, summary="创建目录模板")
def create_catalog(payload: CatalogIn, request: Request, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    row = catalog_service.create_catalog(db, user, payload.model_dump(), request=request)
    return CatalogOut.model_validate(row)


@router.post("/catalogs/{catalog_id}/versions", response_model=CatalogOut, status_code=201,
             summary="创建目录模板新版本")
def create_catalog_version(catalog_id: str, payload: CatalogIn, request: Request,
                           db: Session = Depends(get_db), user=Depends(get_current_user)):
    row = catalog_service.create_version(db, user, catalog_id, payload.model_dump(),
                                         request=request)
    return CatalogOut.model_validate(row)


@router.post("/catalogs/{catalog_id}/publish", response_model=CatalogOut, summary="发布目录模板")
def publish_catalog(catalog_id: str, request: Request, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    row = catalog_service.publish_catalog(db, user, catalog_id, request=request)
    return CatalogOut.model_validate(row)


@router.get("/projects/{project_id}/catalog", summary="项目目录配置")
def get_project_catalog(project_id: str, db: Session = Depends(get_db),
                        user=Depends(get_current_user)):
    from app.services.permission import check_project_access
    check_project_access(db, user, project_id, "viewer")
    link = catalog_service.project_catalog(db, project_id)
    return {"catalog": None} if link is None else {
        "catalog": {"id": link.id, "catalog_id": link.catalog_id,
                    "catalog_code": link.catalog_code, "catalog_version": link.catalog_version,
                    "snapshot": link.snapshot, "applied_by": link.applied_by,
                    "applied_at": link.updated_at}}


@router.post("/projects/{project_id}/catalog/apply", summary="应用目录模板到项目")
def apply_catalog(project_id: str, payload: CatalogApplyIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return catalog_service.apply_catalog(db, user, project_id, payload.catalog_id,
                                         payload.mode, request=request)


# ---------- 质量检查 ----------
@router.post("/projects/{project_id}/quality/check", response_model=QualityResultOut,
             summary="单份/批量/项目级质量检查")
def quality_check(project_id: str, payload: QualityCheckIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.services.billing_service import check_feature
    from app.services.permission import check_project_access
    check_project_access(db, user, project_id, "editor")
    if not payload.document_ids or len(payload.document_ids) > 1:
        check_feature(db, user, "quality_advanced", project_id=project_id)
    run = quality_service.run_check(db, user, project_id,
                                    document_ids=payload.document_ids,
                                    category_id=payload.category_id, request=request)
    _, issues = quality_service.get_run(db, user, project_id, run.id)
    return QualityResultOut(run=QualityRunOut.model_validate(run),
                            issues=[QualityIssueOut.model_validate(i) for i in issues])


@router.get("/projects/{project_id}/quality/runs", response_model=list[QualityRunOut],
            summary="质量检查历史")
def quality_runs(project_id: str, limit: int = Query(20, ge=1, le=100),
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    return [QualityRunOut.model_validate(r) for r in
            quality_service.list_runs(db, user, project_id, limit)]


@router.get("/projects/{project_id}/quality/runs/{run_id}", response_model=QualityResultOut,
            summary="质量检查详情")
def quality_run_detail(project_id: str, run_id: str, db: Session = Depends(get_db),
                       user=Depends(get_current_user)):
    run, issues = quality_service.get_run(db, user, project_id, run_id)
    return QualityResultOut(run=QualityRunOut.model_validate(run),
                            issues=[QualityIssueOut.model_validate(i) for i in issues])


@router.get("/projects/{project_id}/quality/issues", response_model=list[QualityIssueOut],
            summary="质量问题列表")
def quality_issues(project_id: str, severity: str = "", status: str = "",
                   document_id: str = "", limit: int = Query(200, ge=1, le=500),
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    return [QualityIssueOut.model_validate(i) for i in quality_service.list_issues(
        db, user, project_id, severity=severity, status=status,
        document_id=document_id, limit=limit)]


@router.post("/projects/{project_id}/quality/issues/{issue_id}/resolve",
             response_model=QualityIssueOut, summary="标记质量问题已处理")
def resolve_quality_issue(project_id: str, issue_id: str, request: Request,
                          db: Session = Depends(get_db), user=Depends(get_current_user)):
    return QualityIssueOut.model_validate(
        quality_service.resolve_issue(db, user, project_id, issue_id, request=request))


@router.get("/projects/{project_id}/quality/summary", summary="项目质量问题汇总")
def quality_summary(project_id: str, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    data = quality_service.project_summary(db, user, project_id)
    latest = data["latest_run"]
    data["latest_run"] = (QualityRunOut.model_validate(latest).model_dump(mode="json")
                          if latest else None)
    return data


# ---------- 批量生成 ----------
@router.post("/projects/{project_id}/generation-jobs", response_model=GenerationJobOut,
             status_code=201, summary="创建批量生成任务")
def create_generation_job(project_id: str, payload: GenerationJobIn, request: Request,
                          background: BackgroundTasks, db: Session = Depends(get_db),
                          user=Depends(get_current_user)):
    from app.services.billing_service import check_feature
    from app.services.permission import check_project_access
    check_project_access(db, user, project_id, "editor")
    check_feature(db, user, "max_batch_generate", amount=payload.count, project_id=project_id)
    check_feature(db, user, "max_documents", amount=payload.count, project_id=project_id)
    job, created = generation_service.create_job(db, user, project_id, payload, request=request)
    if created:
        background.add_task(generation_service.run_job, job.id)
    return GenerationJobOut.model_validate(job)


@router.get("/projects/{project_id}/generation-jobs", response_model=list[GenerationJobOut],
            summary="批量生成任务列表")
def list_generation_jobs(project_id: str, limit: int = Query(50, ge=1, le=100),
                         db: Session = Depends(get_db), user=Depends(get_current_user)):
    return [GenerationJobOut.model_validate(j) for j in
            generation_service.list_jobs(db, user, project_id, limit)]


@router.get("/projects/{project_id}/generation-jobs/{job_id}",
            response_model=GenerationJobDetail, summary="批量生成任务详情")
def generation_job_detail(project_id: str, job_id: str, db: Session = Depends(get_db),
                          user=Depends(get_current_user)):
    job, items = generation_service.get_job(db, user, project_id, job_id)
    from app.schemas.product import GenerationItemOut
    return GenerationJobDetail(job=GenerationJobOut.model_validate(job),
                               items=[GenerationItemOut.model_validate(i) for i in items])


@router.post("/projects/{project_id}/generation-jobs/{job_id}/retry",
             response_model=GenerationJobOut, summary="重试批量生成失败项")
def retry_generation_job(project_id: str, job_id: str, request: Request,
                         background: BackgroundTasks, db: Session = Depends(get_db),
                         user=Depends(get_current_user)):
    job = generation_service.retry_failed(db, user, project_id, job_id, request=request)
    background.add_task(generation_service.run_job, job.id)
    return GenerationJobOut.model_validate(job)


# ---------- 批量导出 ----------
@router.post("/projects/{project_id}/export-batches", response_model=ExportBatchOut,
             status_code=201, summary="创建批量导出任务")
def create_export_batch(project_id: str, payload: ExportBatchIn, request: Request,
                        background: BackgroundTasks, db: Session = Depends(get_db),
                        user=Depends(get_current_user)):
    from app.services.billing_service import check_feature
    from app.services.permission import check_project_access
    check_project_access(db, user, project_id, "viewer")
    count = len(payload.document_ids or []) or 1
    check_feature(db, user, "max_batch_export", amount=count, project_id=project_id)
    batch, _ = export_batch_service.create_batch(db, user, project_id, payload, request=request)
    background.add_task(export_batch_service.run_batch, batch.id)
    return ExportBatchOut.model_validate(batch)


@router.get("/projects/{project_id}/export-batches", response_model=list[ExportBatchOut],
            summary="批量导出任务列表")
def list_export_batches(project_id: str, limit: int = Query(50, ge=1, le=100),
                        db: Session = Depends(get_db), user=Depends(get_current_user)):
    return [ExportBatchOut.model_validate(b) for b in
            export_batch_service.list_batches(db, user, project_id, limit)]


@router.get("/projects/{project_id}/export-batches/{batch_id}",
            response_model=ExportBatchOut, summary="批量导出任务详情")
def export_batch_detail(project_id: str, batch_id: str, db: Session = Depends(get_db),
                        user=Depends(get_current_user)):
    return ExportBatchOut.model_validate(
        export_batch_service.get_batch(db, user, project_id, batch_id))


@router.get("/projects/{project_id}/export-batches/{batch_id}/download",
            summary="下载批量导出 ZIP")
def download_export_batch(project_id: str, batch_id: str, db: Session = Depends(get_db),
                          user=Depends(get_current_user)):
    # 下载与创建同属导出行为：撤销 export 能力后必须立即失去下载权限，
    # 不能因为曾是 viewer 就永久持有已生成 ZIP 的访问权。
    batch = export_batch_service.get_batch(db, user, project_id, batch_id,
                                           capability="export")
    if batch.status not in {"completed", "partial_failed"} or not batch.file_path:
        from app.core.errors import err
        err(409, "EXPORT_BATCH_NOT_READY", "批量导出尚未完成")
    path = storage.path_for(batch.file_path)
    if not path.exists():
        from app.core.errors import err
        err(404, "EXPORT_BATCH_FILE_MISSING", "导出文件不存在")
    from starlette.background import BackgroundTask
    return FileResponse(path, filename=batch.file_name, media_type="application/zip",
                        background=BackgroundTask(storage.discard_materialized, path))


# ---------- Onboarding ----------
@router.get("/onboarding", response_model=OnboardingOut, summary="获取新手引导状态")
def get_onboarding(organization_id: Optional[str] = None, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return OnboardingOut(**product_ops_service.get_onboarding(db, user, organization_id))


@router.post("/onboarding/steps", response_model=OnboardingOut, summary="标记引导步骤")
def mark_onboarding(payload: OnboardingStepIn, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    return OnboardingOut(**product_ops_service.mark_step(
        db, user, payload.step, payload.completed, payload.organization_id))


# ---------- 运营统计 ----------
@router.get("/admin/analytics", summary="产品运营统计（系统管理员）")
def admin_analytics(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return product_ops_service.analytics(db, user)


# ---------- AI 建议 ----------
@router.post("/projects/{project_id}/documents/{document_id}/ai-suggestions",
             response_model=list[AiSuggestionOut], summary="生成 AI 填写建议（不写入）")
def create_ai_suggestions(project_id: str, document_id: str, payload: AiSuggestIn,
                          request: Request, db: Session = Depends(get_db),
                          user=Depends(get_current_user)):
    rows = ai_service.suggest(db, user, project_id, document_id, payload.fields,
                              request=request, request_id=payload.request_id)
    return [AiSuggestionOut.model_validate(r) for r in rows]


@router.get("/projects/{project_id}/documents/{document_id}/ai-suggestions",
            response_model=list[AiSuggestionOut], summary="AI 建议列表")
def list_ai_suggestions(project_id: str, document_id: str, db: Session = Depends(get_db),
                        user=Depends(get_current_user)):
    return [AiSuggestionOut.model_validate(r) for r in
            ai_service.list_suggestions(db, user, project_id, document_id)]


@router.post("/projects/{project_id}/ai-suggestions/{suggestion_id}/accept",
             response_model=AiSuggestionOut, summary="人工确认采纳 AI 建议")
def accept_ai_suggestion(project_id: str, suggestion_id: str, payload: AiDecisionIn,
                         request: Request, db: Session = Depends(get_db),
                         user=Depends(get_current_user)):
    return AiSuggestionOut.model_validate(ai_service.decide(
        db, user, project_id, suggestion_id, True, payload.value, payload.reason,
        request=request))


@router.post("/projects/{project_id}/ai-suggestions/{suggestion_id}/reject",
             response_model=AiSuggestionOut, summary="拒绝 AI 建议")
def reject_ai_suggestion(project_id: str, suggestion_id: str, payload: AiDecisionIn,
                         request: Request, db: Session = Depends(get_db),
                         user=Depends(get_current_user)):
    return AiSuggestionOut.model_validate(ai_service.decide(
        db, user, project_id, suggestion_id, False, None, payload.reason, request=request))
