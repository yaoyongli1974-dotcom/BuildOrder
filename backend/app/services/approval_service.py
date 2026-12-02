"""v2.0 P4：资料审核链、整改与业务签认服务。

四步链：编制自检 → 项目技术负责人 → 监理 → 建设代表。
规则：
- 只能提交 status=completed 的资料；
- 退回后重提 round+1，旧轮次任务作废（cancelled）；
- 只允许最小未完成步骤的受理人（或项目 owner / 系统管理员）决策；
- 内容在审核/通过后发生变化 → stale_review=True，阻断后续审批；
- 签认只代表业务确认（business_confirm），不是电子签名法意义上的可靠电子签名；
- 编制人不得自审、不得自签。
"""
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import Document, DocumentVersion
from app.models.plan import DocumentPlanItem
from app.models.project import Project, ProjectMember
from app.models.quality import (
    APPROVAL_DECISIONS, APPROVAL_STATUSES, SIGNATURE_KINDS,
    ApprovalRecord, ApprovalTask, SignatureRecord,
)
from app.models.user import User
from app.services.permission import check_project_access, check_project_writable

CHAIN: tuple[tuple[str, str], ...] = (
    ("self_check", "编制自检"),
    ("project_review", "项目技术负责人"),
    ("supervisor", "监理"),
    ("client", "建设代表"),
)
ROLES = {role for role, _ in CHAIN}
ACTIVE_STATUSES = ("pending", "in_progress")
WORKFLOW_LOCKED = ("submitted", "reviewing", "approved")


# ------------------------------------------------------------------ 通用
def _document(db: Session, user, document_id: str, role: str = "viewer"):
    doc = db.get(Document, document_id)
    if not doc:
        err(404, "DOCUMENT_NOT_FOUND", "资料不存在")
    project = check_project_access(db, user, doc.project_id, role)
    return doc, project


def _is_manager(db: Session, user: User, project: Project) -> bool:
    if user.role == "system_admin" or project.owner_id == user.id:
        return True
    member = db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == user.id)
    ).scalars().first()
    return bool(member and member.role == "owner")


def _current_version(db: Session, doc: Document) -> Optional[DocumentVersion]:
    return db.execute(
        select(DocumentVersion).where(DocumentVersion.document_id == doc.id)
        .order_by(DocumentVersion.version.desc())
    ).scalars().first()


def _current_round(db: Session, doc: Document) -> int:
    value = db.execute(
        select(func.max(ApprovalTask.round)).where(ApprovalTask.document_id == doc.id)
    ).scalar()
    return int(value or 0)


# ------------------------------------------------------------------ 提交/撤回
def submit(db: Session, user, request: Request, document_id: str, payload) -> Document:
    doc, project = _document(db, user, document_id, "editor")
    check_project_writable(project, user)

    if doc.status != "completed":
        err(409, "DOCUMENT_NOT_SUBMITTABLE", "只有已完成编制的资料可以提交审核")
    if doc.workflow_state in ("submitted", "reviewing"):
        err(409, "DOCUMENT_ALREADY_SUBMITTED", "该资料已在审核中")

    steps = [(s.role, s.assignee_id) for s in (payload.steps or [])]
    if not steps:
        steps = [(role, doc.created_by if role == "self_check" else None) for role, _ in CHAIN]
    else:
        steps = [(role, assignee or (doc.created_by if role == "self_check" else None))
                 for role, assignee in steps]
    roles = [role for role, _ in steps]
    if len(set(roles)) != len(roles):
        err(422, "DUPLICATE_APPROVAL_STEP", "审核步骤角色不能重复")
    for role in roles:
        if role not in ROLES:
            err(422, "INVALID_APPROVAL_ROLE", f"未知审核角色：{role}")
    for role, assignee in steps:
        if assignee and role != "self_check" and assignee == doc.created_by:
            err(403, "SELF_REVIEW_FORBIDDEN", "编制人不能审核自己编制的资料")

    version = _current_version(db, doc)
    round_no = _current_round(db, doc) + 1
    due_at = None
    if payload.due_days:
        due_at = datetime.utcnow() + timedelta(days=payload.due_days)

    for index, (role, assignee) in enumerate(steps, start=1):
        db.add(ApprovalTask(
            project_id=doc.project_id,
            document_id=doc.id,
            document_version_id=version.id if version else None,
            step_no=index,
            step_role=role,
            assignee_id=assignee,
            status="in_progress" if index == 1 else "pending",
            round=round_no,
            due_at=due_at,
            comment="",
        ))

    doc.status = "reviewing"
    doc.workflow_state = "submitted"
    doc.stale_review = False
    db.add(doc)
    record_audit(db, request, "document.submit", "document", doc.id, doc.project_id,
                 {"round": round_no, "steps": roles, "comment": payload.comment})
    db.commit()
    db.refresh(doc)
    return doc


