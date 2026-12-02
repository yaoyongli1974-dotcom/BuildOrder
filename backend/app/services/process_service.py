"""v2.0 P2：施工工序服务。

职责：
- 工序 CRUD（项目内 code 唯一，缺省自动编号）；
- 依赖关系维护（自依赖拒绝、环检测）；
- 工序状态机：pending → in_progress → completed（paused/cancelled 旁路）；
- 开始/完成前置校验：未完成的前置工序默认阻断，需 force + reason 并留审计。
"""
from datetime import date
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.errors import err
from app.models.plan import DocumentPlanItem
from app.models.process import (
    DEPENDENCY_TYPES, PROCESS_STATUSES, ConstructionProcess, ProcessDependency,
    ProcessDocumentRule,
)
from app.models.structure import StructureNode
from app.models.user import User
from app.services.permission import check_project_access, check_project_writable


def _process(db: Session, process_id: str) -> ConstructionProcess:
    row = db.get(ConstructionProcess, process_id)
    if not row:
        err(404, "PROCESS_NOT_FOUND", "施工工序不存在")
    return row


def get_process(db: Session, user: User, process_id: str) -> ConstructionProcess:
    row = _process(db, process_id)
    check_project_access(db, user, row.project_id, "viewer")
    return row


def _validate_node(db: Session, project_id: str, node_id: Optional[str]) -> None:
    if not node_id:
        return
    node = db.get(StructureNode, node_id)
    if not node or node.project_id != project_id:
        err(400, "INVALID_STRUCTURE_NODE", "施工部位不属于该项目")


def _next_code(db: Session, project_id: str) -> str:
    seq = db.execute(
        select(func.count(ConstructionProcess.id)).where(
            ConstructionProcess.project_id == project_id)
    ).scalar_one()
    for i in range(seq + 1, seq + 1000):
        code = f"PRC-{i:03d}"
        exists = db.execute(
            select(ConstructionProcess.id).where(
                ConstructionProcess.project_id == project_id,
                ConstructionProcess.code == code)
        ).first()
        if not exists:
            return code
    err(409, "PROCESS_CODE_EXHAUSTED", "无法分配工序编号")


def list_processes(db: Session, user: User, project_id: str, *, status: str = "",
                   stage: str = "", node_id: str = "", search: str = "") -> list[ConstructionProcess]:
    check_project_access(db, user, project_id, "viewer")
    stmt = select(ConstructionProcess).where(ConstructionProcess.project_id == project_id)
    if status:
        stmt = stmt.where(ConstructionProcess.status == status)
    if stage:
        stmt = stmt.where(ConstructionProcess.stage == stage)
    if node_id:
        stmt = stmt.where(ConstructionProcess.structure_node_id == node_id)
    if search:
        like = f"%{search}%"
        stmt = stmt.where(ConstructionProcess.name.ilike(like) | ConstructionProcess.code.ilike(like))
    stmt = stmt.order_by(ConstructionProcess.sort_order, ConstructionProcess.created_at)
    return list(db.execute(stmt).scalars().all())


def create_process(db: Session, user: User, request: Request, project_id: str, payload) -> ConstructionProcess:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    _validate_node(db, project_id, payload.structure_node_id)
    code = (payload.code or "").strip() or _next_code(db, project_id)
    exists = db.execute(
        select(ConstructionProcess.id).where(
            ConstructionProcess.project_id == project_id, ConstructionProcess.code == code)
    ).first()
    if exists:
        err(409, "PROCESS_CODE_EXISTS", f"工序编号 {code} 已存在")
    data = payload.model_dump()
    data["code"] = code
    row = ConstructionProcess(project_id=project_id, created_by=user.id, **data)
    db.add(row)
    db.flush()
    record_audit(db, request, "process.create", "construction_process", row.id, project_id,
                 {"name": row.name, "code": row.code, "stage": row.stage})
    db.commit()
    db.refresh(row)
    return row


def update_process(db: Session, user: User, request: Request, process_id: str, payload) -> ConstructionProcess:
    row = _process(db, process_id)
    project = check_project_access(db, user, row.project_id, "editor")
    check_project_writable(project, user)
    data = payload.model_dump(exclude_unset=True)
    if "structure_node_id" in data:
        _validate_node(db, row.project_id, data["structure_node_id"])
    if data.get("code"):
        dup = db.execute(
            select(ConstructionProcess.id).where(
                ConstructionProcess.project_id == row.project_id,
                ConstructionProcess.code == data["code"],
                ConstructionProcess.id != row.id)
        ).first()
        if dup:
            err(409, "PROCESS_CODE_EXISTS", f"工序编号 {data['code']} 已存在")
    if data.get("status") and data["status"] not in PROCESS_STATUSES:
        err(422, "INVALID_PROCESS_STATUS", "非法的工序状态")
    for key, value in data.items():
        setattr(row, key, value)
    db.add(row)
    record_audit(db, request, "process.update", "construction_process", row.id, row.project_id,
                 {"changed": list(data.keys())})
    db.commit()
    db.refresh(row)
    return row


