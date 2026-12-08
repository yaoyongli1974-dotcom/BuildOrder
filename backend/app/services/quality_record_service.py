"""v2.0 P4：质量验收台账服务（检验批/材料/试验/验收）。"""
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import Document
from app.models.inspection_lot import InspectionLotItem
from app.models.project import Project
from app.models.quality import (
    ACCEPTANCE_CONCLUSIONS, ACCEPTANCE_TYPES, INSPECTION_CONCLUSIONS,
    MATERIAL_RECHECK_RESULTS, TEST_RESULTS,
    AcceptanceRecord, InspectionBatch, MaterialRecord, TestRecord,
)
from app.models.structure import StructureNode
from app.services.permission import check_project_access, check_project_writable



def _check_lot_item(db: Session, lot_item_id: Optional[str]) -> Optional[InspectionLotItem]:
    """检验批库条目不存在时拒绝挂接；空值表示不挂接。"""
    if not lot_item_id:
        return None
    row = db.get(InspectionLotItem, lot_item_id)
    if row is None:
        err(404, "INSPECTION_LOT_ITEM_NOT_FOUND", "检验批库条目不存在")
    return row

def _project(db: Session, user, project_id: str, role: str = "viewer") -> Project:
    project = check_project_access(db, user, project_id, role)
    return project


def _writable(db: Session, user, project_id: str, role: str = "editor") -> Project:
    project = _project(db, user, project_id, role)
    check_project_writable(project, user)
    return project


def _check_node(db: Session, project_id: str, node_id: Optional[str]) -> None:
    if not node_id:
        return
    node = db.get(StructureNode, node_id)
    if not node or node.project_id != project_id:
        err(400, "INVALID_STRUCTURE_NODE", "施工部位不属于该工程")


def _check_document(db: Session, project_id: str, document_id: Optional[str]) -> None:
    if not document_id:
        return
    doc = db.get(Document, document_id)
    if not doc or doc.project_id != project_id:
        err(400, "INVALID_SOURCE_DOCUMENT", "来源资料不属于该工程")


# ------------------------------------------------------------------ 检验批
def _batch(db: Session, project_id: str, batch_id: str) -> InspectionBatch:
    row = db.get(InspectionBatch, batch_id)
    if not row or row.project_id != project_id:
        err(404, "INSPECTION_BATCH_NOT_FOUND", "检验批不存在")
    return row


def _next_batch_no(db: Session, project_id: str) -> str:
    count = db.execute(
        select(func.count(InspectionBatch.id)).where(InspectionBatch.project_id == project_id)
    ).scalar() or 0
    for i in range(int(count) + 1, int(count) + 10000):
        candidate = f"IB-{i:03d}"
        exists = db.execute(
            select(InspectionBatch.id).where(
                InspectionBatch.project_id == project_id,
                InspectionBatch.batch_no == candidate)
        ).first()
        if not exists:
            return candidate
    return f"IB-{int(utcnow().timestamp())}"


def list_batches(db: Session, user, project_id: str, *, conclusion: Optional[str] = None,
                 node_id: Optional[str] = None, keyword: str = "") -> list[InspectionBatch]:
    _project(db, user, project_id)
    stmt = select(InspectionBatch).where(InspectionBatch.project_id == project_id)
    if conclusion:
        stmt = stmt.where(InspectionBatch.conclusion == conclusion)
    if node_id:
        stmt = stmt.where(InspectionBatch.structure_node_id == node_id)
    if keyword:
        stmt = stmt.where(InspectionBatch.batch_no.ilike(f"%{keyword}%"))
    return list(db.execute(stmt.order_by(InspectionBatch.created_at.desc())).scalars().all())


def create_batch(db: Session, user, request: Request, project_id: str, payload) -> InspectionBatch:
    _writable(db, user, project_id)
    _check_node(db, project_id, payload.structure_node_id)
    _check_document(db, project_id, payload.source_document_id)
    lot_item = _check_lot_item(db, getattr(payload, "inspection_lot_item_id", None))
    batch_no = (payload.batch_no or "").strip() or _next_batch_no(db, project_id)
    exists = db.execute(
        select(InspectionBatch.id).where(
            InspectionBatch.project_id == project_id,
            InspectionBatch.batch_no == batch_no)
    ).first()
    if exists:
        err(409, "INSPECTION_BATCH_EXISTS", "检验批编号已存在")
    row = InspectionBatch(
        project_id=project_id,
        structure_node_id=payload.structure_node_id,
        batch_no=batch_no,
        subitem_code=payload.subitem_code,
        quantity=payload.quantity,
        unit=payload.unit,
        inspection_date=payload.inspection_date,
        source_document_id=payload.source_document_id,
        inspection_lot_item_id=lot_item.id if lot_item else None,
        remark=payload.remark,
        created_by=user.id,
    )
    db.add(row)
    db.flush()
    record_audit(db, request, "inspection_batch.create", "inspection_batch", row.id,
                 project_id, {"batch_no": batch_no})
    db.commit()
    db.refresh(row)
    return row


