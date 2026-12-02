from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import err
from app.models.project import Project, ProjectMember
from app.models.document import Document

ROLE_RANK = {"viewer": 1, "reviewer": 2, "editor": 3, "owner": 4}
CAPABILITIES = ("read", "edit", "review", "export", "manage")
DEFAULT_CAPABILITIES = {
    "viewer": {"read", "export"},
    "reviewer": {"read", "export", "review"},
    "editor": {"read", "edit", "review", "export"},
    "owner": {"read", "edit", "review", "export", "manage"},
}


def get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        err(404, "PROJECT_NOT_FOUND", "工程项目不存在")
    return project


def _member_row(db: Session, user, project_id: str) -> ProjectMember | None:
    return db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user.id
        )
    ).scalar_one_or_none()


def membership_role(db: Session, user, project_id: str) -> str | None:
    if getattr(user, "role", None) == "system_admin":
        return "system_admin"
    row = _member_row(db, user, project_id)
    return row.role if row else None


def member_capabilities(row: ProjectMember | None, role: str | None = None) -> set[str]:
    if role == "system_admin":
        return set(CAPABILITIES)
    base = set(DEFAULT_CAPABILITIES.get(row.role if row else (role or ""), set()))
    if row and isinstance(row.permissions, dict):
        for capability in CAPABILITIES:
            if capability in row.permissions:
                if bool(row.permissions[capability]):
                    base.add(capability)
                else:
                    base.discard(capability)
    return base


def check_project_access(db: Session, user, project_id: str, min_role: str = "viewer") -> Project:
    """逐项校验身份、组织归属、项目归属、角色下限与成员级能力。"""
    project = get_project_or_404(db, project_id)
    row = _member_row(db, user, project_id)
    role = "system_admin" if getattr(user, "role", None) == "system_admin" else (row.role if row else None)
    if role is None:
        err(403, "PROJECT_FORBIDDEN", "非项目成员无权访问该项目资料")
    if project.organization_id and role != "system_admin":
        from app.services.organization_service import org_role
        if org_role(db, user, project.organization_id) is None:
            err(403, "ORGANIZATION_FORBIDDEN", "该项目属于其他企业组织，禁止跨组织访问")
    if role != "system_admin":
        if ROLE_RANK.get(role, 0) < ROLE_RANK.get(min_role, 99):
            err(403, "INSUFFICIENT_ROLE", "当前项目角色无权执行该操作")
        # 角色下限通过后，继续执行成员级能力覆盖（read/edit/review/manage）。
        required = {"viewer": "read", "reviewer": "review", "editor": "edit", "owner": "manage"}.get(min_role)
        if required and required not in member_capabilities(row):
            err(403, "INSUFFICIENT_PERMISSION", f"当前项目成员缺少 {required} 权限")
    return project


def require_capability(db: Session, user, project_id: str, capability: str) -> None:
    """仅校验成员级能力，不重复做项目/组织归属校验（供统一守卫复用）。"""
    if capability not in CAPABILITIES:
        err(500, "INVALID_CAPABILITY", "未知权限能力")
    if getattr(user, "role", None) == "system_admin":
        return
    row = _member_row(db, user, project_id)
    if capability not in member_capabilities(row):
        err(403, "INSUFFICIENT_PERMISSION", f"当前项目成员缺少 {capability} 权限")


def check_project_permission(db: Session, user, project_id: str,
                             capability: str) -> Project:
    if capability not in CAPABILITIES:
        err(500, "INVALID_CAPABILITY", "未知权限能力")
    project = check_project_access(db, user, project_id)
    require_capability(db, user, project_id, capability)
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
