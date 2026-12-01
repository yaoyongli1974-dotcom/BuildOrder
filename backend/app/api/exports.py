from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.export import ExportJob
from app.schemas.export import ExportOut
from app.services import export_service
from app.services.permission import get_document_access, check_project_access, check_project_permission
from app.services.storage import storage

router = APIRouter(tags=["导入导出"])


@router.post("/documents/{document_id}/export/xlsx", response_model=ExportOut, status_code=201, summary="导出 XLSX")
def export_xlsx(document_id: str, request: Request, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    from sqlalchemy import select
    from app.models.document import DocumentData
    from app.models.template import TemplateVersion
    doc, project = get_document_access(db, user, document_id)
    check_project_permission(db, user, doc.project_id, "export")
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    ver = db.get(TemplateVersion, doc.template_version_id)
    if dd is None or ver is None:
        err(500, "EXPORT_DATA_MISSING", "资料数据不完整，无法导出 XLSX")
    job = export_service.export_xlsx(db, user, doc, dd, ver, request)
    return ExportOut.model_validate(job)


@router.post("/documents/{document_id}/export/pdf", response_model=ExportOut, status_code=201, summary="生成 PDF")
def export_pdf(document_id: str, request: Request, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    from sqlalchemy import select
    from app.models.document import DocumentData
    doc, project = get_document_access(db, user, document_id)
    check_project_permission(db, user, doc.project_id, "export")
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    from app.models.template import TemplateVersion
    from app.models.project import Project
    ver = db.get(TemplateVersion, doc.template_version_id)
    project = db.get(Project, doc.project_id)
    if dd is None or ver is None or project is None:
        err(500, "EXPORT_DATA_MISSING", "资料数据不完整，无法生成 PDF")
    job = export_service.export_pdf(db, user, doc, dd, ver, project, request)
    return ExportOut.model_validate(job)


@router.get("/exports/{export_id}", summary="下载导出文件")
def download_export(export_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    job = db.get(ExportJob, export_id)
    if not job:
        err(404, "EXPORT_NOT_FOUND", "导出记录不存在")
    check_project_access(db, user, job.project_id)
    if job.status != "done":
        err(409, "EXPORT_NOT_READY", "导出尚未完成")
    path = storage.path_for(job.file_path)
    media = "application/pdf" if job.export_type == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    from starlette.background import BackgroundTask
    return FileResponse(path, filename=job.file_name, media_type=media,
                        background=BackgroundTask(storage.discard_materialized, path))