def update_batch(db: Session, user, request: Request, project_id: str, batch_id: str,
                 payload) -> InspectionBatch:
    _writable(db, user, project_id)
    row = _batch(db, project_id, batch_id)
    data = payload.model_dump(exclude_unset=True)
    if "structure_node_id" in data:
        _check_node(db, project_id, data["structure_node_id"])
    if "source_document_id" in data:
        _check_document(db, project_id, data["source_document_id"])
    if "inspection_lot_item_id" in data:
        lot_item = _check_lot_item(db, data["inspection_lot_item_id"])
        data["inspection_lot_item_id"] = lot_item.id if lot_item else None
    if "batch_no" in data:
        batch_no = (data["batch_no"] or "").strip()
        if batch_no and batch_no != row.batch_no:
            exists = db.execute(
                select(InspectionBatch.id).where(
                    InspectionBatch.project_id == project_id,
                    InspectionBatch.batch_no == batch_no)
            ).first()
            if exists:
                err(409, "INSPECTION_BATCH_EXISTS", "检验批编号已存在")
        data["batch_no"] = batch_no or row.batch_no
    for key, value in data.items():
        setattr(row, key, value)
    db.add(row)
    record_audit(db, request, "inspection_batch.update", "inspection_batch", row.id,
                 project_id, {"fields": sorted(data)})
    db.commit()
    db.refresh(row)
    return row


def delete_batch(db: Session, user, request: Request, project_id: str, batch_id: str) -> None:
    _writable(db, user, project_id)
    row = _batch(db, project_id, batch_id)
    db.delete(row)
    record_audit(db, request, "inspection_batch.delete", "inspection_batch", batch_id,
                 project_id, {"batch_no": row.batch_no})
    db.commit()


def conclude_batch(db: Session, user, request: Request, project_id: str, batch_id: str,
                   payload) -> InspectionBatch:
    _writable(db, user, project_id, "reviewer")
    row = _batch(db, project_id, batch_id)
    if payload.conclusion not in INSPECTION_CONCLUSIONS or payload.conclusion == "pending":
        err(422, "INVALID_CONCLUSION", "结论只能为 pass 或 fail")
    row.conclusion = payload.conclusion
    row.conclusion_by = user.id
    row.concluded_at = utcnow()
    if payload.remark:
        row.remark = payload.remark
    db.add(row)
    record_audit(db, request, "inspection_batch.conclude", "inspection_batch", row.id,
                 project_id, {"conclusion": row.conclusion})
    db.commit()
    db.refresh(row)
    return row


# ------------------------------------------------------------------ 材料
def _material(db: Session, project_id: str, material_id: str) -> MaterialRecord:
    row = db.get(MaterialRecord, material_id)
    if not row or row.project_id != project_id:
        err(404, "MATERIAL_NOT_FOUND", "材料记录不存在")
    return row


def list_materials(db: Session, user, project_id: str, *, recheck: Optional[bool] = None,
                   keyword: str = "") -> list[MaterialRecord]:
    _project(db, user, project_id)
    stmt = select(MaterialRecord).where(MaterialRecord.project_id == project_id)
    if recheck is not None:
        stmt = stmt.where(MaterialRecord.recheck_required.is_(recheck))
    if keyword:
        stmt = stmt.where(MaterialRecord.material_name.ilike(f"%{keyword}%"))
    return list(db.execute(stmt.order_by(MaterialRecord.created_at.desc())).scalars().all())


def create_material(db: Session, user, request: Request, project_id: str,
                    payload) -> MaterialRecord:
    _writable(db, user, project_id)
    _check_node(db, project_id, payload.structure_node_id)
    _check_document(db, project_id, payload.source_document_id)
    if payload.recheck_result not in MATERIAL_RECHECK_RESULTS:
        err(422, "INVALID_RECHECK_RESULT", "复验结论非法")
    row = MaterialRecord(project_id=project_id, created_by=user.id,
                         **payload.model_dump())
    db.add(row)
    db.flush()
    record_audit(db, request, "material.create", "material_record", row.id, project_id,
                 {"material_name": row.material_name})
    db.commit()
    db.refresh(row)
    return row


