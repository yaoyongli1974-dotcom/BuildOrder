"""工程资料目录模板与项目目录应用（版本不可变、合并式应用、不删除历史资料）。"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import Document, DocumentCategory
from app.models.product import CatalogTemplate, ProjectCatalog
from app.models.standard import Standard
from app.services.permission import check_project_access, check_project_writable


def _flatten(items: list[dict], parent_code: str = "") -> list[dict]:
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "").strip()
        name = str(item.get("name") or "").strip()
        if not code or not name:
            continue
        node = {"code": code, "name": name, "parent_code": parent_code,
                "sort_order": int(item.get("sort_order", len(result)))}
        # 目录语义（v2.0 P1）：旧目录模板缺这些键时保持为 None/空，行为与 v1.6.0 一致。
        if item.get("required_qty") is not None:
            try:
                node["required_qty"] = max(0, int(item["required_qty"]))
            except (TypeError, ValueError):
                node["required_qty"] = None
        else:
            node["required_qty"] = None
        node["default_template_code"] = str(item.get("default_template_code") or "")
        refs = item.get("standard_clause_refs") or []
        node["standard_clause_refs"] = [str(r) for r in refs if str(r).strip()]
        result.append(node)
        result.extend(_flatten(item.get("children") or [], code))
    return result


def list_catalogs(db: Session, *, search: str = "", engineering_type: str = "",
                  region_code: str = "", professional_category: str = "",
                  include_drafts: bool = False) -> list[dict]:
    query = select(CatalogTemplate)
    if not include_drafts:
        query = query.where(CatalogTemplate.status == "published")
    if engineering_type:
        query = query.where(CatalogTemplate.engineering_type == engineering_type)
    if region_code:
        query = query.where(CatalogTemplate.region_code == region_code)
    if professional_category:
        query = query.where(CatalogTemplate.professional_category == professional_category)
    if search:
        query = query.where(CatalogTemplate.name.like(f"%{search}%"))
    rows = db.execute(query.order_by(CatalogTemplate.code, CatalogTemplate.version.desc())).scalars().all()
    latest: dict[str, CatalogTemplate] = {}
    for row in rows:
        latest.setdefault(row.code, row)
    return [
        {**{c.name: getattr(row, c.name) for c in CatalogTemplate.__table__.columns},
         "latest_version": row.version}
        for row in latest.values()
    ]


def _validate_standard(db: Session, standard_id: str | None) -> None:
    if not standard_id:
        return
    if db.get(Standard, standard_id) is None:
        err(404, "STANDARD_NOT_FOUND", "关联的标准不存在")


def create_catalog(db: Session, user, data: dict, request=None) -> CatalogTemplate:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可维护全局资料目录模板")
    _validate_standard(db, data.get("standard_id"))
    code = data["code"]
    if db.execute(select(CatalogTemplate).where(
            CatalogTemplate.code == code, CatalogTemplate.version == 1)).scalar_one_or_none():
        err(409, "CATALOG_EXISTS", "目录模板编码已存在")
    if not _flatten(data.get("items") or []):
        err(422, "CATALOG_EMPTY", "目录模板至少需要一个有效分类节点")
    row = CatalogTemplate(
        code=code, name=data["name"], version=1,
        engineering_type=data.get("engineering_type", ""),
        description=data.get("description", ""), items=data.get("items") or [],
        status="draft", created_by=user.id,
        region_code=data.get("region_code", ""),
        professional_category=data.get("professional_category", ""),
        standard_id=data.get("standard_id") or None,
    )
    db.add(row)
    db.flush()
    record_audit(db, request, "catalog.create", "catalog", row.id, None,
                 {"code": code, "version": 1})
    db.commit()
    db.refresh(row)
    return row


def create_version(db: Session, user, catalog_id: str, data: dict, request=None) -> CatalogTemplate:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可维护全局资料目录模板")
    base = db.get(CatalogTemplate, catalog_id)
    if not base:
        err(404, "CATALOG_NOT_FOUND", "目录模板不存在")
    version = db.execute(select(func.max(CatalogTemplate.version)).where(
        CatalogTemplate.code == base.code)).scalar_one() + 1
    items = data.get("items") if data.get("items") is not None else base.items
    if not _flatten(items or []):
        err(422, "CATALOG_EMPTY", "目录模板至少需要一个有效分类节点")
    _validate_standard(db, data.get("standard_id"))
    row = CatalogTemplate(
        code=base.code, name=data.get("name") or base.name, version=version,
        engineering_type=data.get("engineering_type", base.engineering_type),
        description=data.get("description", base.description), items=items or [],
        status="draft", created_by=user.id,
        region_code=data.get("region_code", base.region_code),
        professional_category=data.get("professional_category", base.professional_category),
        standard_id=(data.get("standard_id") if data.get("standard_id") is not None
                     else base.standard_id),
    )
    db.add(row)
    db.flush()
    record_audit(db, request, "catalog.version_create", "catalog", row.id, None,
                 {"code": row.code, "version": version})
    db.commit()
    db.refresh(row)
    return row


def publish_catalog(db: Session, user, catalog_id: str, request=None) -> CatalogTemplate:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可发布资料目录模板")
    row = db.get(CatalogTemplate, catalog_id)
    if not row:
        err(404, "CATALOG_NOT_FOUND", "目录模板不存在")
    if not _flatten(row.items or []):
        err(422, "CATALOG_EMPTY", "目录模板至少需要一个有效分类节点")
    # v2.0 P1：带地区语义的目录模板必须挂接标准，避免“地区目录无标准依据”。
    if row.region_code and not row.standard_id:
        err(422, "CATALOG_STANDARD_REQUIRED",
            "地区目录模板发布前必须关联标准（standard_id），否则无法证明编制依据")
    db.execute(
        CatalogTemplate.__table__.update().where(
            CatalogTemplate.code == row.code, CatalogTemplate.status == "published",
            CatalogTemplate.id != row.id).values(status="archived"))
    row.status = "published"
    row.published_at = utcnow()
    db.add(row)
    record_audit(db, request, "catalog.publish", "catalog", row.id, None,
                 {"code": row.code, "version": row.version})
    db.commit()
    db.refresh(row)
    return row


def project_catalog(db: Session, project_id: str) -> ProjectCatalog | None:
    return db.execute(select(ProjectCatalog).where(
        ProjectCatalog.project_id == project_id)).scalar_one_or_none()


def apply_catalog(db: Session, user, project_id: str, catalog_id: str,
                  mode: str = "merge", request=None) -> dict:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    catalog = db.get(CatalogTemplate, catalog_id)
    if not catalog or catalog.status != "published":
        err(404, "CATALOG_NOT_AVAILABLE", "目录模板不存在或未发布")
    flat = _flatten(catalog.items or [])
    existing = db.execute(select(DocumentCategory).where(
        DocumentCategory.project_id == project_id)).scalars().all()
    by_code = {c.code: c for c in existing if c.code}
    by_parent_name: dict[tuple[str | None, str], DocumentCategory] = {}
    for c in existing:
        by_parent_name[(c.parent_id, c.name)] = c
    created, updated, conflicts = [], [], []
    preview = []
    virtual_codes: set[str] = set()
    for node in flat:
        parent = by_code.get(node["parent_code"]) if node["parent_code"] else None
        if node["parent_code"] and parent is None:
            if mode == "preview" and node["parent_code"] in virtual_codes:
                parent = node["parent_code"]  # 预览时按目录顺序模拟父节点已创建
            else:
                conflicts.append({"code": node["code"], "reason": "parent_missing_in_target"})
                continue
        current = (None if isinstance(parent, str) else
                   (by_code.get(node["code"]) or by_parent_name.get(
                       (parent.id if parent else None, node["name"]))))
        preview.append({"code": node["code"], "name": node["name"],
                        "action": "update" if current else "create"})
        if mode == "preview":
            if not current:
                virtual_codes.add(node["code"])
            continue
        if current:
            if current.name != node["name"] or current.parent_id != (parent.id if parent else None):
                current.name = node["name"]
                current.parent_id = parent.id if parent else None
                db.add(current)
                updated.append(node["code"])
            by_code[node["code"]] = current
        else:
            current = DocumentCategory(
                project_id=project_id, parent_id=parent.id if parent else None,
                name=node["name"], code=node["code"], sort_order=node["sort_order"],
                catalog_node_code=node["code"],
                required_qty=node["required_qty"],
                default_template_code=node["default_template_code"],
                standard_clause_refs=node["standard_clause_refs"])
            db.add(current)
            db.flush()
            by_code[node["code"]] = current
            by_parent_name[(current.parent_id, current.name)] = current
            created.append(node["code"])
    if mode == "preview":
        return {"mode": "preview", "items": preview, "conflicts": conflicts,
                "create_count": len([p for p in preview if p["action"] == "create"]),
                "update_count": len([p for p in preview if p["action"] == "update"])}
    link = project_catalog(db, project_id)
    if link is None:
        link = ProjectCatalog(project_id=project_id, catalog_id=catalog.id,
                              catalog_code=catalog.code, catalog_version=catalog.version,
                              snapshot=catalog.items or [], applied_by=user.id)
        db.add(link)
    else:
        link.catalog_id = catalog.id
        link.catalog_code = catalog.code
        link.catalog_version = catalog.version
        link.snapshot = catalog.items or []
        link.applied_by = user.id
        db.add(link)
    record_audit(db, request, "catalog.apply", "project", project_id, project_id,
                 {"catalog_code": catalog.code, "version": catalog.version,
                  "created": len(created), "updated": len(updated),
                  "conflicts": len(conflicts)})
    db.commit()
    db.refresh(link)
    return {"mode": "applied", "catalog": {"code": catalog.code, "version": catalog.version},
            "created": created, "updated": updated, "conflicts": conflicts,
            "project_catalog_id": link.id}
