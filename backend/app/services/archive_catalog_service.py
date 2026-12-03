"""v2.0 P7：归档目录参考数据服务。

边界：
1. 只做「标准给出的建议目录」，不生成、不推测任何资料名称；
2. 符号 `●/○/空/?` 归一为状态枚举，仍保留原样备注，便于回溯；
3. 导入逐行判定，单行失败不中断整批；
4. 与项目实际组卷解耦：本表是参考资料，不自动写入任何项目的案卷。
"""
from __future__ import annotations

import hashlib
from typing import Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.errors import err
from app.models.archive_catalog import SAVE_STATES, ArchiveCatalogItem

SYMBOLS = {"●": "archive", "○": "process", "": "none", "?": "unknown", "？": "unknown"}
ALIASES = {
    "archive": "archive", "归档": "archive", "归档保存": "archive", "●": "archive",
    "process": "process", "过程": "process", "过程保存": "process", "○": "process",
    "none": "none", "空": "none", "无": "none", "": "none",
    "unknown": "unknown", "待确认": "unknown", "?": "unknown", "？": "unknown",
}


def normalize_state(value, field: str = "state") -> str:
    raw = "" if value is None else str(value).strip()
    state = ALIASES.get(raw)
    if state is None:
        raise ValueError(f"{field} 取值非法：{raw!r}，仅支持 ● ○ 空白 ? 或 archive/process/none/unknown")
    return state