def delete_process(db: Session, user: User, request: Request, process_id: str) -> None:
    row = _process(db, process_id)
    project = check_project_access(db, user, row.project_id, "owner")
    check_project_writable(project, user)
    used = db.execute(
        select(DocumentPlanItem.id).where(DocumentPlanItem.process_id == process_id)
    ).first()
    if used:
        err(409, "PROCESS_IN_USE", "该工序已产生资料计划项，请先处理后删除")
    record_audit(db, request, "process.delete", "construction_process", row.id, row.project_id,
                 {"name": row.name})
    db.delete(row)
    db.commit()


def _dependencies(db: Session, process_id: str) -> list[ProcessDependency]:
    return list(db.execute(
        select(ProcessDependency).where(ProcessDependency.process_id == process_id)
    ).scalars().all())


def _reaches(db: Session, start_id: str, target_id: str) -> bool:
    """判断沿 depends_on 方向，start 是否能到达 target（用于环检测）。"""
    seen: set[str] = set()
    stack = [start_id]
    while stack:
        cur = stack.pop()
        if cur == target_id:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        for dep in _dependencies(db, cur):
            stack.append(dep.depends_on_process_id)
    return False


def list_dependencies(db: Session, user: User, process_id: str) -> list[ProcessDependency]:
    row = _process(db, process_id)
    check_project_access(db, user, row.project_id, "viewer")
    return _dependencies(db, process_id)


def add_dependency(db: Session, user: User, request: Request, process_id: str, payload) -> ProcessDependency:
    row = _process(db, process_id)
    project = check_project_access(db, user, row.project_id, "editor")
    check_project_writable(project, user)
    if payload.dependency_type not in DEPENDENCY_TYPES:
        err(422, "INVALID_DEPENDENCY_TYPE", "非法的依赖类型")
    if payload.depends_on_process_id == process_id:
        err(400, "SELF_DEPENDENCY", "工序不能依赖自身")
    predecessor = _process(db, payload.depends_on_process_id)
    if predecessor.project_id != row.project_id:
        err(400, "CROSS_PROJECT_DEPENDENCY", "不能跨项目建立工序依赖")
    if _reaches(db, payload.depends_on_process_id, process_id):
        err(400, "DEPENDENCY_CYCLE", "该依赖会形成循环")
    exists = db.execute(
        select(ProcessDependency.id).where(
            ProcessDependency.process_id == process_id,
            ProcessDependency.depends_on_process_id == payload.depends_on_process_id)
    ).first()
    if exists:
        err(409, "DEPENDENCY_EXISTS", "该依赖已存在")
    dep = ProcessDependency(process_id=process_id, **payload.model_dump())
    db.add(dep)
    db.flush()
    record_audit(db, request, "process.dependency.create", "process_dependency", dep.id,
                 row.project_id, {"depends_on": payload.depends_on_process_id,
                                  "type": payload.dependency_type})
    db.commit()
    db.refresh(dep)
    return dep


def remove_dependency(db: Session, user: User, request: Request, process_id: str, dep_id: str) -> None:
    row = _process(db, process_id)
    project = check_project_access(db, user, row.project_id, "editor")
    check_project_writable(project, user)
    dep = db.get(ProcessDependency, dep_id)
    if not dep or dep.process_id != process_id:
        err(404, "DEPENDENCY_NOT_FOUND", "依赖关系不存在")
    record_audit(db, request, "process.dependency.delete", "process_dependency", dep.id,
                 row.project_id, {"depends_on": dep.depends_on_process_id})
    db.delete(dep)
    db.commit()


def _blocking_predecessors(db: Session, process: ConstructionProcess) -> list[ConstructionProcess]:
    blocking = []
    for dep in _dependencies(db, process.id):
        if dep.dependency_type != "finish_to_start":
            continue
        pred = db.get(ConstructionProcess, dep.depends_on_process_id)
        if pred and pred.status != "completed":
            blocking.append(pred)
    return blocking