def update_material(db: Session, user, request: Request, project_id: str, material_id: str,
                    payload) -> MaterialRecord:
    _writable(db, user, project_id)
    row = _material(db, project_id, material_id)
    data = payload.model_dump(exclude_unset=True)
    if "structure_node_id" in data:
        _check_node(db, project_id, data["structure_node_id"])
    if "source_document_id" in data:
        _check_document(db, project_id, data["source_document_id"])
    if data.get("recheck_result") and data["recheck_result"] not in MATERIAL_RECHECK_RESULTS:
        err(422, "INVALID_RECHECK_RESULT", "复验结论非法")
    for key, value in data.items():
        setattr(row, key, value)
    db.add(row)
    record_audit(db, request, "material.update", "material_record", row.id, project_id,
                 {"fields": sorted(data)})
    db.commit()
    db.refresh(row)
    return row


def delete_material(db: Session, user, request: Request, project_id: str,
                    material_id: str) -> None:
    _writable(db, user, project_id)
    row = _material(db, project_id, material_id)
    db.delete(row)
    record_audit(db, request, "material.delete", "material_record", material_id, project_id,
                 {"material_name": row.material_name})
    db.commit()


# ------------------------------------------------------------------ 试验
def _test(db: Session, project_id: str, test_id: str) -> TestRecord:
    row = db.get(TestRecord, test_id)
    if not row or row.project_id != project_id:
        err(404, "TEST_NOT_FOUND", "试验记录不存在")
    return row


def list_tests(db: Session, user, project_id: str, *, test_type: str = "",
               result: str = "", material_id: Optional[str] = None) -> list[TestRecord]:
    _project(db, user, project_id)
    stmt = select(TestRecord).where(TestRecord.project_id == project_id)
    if test_type:
        stmt = stmt.where(TestRecord.test_type == test_type)
    if result:
        stmt = stmt.where(TestRecord.result == result)
    if material_id:
        stmt = stmt.where(TestRecord.material_record_id == material_id)
    return list(db.execute(stmt.order_by(TestRecord.created_at.desc())).scalars().all())


def create_test(db: Session, user, request: Request, project_id: str, payload) -> TestRecord:
    _writable(db, user, project_id)
    _check_node(db, project_id, payload.structure_node_id)
    _check_document(db, project_id, payload.source_document_id)
    if payload.material_record_id:
        _material(db, project_id, payload.material_record_id)
    if payload.result not in TEST_RESULTS:
        err(422, "INVALID_TEST_RESULT", "试验结论非法")
    row = TestRecord(project_id=project_id, created_by=user.id, **payload.model_dump())
    db.add(row)
    db.flush()
    record_audit(db, request, "test.create", "test_record", row.id, project_id,
                 {"test_type": row.test_type})
    db.commit()
    db.refresh(row)
    return row


def update_test(db: Session, user, request: Request, project_id: str, test_id: str,
                payload) -> TestRecord:
    _writable(db, user, project_id)
    row = _test(db, project_id, test_id)
    data = payload.model_dump(exclude_unset=True)
    if "structure_node_id" in data:
        _check_node(db, project_id, data["structure_node_id"])
    if "source_document_id" in data:
        _check_document(db, project_id, data["source_document_id"])
    if data.get("material_record_id"):
        _material(db, project_id, data["material_record_id"])
    if data.get("result") and data["result"] not in TEST_RESULTS:
        err(422, "INVALID_TEST_RESULT", "试验结论非法")
    for key, value in data.items():
        setattr(row, key, value)
    db.add(row)
    record_audit(db, request, "test.update", "test_record", row.id, project_id,
                 {"fields": sorted(data)})
    db.commit()
    db.refresh(row)
    return row


def delete_test(db: Session, user, request: Request, project_id: str, test_id: str) -> None:
    _writable(db, user, project_id)
    row = _test(db, project_id, test_id)
    db.delete(row)
    record_audit(db, request, "test.delete", "test_record", test_id, project_id,
                 {"test_type": row.test_type})
    db.commit()


# ------------------------------------------------------------------ 验收
def list_acceptances(db: Session, user, project_id: str,
                     batch_id: Optional[str] = None) -> list[AcceptanceRecord]:
    _project(db, user, project_id)
    stmt = select(AcceptanceRecord).where(AcceptanceRecord.project_id == project_id)
    if batch_id:
        stmt = stmt.where(AcceptanceRecord.inspection_batch_id == batch_id)
    return list(db.execute(stmt.order_by(AcceptanceRecord.created_at.desc())).scalars().all())


