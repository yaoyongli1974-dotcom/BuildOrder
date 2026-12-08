"""v2.0 P8：检验批参考数据服务。

边界：
1. 只存标准正文的结构化结果，不生成、不补写条文；
2. 导入逐行判定，单行 rejected 不中断整批，也不整批覆盖该 lot；
3. `row_key` 保证幂等，`checksum` 判断内容变化；
4. 按 lot 整批替换，标准修订后不留下旧行。
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.errors import err
from app.models.inspection_lot import CATEGORIES, VERIFICATIONS, InspectionLotItem

REQUIRED = (
    "standard_code", "standard_version", "division", "subdivision", "item_work",
    "lot_id", "lot_name", "category", "clause_no", "item_name", "source_page",
    "verification",
)
KEY_FIELDS = ("lot_id", "clause_no", "seq", "sub_item", "allowed_deviation", "item_name")
CONTENT_FIELDS = (
    "standard_code", "standard_version", "division", "subdivision", "item_work",
    "lot_id", "lot_name", "category", "seq", "row_no", "clause_no", "item_name",
    "quality_standard", "inspection_method", "inspection_quantity", "sub_item",
    "allowed_deviation", "source_page", "verification", "note",
)


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def row_key(payload: dict) -> str:
    parts = [str(payload.get(field, "")) for field in KEY_FIELDS]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def checksum(payload: dict) -> str:
    parts = [str(payload.get(field, "")) for field in CONTENT_FIELDS]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _validate(raw: dict) -> tuple[Optional[dict], str]:
    payload = {field: _text(raw.get(field)) for field in CONTENT_FIELDS if field not in (
        "seq", "row_no")}
    payload["seq"] = _int(raw.get("seq"))
    payload["row_no"] = _int(raw.get("row_no"))
    # "GB 50204-2015" 与 "GB50204-2015" 是同一标准，入库统一成无空格编号。
    payload["standard_code"] = payload["standard_code"].replace(" ", "").replace("\u3000", "")

    missing = [field for field in REQUIRED if not payload.get(field)]
    if missing:
        return None, f"INSPECTION_LOT_INCOMPLETE: 缺少 {'/'.join(missing)}"
    if payload["category"] not in CATEGORIES:
        return None, f"INSPECTION_LOT_INVALID_CATEGORY: {payload['category']!r}"
    if payload["verification"] not in VERIFICATIONS:
        return None, f"INSPECTION_LOT_INVALID_VERIFICATION: {payload['verification']!r}"
    if payload["seq"] <= 0:
        return None, "INSPECTION_LOT_INVALID_SEQ: seq 必须为正整数"
    if payload["row_no"] <= 0:
        return None, "INSPECTION_LOT_INVALID_ROW_NO: row_no 必须为正整数"
    is_child = bool(payload["sub_item"]) and "分组行" not in payload["sub_item"]
    if not is_child and not payload["quality_standard"]:
        return None, "INSPECTION_LOT_EMPTY_STANDARD: 非子行必须填写 quality_standard"
    return payload, ""


def import_items(db: Session, user, rows: list[dict], request=None, *,
                 dry_run: bool = False, replace_lots: bool = True,
                 overwrite: bool = True) -> dict:
    if getattr(user, "role", None) != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可导入检验批参考数据")

    counts = {"created": 0, "updated": 0, "skipped": 0, "conflict": 0,
              "rejected": 0, "deleted": 0}
    report_rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    bad_groups: set[tuple[str, str, str]] = set()

    def reject(index: int, lot_id: str, clause_no: str, item_name: str, reason: str):
        counts["rejected"] += 1
        report_rows.append({"index": index, "lot_id": lot_id, "clause_no": clause_no,
                            "item_name": item_name, "action": "rejected",
                            "reason": reason})

    for index, raw in enumerate(rows, start=1):
        raw = dict(raw)
        if not _int(raw.get("row_no")):
            raw["row_no"] = index
        payload, reason = _validate(raw)
        if payload is None:
            reject(index, _text(raw.get("lot_id")), _text(raw.get("clause_no")),
                   _text(raw.get("item_name")), reason)
            group = (_text(raw.get("standard_code")), _text(raw.get("standard_version")),
                     _text(raw.get("lot_id")))
            bad_groups.add(group)
            continue

        if not payload["row_no"]:
            payload["row_no"] = index
        key = row_key(payload)
        group = (payload["standard_code"], payload["standard_version"], payload["lot_id"])

        dedupe_key = (payload["standard_code"], key)
        if dedupe_key in seen:
            reject(index, payload["lot_id"], payload["clause_no"], payload["item_name"],
                   "INSPECTION_LOT_DUPLICATE_ROW: 同一批次内自然键重复")
            bad_groups.add(group)
            continue
        seen.add(dedupe_key)
        groups[group].append(key)

        existing = db.execute(select(InspectionLotItem).where(
            InspectionLotItem.standard_code == payload["standard_code"],
            InspectionLotItem.row_key == key)).scalar_one_or_none()
        payload["row_key"] = key
        payload["checksum"] = checksum(payload)

        if existing is None:
            action, detail = "created", "新检验批条目"
            if not dry_run:
                db.add(InspectionLotItem(**payload))
        elif existing.checksum == payload["checksum"]:
            action, detail = "skipped", "内容未变化"
        elif not overwrite:
            action, detail = "conflict", "INSPECTION_LOT_CONFLICT: 内容变化且 overwrite=False"
        else:
            action, detail = "updated", "内容变化，已覆盖"
            if not dry_run:
                for field, value in payload.items():
                    setattr(existing, field, value)

        counts[action] += 1
        report_rows.append({"index": index, "lot_id": payload["lot_id"],
                            "clause_no": payload["clause_no"],
                            "item_name": payload["item_name"],
                            "action": action, "reason": detail})

    if replace_lots and not dry_run:
        for group, keys in groups.items():
            if group in bad_groups:
                continue
            standard_code, standard_version, lot_id = group
            stale = db.execute(delete(InspectionLotItem).where(
                InspectionLotItem.standard_code == standard_code,
                InspectionLotItem.standard_version == standard_version,
                InspectionLotItem.lot_id == lot_id,
                InspectionLotItem.row_key.notin_(keys)))
            counts["deleted"] += stale.rowcount or 0

    if dry_run:
        db.rollback()
    else:
        record_audit(db, request, "inspection_lot.import", "inspection_lot", "",
                     None, {"created": counts["created"], "updated": counts["updated"],
                            "deleted": counts["deleted"], "rejected": counts["rejected"]})
        db.commit()

    return {**counts, "dry_run": dry_run, "rows": report_rows}


def summaries(db: Session, user) -> list[dict]:
    rows = db.execute(
        select(InspectionLotItem.standard_code, InspectionLotItem.standard_version,
               func.count(InspectionLotItem.id),
               func.count(func.distinct(InspectionLotItem.lot_id)))
        .group_by(InspectionLotItem.standard_code, InspectionLotItem.standard_version)
        .order_by(InspectionLotItem.standard_code, InspectionLotItem.standard_version)
    ).all()
    return [{"standard_code": code, "standard_version": version,
             "total": int(total), "lots": int(lots)}
            for code, version, total, lots in rows]


def lots(db: Session, user, standard_code: str, standard_version: str = "") -> list[dict]:
    stmt = select(
        InspectionLotItem.standard_code, InspectionLotItem.standard_version,
        InspectionLotItem.lot_id, InspectionLotItem.lot_name,
        InspectionLotItem.division, InspectionLotItem.subdivision,
        InspectionLotItem.item_work, func.count(InspectionLotItem.id),
    ).where(InspectionLotItem.standard_code == standard_code)
    if standard_version:
        stmt = stmt.where(InspectionLotItem.standard_version == standard_version)
    rows = db.execute(
        stmt.group_by(
            InspectionLotItem.standard_code, InspectionLotItem.standard_version,
            InspectionLotItem.lot_id, InspectionLotItem.lot_name,
            InspectionLotItem.division, InspectionLotItem.subdivision,
            InspectionLotItem.item_work,
        ).order_by(InspectionLotItem.lot_name)
    ).all()
    return [{"standard_code": code, "standard_version": version, "lot_id": lot_id,
             "lot_name": lot_name, "division": division, "subdivision": subdivision,
             "item_work": item_work, "total": int(total)}
            for code, version, lot_id, lot_name, division, subdivision, item_work, total
            in rows]


def _filtered(stmt, *, standard_code: Optional[str] = None,
              standard_version: Optional[str] = None, lot_name: Optional[str] = None,
              category: Optional[str] = None, q: Optional[str] = None):
    if standard_code:
        stmt = stmt.where(InspectionLotItem.standard_code == standard_code)
    if standard_version:
        stmt = stmt.where(InspectionLotItem.standard_version == standard_version)
    if lot_name:
        stmt = stmt.where(InspectionLotItem.lot_name == lot_name)
    if category:
        stmt = stmt.where(InspectionLotItem.category == category)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(
            InspectionLotItem.item_name.ilike(like),
            InspectionLotItem.quality_standard.ilike(like),
            InspectionLotItem.clause_no.ilike(like),
            InspectionLotItem.sub_item.ilike(like),
        ))
    return stmt


def count_items(db: Session, user, **filters) -> int:
    stmt = _filtered(select(func.count(InspectionLotItem.id)), **filters)
    return int(db.execute(stmt).scalar() or 0)


def list_items(db: Session, user, *, limit: int = 100,
               offset: int = 0, **filters) -> list[InspectionLotItem]:
    stmt = _filtered(select(InspectionLotItem), **filters)
    stmt = stmt.order_by(
        InspectionLotItem.standard_code, InspectionLotItem.standard_version,
        InspectionLotItem.lot_name, InspectionLotItem.row_no,
        InspectionLotItem.id,
    ).limit(limit).offset(offset)
    return list(db.execute(stmt).scalars().all())