def withdraw(db: Session, user, request: Request, document_id: str, payload) -> Document:
    doc, project = _document(db, user, document_id, "editor")
    check_project_writable(project, user)
    if doc.workflow_state not in ("submitted", "reviewing"):
        err(409, "DOCUMENT_NOT_IN_REVIEW", "该资料不在审核中")
    if doc.created_by != user.id and not _is_manager(db, user, project):
        err(403, "WITHDRAW_FORBIDDEN", "只有提交人或项目负责人可以撤回")

    round_no = _current_round(db, doc)
    approved = db.execute(
        select(func.count(ApprovalRecord.id)).where(
            ApprovalRecord.round == round_no,
            ApprovalRecord.decision == "approved")
    ).scalar() or 0
    if approved:
        err(409, "APPROVAL_IN_PROGRESS", "已有步骤通过审核，不能撤回；请走退回流程")

    tasks = db.execute(
        select(ApprovalTask).where(
            ApprovalTask.document_id == doc.id,
            ApprovalTask.round == round_no,
            ApprovalTask.status.in_(ACTIVE_STATUSES))
    ).scalars().all()
    for task in tasks:
        task.status = "cancelled"
        db.add(task)

    doc.status = "completed"
    doc.workflow_state = "withdrawn"
    db.add(doc)
    record_audit(db, request, "document.withdraw", "document", doc.id, doc.project_id,
                 {"round": round_no, "reason": payload.reason})
    db.commit()
    db.refresh(doc)
    return doc


# ------------------------------------------------------------------ 决策
def _sync_plan_item(db: Session, doc: Document, status: str) -> None:
    """资料审核结果回写计划项，保持台账口径与审核一致。"""
    if not getattr(doc, "plan_item_id", None):
        return
    item = db.get(DocumentPlanItem, doc.plan_item_id)
    if not item or item.status in ("waived", "not_applicable"):
        return
    item.status = status
    db.add(item)