def create_acceptance(db: Session, user, request: Request, project_id: str,
                      payload) -> AcceptanceRecord:
    _writable(db, user, project_id, "reviewer")
    _batch(db, project_id, payload.inspection_batch_id)
    _check_document(db, project_id, payload.source_document_id)
    if payload.acceptance_type not in ACCEPTANCE_TYPES:
        err(422, "INVALID_ACCEPTANCE_TYPE", "验收类型非法")
    if payload.conclusion not in ACCEPTANCE_CONCLUSIONS:
        err(422, "INVALID_CONCLUSION", "验收结论非法")
    row = AcceptanceRecord(
        project_id=project_id, accepted_by=user.id, accepted_at=utcnow(),
        created_by=user.id, **payload.model_dump())
    db.add(row)
    db.flush()
    record_audit(db, request, "acceptance.create", "acceptance_record", row.id, project_id,
                 {"acceptance_type": row.acceptance_type, "conclusion": row.conclusion})
    db.commit()
    db.refresh(row)
    return row


def delete_acceptance(db: Session, user, request: Request, project_id: str,
                      acceptance_id: str) -> None:
    _writable(db, user, project_id, "reviewer")
    row = db.get(AcceptanceRecord, acceptance_id)
    if not row or row.project_id != project_id:
        err(404, "ACCEPTANCE_NOT_FOUND", "验收记录不存在")
    db.delete(row)
    record_audit(db, request, "acceptance.delete", "acceptance_record", acceptance_id,
                 project_id, {})
    db.commit()


def summary(db: Session, user, project_id: str) -> dict:
    _project(db, user, project_id)
    batches = db.execute(
        select(InspectionBatch).where(InspectionBatch.project_id == project_id)
    ).scalars().all()
    materials = db.execute(
        select(MaterialRecord).where(MaterialRecord.project_id == project_id)
    ).scalars().all()
    tests = db.execute(
        select(TestRecord).where(TestRecord.project_id == project_id)
    ).scalars().all()
    acceptances = db.execute(
        select(AcceptanceRecord).where(AcceptanceRecord.project_id == project_id)
    ).scalars().all()

    def _count(rows, attr):
        out: dict[str, int] = {}
        for row in rows:
            key = getattr(row, attr) or "unknown"
            out[key] = out.get(key, 0) + 1
        return out

    return {
        "inspection_batches": {"total": len(batches), "by_conclusion": _count(batches, "conclusion")},
        "materials": {
            "total": len(materials),
            "recheck_required": sum(1 for m in materials if m.recheck_required),
            "by_recheck_result": _count(materials, "recheck_result"),
        },
        "tests": {"total": len(tests), "by_result": _count(tests, "result")},
        "acceptances": {"total": len(acceptances), "by_type": _count(acceptances, "acceptance_type")},
    }

def coverage(db: Session, user, project_id: str, standard_code: str,
             standard_version: str = "") -> dict:
    """按检验批库统计本项目已建检验批的覆盖与缺项。

    同一检验批条目可对应多批（不同部位/不同日期），在「是否已有检验批」
    这个问题上只算覆盖一次，避免虚增完成度。
    """
    _project(db, user, project_id)
    rows = list(db.execute(
        select(InspectionLotItem).where(
            InspectionLotItem.standard_code == standard_code,
            InspectionLotItem.standard_version == standard_version,
        ).order_by(InspectionLotItem.lot_name, InspectionLotItem.row_no)
    ).scalars().all())
    groups: dict[str, dict] = {}
    item_to_lot: dict[str, str] = {}
    for row in rows:
        item_to_lot[row.id] = row.lot_id
        group = groups.setdefault(row.lot_id, {
            "lot_id": row.lot_id, "lot_name": row.lot_name,
            "division": row.division, "subdivision": row.subdivision,
            "item_work": row.item_work, "total": 0,
        })
        group["total"] += 1

    batches = list(db.execute(
        select(InspectionBatch).where(
            InspectionBatch.project_id == project_id,
            InspectionBatch.inspection_lot_item_id.isnot(None),
        )
    ).scalars().all())
    by_lot: dict[str, InspectionBatch] = {}
    for batch in batches:
        lot_id = item_to_lot.get(batch.inspection_lot_item_id or "")
        if lot_id:
            by_lot.setdefault(lot_id, batch)

    items = []
    missing = 0
    for lot_id, group in groups.items():
        batch = by_lot.get(lot_id)
        if batch is None:
            missing += 1
        items.append({
            **group,
            "batch_id": batch.id if batch else None,
            "batch_no": batch.batch_no if batch else None,
            "conclusion": batch.conclusion if batch else None,
        })
    return {
        "standard_code": standard_code,
        "standard_version": standard_version,
        "total": len(groups),
        "covered": len(groups) - missing,
        "missing": missing,
        "items": items,
    }

