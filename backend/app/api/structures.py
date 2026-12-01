from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.document import Document
from app.models.structure import StructureNode
from app.schemas.common import MessageOut
from app.schemas.structure import ReorderIn, StructureNodeIn, StructureNodeOut
from app.services.document_service import build_structure_tree
from app.services.permission import check_project_access, check_project_writable

router = APIRouter(tags=["工程结构"])


@router.get("/projects/{project_id}/structure", response_model=list[StructureNodeOut], summary="工程结构树")
def get_structure(project_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    check_project_access(db, user, project_id)
    counts = dict(db.execute(
        select(StructureNode.id, func.count(Document.id))
        .join(Document, Document.structure_node_id == StructureNode.id, isouter=True)
        .where(StructureNode.project_id == project_id)
        .group_by(StructureNode.id)
    ).all())
    return build_structure_tree(db, project_id, counts)


@router.post("/projects/{project_id}/structure", response_model=StructureNodeOut, status_code=201, summary="新建结构节点")
def create_node(project_id: str, payload: StructureNodeIn, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    if payload.parent_id:
        parent = db.get(StructureNode, payload.parent_id)
        if not parent or parent.project_id != project_id:
            err(400, "INVALID_PARENT", "父节点不属于该项目")
    node = StructureNode(project_id=project_id, **payload.model_dump())
    db.add(node)
    record_audit(db, request, "structure.create", "structure_node", node.id, project_id,
                 {"name": node.name, "type": node.node_type})
    db.commit()
    db.refresh(node)
    return StructureNodeOut.model_validate(node)


@router.patch("/structure/{node_id}", response_model=StructureNodeOut, summary="修改结构节点")
def update_node(node_id: str, payload: StructureNodeIn, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    node = db.get(StructureNode, node_id)
    if not node:
        err(404, "NODE_NOT_FOUND", "结构节点不存在")
    project = check_project_access(db, user, node.project_id, "editor")
    check_project_writable(project, user)
    data = payload.model_dump(exclude_unset=True)
    if data.get("parent_id") == node.id:
        err(400, "INVALID_PARENT", "节点不能以自身为父节点")
    if data.get("parent_id"):
        parent = db.get(StructureNode, data["parent_id"])
        if not parent or parent.project_id != node.project_id:
            err(400, "INVALID_PARENT", "父节点不属于该项目")
        cur = parent
        while cur:
            if cur.id == node.id:
                err(400, "CYCLE", "不能将节点移动到自己的子节点下")
            cur = db.get(StructureNode, cur.parent_id) if cur.parent_id else None
    for k, v in data.items():
        setattr(node, k, v)
    db.add(node)
    record_audit(db, request, "structure.update", "structure_node", node.id, node.project_id,
                 {"changed_fields": list(data.keys())})
    db.commit()
    db.refresh(node)
    return StructureNodeOut.model_validate(node)


@router.delete("/structure/{node_id}", response_model=MessageOut, summary="删除结构节点")
def delete_node(node_id: str, request: Request, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    node = db.get(StructureNode, node_id)
    if not node:
        err(404, "NODE_NOT_FOUND", "结构节点不存在")
    project = check_project_access(db, user, node.project_id, "owner")
    check_project_writable(project, user)
    count = db.execute(select(func.count(Document.id)).where(Document.structure_node_id == node.id)).scalar_one()
    if count:
        err(409, "NODE_HAS_DOCUMENTS", f"该节点关联 {count} 份资料，请先移动资料")
    record_audit(db, request, "structure.delete", "structure_node", node.id, node.project_id,
                 {"name": node.name})
    db.delete(node)
    db.commit()
    return MessageOut(message="结构节点已删除")


@router.post("/projects/{project_id}/structure/reorder", response_model=list[StructureNodeOut], summary="结构排序")
def reorder(project_id: str, payload: ReorderIn, request: Request,
            db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    nodes = {n.id: n for n in db.execute(
        select(StructureNode).where(StructureNode.project_id == project_id)).scalars().all()}
    for i, nid in enumerate(payload.node_ids):
        if nid in nodes:
            nodes[nid].sort_order = i
            db.add(nodes[nid])
    record_audit(db, request, "structure.reorder", "project", project_id, project_id,
                 {"count": len(payload.node_ids)})
    db.commit()
    return build_structure_tree(db, project_id)