def decide(db: Session, user, request: Request, task_id: str, payload) -> ApprovalTask:
    task = db.get(ApprovalTask, task_id)
    if not task:
        err(404, "APPROVAL_TASK_NOT_FOUND", "审核任务不存在")
    doc, project = _document(db, user, task.document_id, "reviewer")
    check_project_writable(project, user)

    if payload.decision not in APPROVAL_DECISIONS:
        err(422, "INVALID_DECISION", "审核结论只能是 approved 或 returned")
    if task.status not in ACTIVE_STATUSES:
        err(409, "APPROVAL_TASK_NOT_PENDING", "该审核任务已处理")
    if task.assignee_id and task.assignee_id != user.id and not _is_manager(db, user, project):
        err(403, "APPROVAL_NOT_ASSIGNEE", "只有该步骤受理人可以审核")
    if doc.stale_review:
        err(409, "REVIEW_STALE_VERSION", "审核期间资料内容已变更，请重新提交")

    earlier = db.execute(
        select(func.count(ApprovalTask.id)).where(
            ApprovalTask.document_id == doc.id,
            ApprovalTask.round == task.round,
            ApprovalTask.step_no < task.step_no,
            ApprovalTask.status.in_(ACTIVE_STATUSES))
    ).scalar() or 0
    if earlier:
        err(409, "APPROVAL_OUT_OF_ORDER", "前序审核步骤尚未完成")

    version = _current_version(db, doc)
    if task.document_version_id and version and task.document_version_id != version.id:
        err(409, "REVIEW_STALE_VERSION", "资料版本已变化，请重新提交审核")

    task.status = payload.decision
    task.comment = payload.comment
    task.completed_at = utcnow()
    db.add(task)
    db.add(ApprovalRecord(
        task_id=task.id,
        decision=payload.decision,
        comment=payload.comment,
        decided_by=user.id,
        decided_at=utcnow(),
        document_version_id=version.id if version else task.document_version_id,
        round=task.round,
    ))

    if payload.decision == "returned":
        db.flush()
        pending = db.execute(
            select(ApprovalTask).where(
                ApprovalTask.document_id == doc.id,
                ApprovalTask.round == task.round,
                ApprovalTask.status.in_(ACTIVE_STATUSES))
        ).scalars().all()
        for row in pending:
            row.status = "cancelled"
            db.add(row)
        doc.status = "editing"
        doc.workflow_state = "returned"
        _sync_plan_item(db, doc, "in_progress")
    else:
        nxt = db.execute(
            select(ApprovalTask).where(
                ApprovalTask.document_id == doc.id,
                ApprovalTask.round == task.round,
                ApprovalTask.step_no == task.step_no + 1)
        ).scalars().first()
        if nxt:
            nxt.status = "in_progress"
            db.add(nxt)
            doc.workflow_state = "reviewing"
        else:
            doc.status = "approved"
            doc.workflow_state = "approved"
            _sync_plan_item(db, doc, "approved")

    db.add(doc)
    record_audit(db, request, "document.approval.decide", "document", doc.id, doc.project_id,
                 {"task_id": task.id, "step_no": task.step_no, "decision": payload.decision,
                  "round": task.round})
    db.commit()
    db.refresh(task)
    return task


def document_approvals(db: Session, user, document_id: str) -> dict:
    doc, _ = _document(db, user, document_id)
    tasks = list(db.execute(
        select(ApprovalTask).where(ApprovalTask.document_id == doc.id)
        .order_by(ApprovalTask.round.desc(), ApprovalTask.step_no)
    ).scalars().all())
    records = list(db.execute(
        select(ApprovalRecord).where(
            ApprovalRecord.task_id.in_([t.id for t in tasks] or [""]))
        .order_by(ApprovalRecord.decided_at.desc())
    ).scalars().all())
    signatures = list(db.execute(
        select(SignatureRecord).where(SignatureRecord.document_id == doc.id)
        .order_by(SignatureRecord.signed_at.desc())
    ).scalars().all())
    return {
        "document_id": doc.id,
        "document_status": doc.status,
        "workflow_state": doc.workflow_state,
        "stale_review": bool(doc.stale_review),
        "round": _current_round(db, doc),
        "tasks": tasks,
        "records": records,
        "signatures": signatures,
    }


# ------------------------------------------------------------------ 任务列表
def _task_details(db: Session, tasks: list[ApprovalTask]) -> list[dict]:
    if not tasks:
        return []
    doc_ids = {t.document_id for t in tasks}
    project_ids = {t.project_id for t in tasks}
    docs = {
        d.id: d for d in db.execute(
            select(Document).where(Document.id.in_(doc_ids))
        ).scalars().all()
    }
    projects = {
        p.id: p for p in db.execute(
            select(Project).where(Project.id.in_(project_ids))
        ).scalars().all()
    }
    out = []
    for task in tasks:
        doc = docs.get(task.document_id)
        project = projects.get(task.project_id)
        out.append({
            "id": task.id,
            "project_id": task.project_id,
            "project_name": project.name if project else "",
            "document_id": task.document_id,
            "document_title": doc.title if doc else "",
            "document_status": doc.status if doc else "",
            "step_no": task.step_no,
            "step_role": task.step_role,
            "assignee_id": task.assignee_id,
            "status": task.status,
            "round": task.round,
            "due_at": task.due_at,
            "created_at": task.created_at,
        })
    return out


