from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import err
from app.models.template import Template, TemplateVersion
from app.schemas.template import TemplateCreate, ValidationResult, VersionCreate

ALLOWED_FIELD_TYPES = {
    "text", "textarea", "number", "date", "select", "multiselect",
    "checkbox", "dynamic_table", "autofill", "readonly",
}
ALLOWED_PAGE_SIZES = {"A4", "A3", "B5", "Letter"}


def validate_template(field_schema: dict, table_layout: dict,
                      validation_rules: dict | None = None,
                      print_config: dict | None = None) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []
    validation_rules = validation_rules or {}
    print_config = print_config or {}

    fields = field_schema.get("fields")
    if not isinstance(fields, list) or len(fields) == 0:
        errors.append("field_schema.fields 必须为非空数组")
        fields = []
    names: set[str] = set()
    for i, f in enumerate(fields):
        if not isinstance(f, dict):
            errors.append(f"字段 #{i} 必须为对象")
            continue
        name = f.get("name") or f.get("key")
        ftype = f.get("type")
        if not name or not isinstance(name, str):
            errors.append(f"字段 #{i} 缺少 name")
            continue
        if name in names:
            errors.append(f"字段名重复: {name}")
        names.add(name)
        if ftype not in ALLOWED_FIELD_TYPES:
            errors.append(f"字段 {name} 类型无效: {ftype}")
        if ftype in {"select", "multiselect"}:
            opts = f.get("options")
            if not isinstance(opts, list) or len(opts) == 0:
                errors.append(f"字段 {name} 为选择类型时必须提供 options")
        if f.get("required") and f.get("default") not in (None, ""):
            warnings.append(f"字段 {name} 同时设置必填与默认值，请确认")

    rows = table_layout.get("rows")
    cols = table_layout.get("cols")
    if not isinstance(rows, int) or rows < 1 or rows > 500:
        errors.append("table_layout.rows 必须为 1-500 的整数")
        rows = 1
    if not isinstance(cols, int) or cols < 1 or cols > 100:
        errors.append("table_layout.cols 必须为 1-100 的整数")
        cols = 1
    for i, m in enumerate(table_layout.get("merges", []) or []):
        try:
            r1, c1, r2, c2 = m.get("r1"), m.get("c1"), m.get("r2"), m.get("c2")
            if not (0 <= r1 <= r2 < rows and 0 <= c1 <= c2 < cols):
                errors.append(f"合并单元格 #{i} 越界")
        except (TypeError, KeyError):
            errors.append(f"合并单元格 #{i} 格式无效")

    for rule in (validation_rules.get("rules", []) or []):
        if isinstance(rule, dict) and rule.get("field") not in names:
            errors.append(f"校验规则引用了不存在的字段: {rule.get('field')}")

    ps = print_config.get("page_size", "A4")
    if ps not in ALLOWED_PAGE_SIZES:
        errors.append(f"print_config.page_size 无效: {ps}")
    if print_config.get("orientation", "portrait") not in {"portrait", "landscape"}:
        errors.append("print_config.orientation 必须为 portrait/landscape")
    margins = print_config.get("margins", {})
    if isinstance(margins, dict):
        for k in ("top", "bottom", "left", "right"):
            v = margins.get(k, 0)
            if not isinstance(v, (int, float)) or v < 0 or v > 60:
                errors.append(f"页边距 {k} 必须在 0-60mm")

    return ValidationResult(valid=len(errors) == 0, errors=errors, warnings=warnings)


def create_template(db: Session, data: TemplateCreate, user_id: str) -> tuple[Template, TemplateVersion]:
    result = validate_template(data.field_schema, data.table_layout,
                               data.validation_rules, data.print_config)
    if not result.valid:
        err(422, "INVALID_TEMPLATE", "模板结构校验失败", result.errors)
    if db.execute(select(Template).where(Template.template_code == data.template_code)).scalar_one_or_none():
        err(409, "TEMPLATE_CODE_EXISTS", "模板编码已存在")
    tpl = Template(
        template_code=data.template_code, template_name=data.template_name,
        category=data.category, professional_type=data.professional_type,
        applicable_region=data.applicable_region, standard_reference=data.standard_reference,
        source_note=data.source_note, description=data.description,
        status="draft", current_version=1, created_by=user_id,
    )
    db.add(tpl)
    db.flush()
    ver = TemplateVersion(
        template_id=tpl.id, version=1, field_schema=data.field_schema,
        table_layout=data.table_layout, validation_rules=data.validation_rules,
        print_config=data.print_config, status="draft",
        change_summary="初始版本", created_by=user_id,
    )
    db.add(ver)
    db.flush()
    tpl.current_version = 1
    db.commit()
    db.refresh(tpl)
    db.refresh(ver)
    if data.publish:
        publish_version(db, tpl, ver)
        db.refresh(tpl)
        db.refresh(ver)
    return tpl, ver


def publish_version(db: Session, tpl: Template, ver: TemplateVersion) -> TemplateVersion:
    result = validate_template(ver.field_schema, ver.table_layout,
                               ver.validation_rules, ver.print_config)
    if not result.valid:
        err(422, "INVALID_TEMPLATE", "模板结构校验失败，禁止发布", result.errors)
    others = db.execute(
        select(TemplateVersion).where(TemplateVersion.template_id == tpl.id)
    ).scalars().all()
    for o in others:
        if o.status == "active":
            o.status = "archived"
            db.add(o)
    ver.status = "active"
    ver.published_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(ver)
    tpl.status = "active"
    tpl.current_version = ver.version
    db.add(tpl)
    db.commit()
    db.refresh(ver)
    return ver


def create_version(db: Session, tpl: Template, data: VersionCreate, user_id: str) -> TemplateVersion:
    result = validate_template(data.field_schema, data.table_layout,
                               data.validation_rules, data.print_config)
    if not result.valid:
        err(422, "INVALID_TEMPLATE", "模板结构校验失败", result.errors)
    next_v = tpl.current_version + 1
    ver = TemplateVersion(
        template_id=tpl.id, version=next_v, field_schema=data.field_schema,
        table_layout=data.table_layout, validation_rules=data.validation_rules,
        print_config=data.print_config, change_summary=data.change_summary,
        status="draft", created_by=user_id,
    )
    db.add(ver)
    tpl.current_version = next_v
    db.add(tpl)
    db.commit()
    db.refresh(ver)
    if data.publish:
        publish_version(db, tpl, ver)
        db.refresh(ver)
    return ver


def get_active_version(db: Session, version_id: str) -> TemplateVersion:
    ver = db.get(TemplateVersion, version_id)
    if not ver or ver.status != "active":
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    return ver