def item_checksum(item: dict) -> str:
    parts = [
        item.get("catalog_code", ""), item.get("catalog_version", ""),
        str(item.get("item_no", "")), item.get("name", ""), item.get("source", ""),
        item.get("category_code", ""), item.get("category_name", ""),
        item.get("group_title", ""), item.get("construction_state", ""),
        item.get("supervision_state", ""), item.get("owner_state", ""),
        item.get("archive_state", ""),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def import_items(db: Session, user, rows: list[dict], request=None, *,
                 dry_run: bool = False, overwrite: bool = True) -> dict:
    """批量导入归档目录条目，返回逐行报告。"""
    if getattr(user, "role", None) != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可导入归档目录")

    counts = {"created": 0, "updated": 0, "skipped": 0, "conflict": 0, "rejected": 0}
    report_rows: list[dict] = []
    seen: set[tuple[str, str, int]] = set()

    def reject(index: int, code: str, version: str, item_no: int, name: str,
               reason: str) -> None:
        counts["rejected"] += 1
        report_rows.append({"index": index, "catalog_code": code,
                            "catalog_version": version, "item_no": item_no,
                            "name": name, "action": "rejected", "reason": reason,
                            "warnings": []})

    for index, raw in enumerate(rows, start=1):
        code = str(raw.get("catalog_code") or "").strip()
        version = str(raw.get("catalog_version") or "").strip()
        name = str(raw.get("name") or "").strip()
        try:
            item_no = int(raw.get("item_no") or 0)
        except (TypeError, ValueError):
            item_no = 0

        missing = [field for field, value in (
            ("catalog_code", code), ("catalog_version", version),
            ("name", name)) if not value]
        if missing:
            reject(index, code, version, item_no, name,
                   f"CATALOG_INCOMPLETE: 缺少 {'/'.join(missing)}")
            continue
        if item_no <= 0:
            reject(index, code, version, item_no, name,
                   "CATALOG_INVALID_ITEM_NO: item_no 必须为正整数")
            continue

        try:
            states = {
                "construction_state": normalize_state(raw.get("construction_state"),
                                                      "construction_state"),
                "supervision_state": normalize_state(raw.get("supervision_state"),
                                                     "supervision_state"),
                "owner_state": normalize_state(raw.get("owner_state"), "owner_state"),
                "archive_state": normalize_state(raw.get("archive_state"), "archive_state"),
            }
        except ValueError as exc:
            reject(index, code, version, item_no, name, f"CATALOG_INVALID_STATE: {exc}")
            continue

        key = (code, version, item_no)
        if key in seen:
            reject(index, code, version, item_no, name,
                   "DUPLICATE_IN_PAYLOAD: 同一批次内重复的 (catalog_code, catalog_version, item_no)")
            continue
        seen.add(key)

        page_no = raw.get("page_no")
        try:
            page_no = int(page_no) if page_no not in (None, "") else None
        except (TypeError, ValueError):
            page_no = None

        payload = {
            "catalog_code": code, "catalog_version": version, "item_no": item_no,
            "name": name, "source": str(raw.get("source") or "").strip(),
            "category_code": str(raw.get("category_code") or "").strip(),
            "category_name": str(raw.get("category_name") or "").strip(),
            "group_title": str(raw.get("group_title") or "").strip(),
            **states,
        }
        checksum = item_checksum(payload)
        payload["note"] = str(raw.get("note") or "").strip()

        existing = db.execute(select(ArchiveCatalogItem).where(
            ArchiveCatalogItem.catalog_code == code,
            ArchiveCatalogItem.catalog_version == version,
            ArchiveCatalogItem.item_no == item_no)).scalar_one_or_none()

        if existing is None:
            action, reason = "created", "新目录条目"
            if not dry_run:
                db.add(ArchiveCatalogItem(page_no=page_no, checksum=checksum, **payload))
        elif existing.checksum == checksum:
            action, reason = "skipped", "内容未变化"
            if not dry_run and existing.page_no != page_no:
                existing.page_no = page_no
        elif not overwrite:
            action, reason = "conflict", "CATALOG_CONFLICT: 同编号条目内容已变化且 overwrite=False"
        else:
            action, reason = "updated", "内容变化，已按 overwrite=True 覆盖"
            if not dry_run:
                for field, value in payload.items():
                    setattr(existing, field, value)
                existing.page_no = page_no
                existing.checksum = checksum

        if action != "skipped":
            counts[action] += 1
        else:
            counts["skipped"] += 1
        report_rows.append({"index": index, "catalog_code": code,
                            "catalog_version": version, "item_no": item_no,
                            "name": name, "action": action, "reason": reason,
                            "warnings": []})

    if dry_run:
        db.rollback()
    else:
        record_audit(db, request, "archive_catalog.import", "archive_catalog_item", "",
                     None, {**counts, "overwrite": overwrite})
        db.commit()
    return {
        **counts,
        "dry_run": dry_run,
        "rows": report_rows,
        "note": ("预演结果，未写入任何数据。" if dry_run else
                 "目录条目来源为公开标准附录，由导入管理员对转录准确性负责。"),
    }


def list_items(db: Session, user, *, catalog_code: Optional[str] = None,
               catalog_version: Optional[str] = None,
               category_code: Optional[str] = None, q: Optional[str] = None,
               limit: int = 100, offset: int = 0) -> list[ArchiveCatalogItem]:
    stmt = select(ArchiveCatalogItem)
    if catalog_code:
        stmt = stmt.where(ArchiveCatalogItem.catalog_code == catalog_code)
    if catalog_version:
        stmt = stmt.where(ArchiveCatalogItem.catalog_version == catalog_version)
    if category_code:
        stmt = stmt.where(ArchiveCatalogItem.category_code == category_code)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(ArchiveCatalogItem.name.like(like),
                              ArchiveCatalogItem.category_name.like(like)))
    stmt = stmt.order_by(ArchiveCatalogItem.catalog_code,
                         ArchiveCatalogItem.catalog_version,
                         ArchiveCatalogItem.item_no)
    return list(db.execute(stmt.limit(min(limit, 1000)).offset(max(offset, 0))).scalars())


def summaries(db: Session, user) -> list[dict]:
    rows = db.execute(
        select(ArchiveCatalogItem.catalog_code,
               ArchiveCatalogItem.catalog_version,
               func.count(ArchiveCatalogItem.id),
               func.sum(case((ArchiveCatalogItem.archive_state == "archive", 1), else_=0)),
               func.sum(case((ArchiveCatalogItem.archive_state == "unknown", 1), else_=0)))
        .group_by(ArchiveCatalogItem.catalog_code, ArchiveCatalogItem.catalog_version)
        .order_by(ArchiveCatalogItem.catalog_code, ArchiveCatalogItem.catalog_version)
    ).all()
    return [{"catalog_code": code, "catalog_version": version,
             "total": int(total or 0), "archived": int(archived or 0),
             "unknown": int(unknown or 0)}
            for code, version, total, archived, unknown in rows]