def start_process(db: Session, user: User, request: Request, process_id: str, *, force: bool,
                  reason: str) -> ConstructionProcess:
    row = _process(db, process_id)
    project = check_project_access(db, user, row.project_id, "editor")
    check_project_writable(project, user)
    if row.status in ("completed", "cancelled"):
        err(409, "PROCESS_NOT_STARTABLE", "已完成或已取消的工序不能开始")
    blocking = _blocking_predecessors(db, row)
    if blocking and not force:
        names = "、".join(p.name for p in blocking[:3])
        err(409, "PREDECESSOR_NOT_COMPLETED", f"前置工序未完成：{names}；如需强行开始请提供原因",
            details={"process_ids": [p.id for p in blocking]})
    row.status = "in_progress"
    row.actual_start_date = row.actual_start_date or date.today()
    if row.progress <= 0:
        row.progress = 1
    db.add(row)
    record_audit(db, request, "process.start", "construction_process", row.id, row.project_id,
                 {"forced": bool(blocking and force), "reason": reason,
                  "blocked_by": [p.id for p in blocking]})
    db.commit()
    db.refresh(row)
    return row


def complete_process(db: Session, user: User, request: Request, process_id: str, *, force: bool,
                     reason: str) -> ConstructionProcess:
    row = _process(db, process_id)
    project = check_project_access(db, user, row.project_id, "editor")
    check_project_writable(project, user)
    if row.status == "completed":
        return row
    if row.status == "pending" and not force:
        err(409, "PROCESS_NOT_STARTED", "工序尚未开始；如需直接完成请提供原因")
    row.status = "completed"
    row.progress = 100
    row.actual_end_date = date.today()
    db.add(row)
    record_audit(db, request, "process.complete", "construction_process", row.id, row.project_id,
                 {"reason": reason})
    db.commit()
    db.refresh(row)
    return row


# ------------------------------------------------------------------ 工序规则

def _rule(db: Session, rule_id: str) -> ProcessDocumentRule:
    row = db.get(ProcessDocumentRule, rule_id)
    if not row:
        err(404, "PROCESS_RULE_NOT_FOUND", "工序资料规则不存在")
    return row


def list_rules(db: Session, user: User, project_id: str, *, process_id: str = "",
               active: Optional[bool] = None) -> list[ProcessDocumentRule]:
    check_project_access(db, user, project_id, "viewer")
    stmt = select(ProcessDocumentRule).where(ProcessDocumentRule.project_id == project_id)
    if process_id:
        stmt = stmt.where(ProcessDocumentRule.process_id == process_id)
    if active is not None:
        stmt = stmt.where(ProcessDocumentRule.active == active)
    stmt = stmt.order_by(ProcessDocumentRule.priority.desc(),
                         ProcessDocumentRule.created_at)
    return list(db.execute(stmt).scalars().all())


def create_rule(db: Session, user: User, request: Request, project_id: str, payload) -> ProcessDocumentRule:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    if payload.process_id:
        proc = _process(db, payload.process_id)
        if proc.project_id != project_id:
            err(400, "CROSS_PROJECT_RULE", "规则关联的工序不属于该项目")
    row = ProcessDocumentRule(project_id=project_id, created_by=user.id, **payload.model_dump())
    db.add(row)
    db.flush()
    record_audit(db, request, "process.rule.create", "process_document_rule", row.id,
                 project_id, {"category_code": row.category_code, "trigger": row.trigger})
    db.commit()
    db.refresh(row)
    return row


def update_rule(db: Session, user: User, request: Request, rule_id: str, payload) -> ProcessDocumentRule:
    row = _rule(db, rule_id)
    project = check_project_access(db, user, row.project_id, "editor")
    check_project_writable(project, user)
    data = payload.model_dump(exclude_unset=True)
    if data.get("process_id"):
        proc = _process(db, data["process_id"])
        if proc.project_id != row.project_id:
            err(400, "CROSS_PROJECT_RULE", "规则关联的工序不属于该项目")
    for key, value in data.items():
        setattr(row, key, value)
    db.add(row)
    record_audit(db, request, "process.rule.update", "process_document_rule", row.id,
                 row.project_id, {"changed": list(data.keys())})
    db.commit()
    db.refresh(row)
    return row


def delete_rule(db: Session, user: User, request: Request, rule_id: str) -> None:
    row = _rule(db, rule_id)
    project = check_project_access(db, user, row.project_id, "editor")
    check_project_writable(project, user)
    record_audit(db, request, "process.rule.delete", "process_document_rule", row.id,
                 row.project_id, {"category_code": row.category_code})
    db.delete(row)
    db.commit()