def project_tasks(db: Session, user, project_id: str, status: str = "") -> list[dict]:
    check_project_access(db, user, project_id)
    stmt = select(ApprovalTask).where(ApprovalTask.project_id == project_id)
    if status:
        stmt = stmt.where(ApprovalTask.status == status)
    tasks = list(db.execute(
        stmt.order_by(ApprovalTask.created_at.desc()).limit(200)
    ).scalars().all())
    return _task_details(db, tasks)


def my_tasks(db: Session, user) -> list[dict]:
    tasks = list(db.execute(
        select(ApprovalTask).where(
            ApprovalTask.assignee_id == user.id,
            ApprovalTask.status.in_(ACTIVE_STATUSES))
        .order_by(ApprovalTask.created_at.asc()).limit(200)
    ).scalars().all())
    if not tasks:
        return []
    # 仅保留仍有权限访问的项目
    allowed = []
    for task in tasks:
        try:
            check_project_access(db, user, task.project_id, "reviewer")
            allowed.append(task)
        except Exception:  # noqa: BLE001 - 无权限的项目直接跳过
            continue
    return _task_details(db, allowed)


# ------------------------------------------------------------------ 签认
def sign(db: Session, user, request: Request, document_id: str, payload) -> SignatureRecord:
    doc, project = _document(db, user, document_id, "reviewer")
    check_project_writable(project, user)
    if doc.status != "approved" or doc.workflow_state != "approved":
        err(409, "DOCUMENT_NOT_APPROVED", "只有审核通过的资料可以签认")
    if doc.created_by == user.id:
        err(403, "SELF_SIGN_FORBIDDEN", "编制人不能签认自己编制的资料")
    if doc.stale_review:
        err(409, "REVIEW_STALE_VERSION", "资料内容已变更，需重新审核后再签认")

    version = _current_version(db, doc)
    if not version:
        err(409, "DOCUMENT_VERSION_MISSING", "资料缺少版本记录，无法签认")

    exists = db.execute(
        select(SignatureRecord.id).where(
            SignatureRecord.document_id == doc.id,
            SignatureRecord.document_version_id == version.id,
            SignatureRecord.revoked_at.is_(None))
    ).first()
    if exists:
        err(409, "SIGNATURE_EXISTS", "该版本已签认")

    member = db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.user_id == user.id)
    ).scalars().first()
    row = SignatureRecord(
        project_id=doc.project_id,
        document_id=doc.id,
        document_version_id=version.id,
        signer_id=user.id,
        signer_role=payload.signer_role or (member.role if member else ""),
        signer_name=payload.signer_name or user.full_name or user.username,
        signed_at=utcnow(),
        signature_kind="business_confirm",
        evidence=payload.evidence or {},
    )
    db.add(row)
    db.flush()
    record_audit(db, request, "document.sign", "document", doc.id, doc.project_id,
                 {"signature_id": row.id, "version_id": version.id,
                  "kind": row.signature_kind})
    db.commit()
    db.refresh(row)
    return row


def revoke_signature(db: Session, user, request: Request, signature_id: str,
                     reason: str) -> SignatureRecord:
    row = db.get(SignatureRecord, signature_id)
    if not row:
        err(404, "SIGNATURE_NOT_FOUND", "签认记录不存在")
    doc, project = _document(db, user, row.document_id, "reviewer")
    check_project_writable(project, user)
    if row.revoked_at:
        err(409, "SIGNATURE_ALREADY_REVOKED", "该签认已作废")
    if row.signer_id != user.id and not _is_manager(db, user, project):
        err(403, "REVOKE_FORBIDDEN", "只有签认人或项目负责人可以作废签认")
    row.revoked_at = utcnow()
    row.revoked_by = user.id
    row.revoke_reason = reason
    db.add(row)
    record_audit(db, request, "document.sign.revoke", "document", doc.id, doc.project_id,
                 {"signature_id": row.id, "reason": reason})
    db.commit()
    db.refresh(row)
    return row


def mark_stale_if_locked(db: Session, doc: Document) -> None:
    """资料在审核中/已通过后内容变化，标记审核结果失效。"""
    if doc.workflow_state in WORKFLOW_LOCKED:
        doc.stale_review = True
        db.add(doc)
