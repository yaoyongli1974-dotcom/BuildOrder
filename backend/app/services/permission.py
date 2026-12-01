from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import err
from app.models.project import Project, ProjectMember
from app.models.document import Document

ROLE_RANK = {"viewer": 1, "editor": 2, "owner": 3}


def get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        err(404, "PROJECT_NOT_FOUND", "工程项目不存在")
    return project


def membership_role(db: Session, user, project_id: str) -> str | None:
    if getattr(user, "role", None) == "system_admin":
        return "system_admin"
    row = db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user.id
        )
    ).scalar_one_or_none()
    return row.role if row else None


def check_project_access(db: Session, user, project_id: str, min_role: str = "viewer") -> Project:
    """逐项校验身份、项目归属与操作权限，防止通过修改项目ID越权。"""
    project = get_project_or_404(db, project_id)
    role = membership_role(db, user, project_id)
    if role is None:
        err(403, "PROJECT_FORBIDDEN", "非项目成员无权访问该项目资料")
    if role != "system_admin" and ROLE_RANK.get(role, 0) < ROLE_RANK.get(min_role, 99):
        err(403, "INSUFFICIENT_ROLE", "当前项目角色无权执行该操作")
    return project


def check_project_writable(project: Project, user) -> None:
    """归档项目默认只读；系统管理员可特殊修改（调用方需记录审计）。"""
    if project.status == "archived" and getattr(user, "role", None) != "system_admin":
        err(409, "PROJECT_ARCHIVED", "归档项目为只读状态")


def get_document_or_404(db: Session, document_id: str) -> Document:
    doc = db.get(Document, document_id)
    if not doc:
        err(404, "DOCUMENT_NOT_FOUND", "资料不存在")
    return doc


def get_document_access(db: Session, user, document_id: str, min_role: str = "viewer") -> tuple[Document, Project]:
    doc = get_document_or_404(db, document_id)
    project = check_project_access(db, user, doc.project_id, min_role)
    return doc, project
