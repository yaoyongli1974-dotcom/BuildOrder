from datetime import datetime, timezone
import re

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import err
from app.models.review import TemplateReview
from app.models.template import Template, TemplateVersion
from app.schemas.template import TemplateCreate, ValidationResult, VersionCreate
from app.services.formula_service import validate_formulas
from app.services.review_service import content_hash, invalidate_active_reviews
from app.services.table_layout_service import ref_to_rc, resolve_layout, validate_layout

ALLOWED_FIELD_TYPES = {
    "text", "textarea", "number", "date", "select", "multiselect",
    "checkbox", "dynamic_table", "autofill", "readonly",
}
ALLOWED_PAGE_SIZES = {"A4", "A3", "B5", "Letter"}
LIFECYCLE_STATES = {"draft", "review", "published", "deprecated", "disabled"}
PUBLISHED_STATES = {"published", "active"}

CELL_RULE_TYPES = {
    "number", "integer", "decimal", "date", "text", "text_length", "regex",
    "options", "formula", "min", "max",
}


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _valid_ref(ref, rows: int, cols: int) -> bool:
    pos = ref_to_rc(str(ref))
    return bool(pos and 0 <= pos[0] < rows and 0 <= pos[1] < cols)


def validate_template(field_schema: dict, table_layout: dict,
                      validation_rules: dict | None = None,
                      print_config: dict | None = None,
                      formulas: dict | None = None) -> ValidationResult:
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
        for bound in ("min_length", "max_length"):
            if f.get(bound) is not None and not isinstance(f.get(bound), int):
                errors.append(f"字段 {name} {bound} 必须为整数")

    normalized_layout = resolve_layout(table_layout, strict=True)
    errors.extend(validate_layout(normalized_layout))
    rows, cols = normalized_layout["rows"], normalized_layout["cols"]

    for rule in (validation_rules.get("rules", []) or []):
        if isinstance(rule, dict) and rule.get("field") not in names:
            errors.append(f"校验规则引用了不存在的字段: {rule.get('field')}")

    table_rules = validation_rules.get("table_rules") or {}
    if not isinstance(table_rules, dict):
        errors.append("validation_rules.table_rules 必须为对象")
        table_rules = {}

    for ref in (table_rules.get("required_cells") or []):
        if not _valid_ref(ref, rows, cols):
            errors.append(f"必填单元格引用越界: {ref}")
    for i, rule in enumerate(table_rules.get("cell_rules") or []):
        if not isinstance(rule, dict):
            errors.append(f"单元格规则 #{i} 必须为对象")
            continue
        ref = rule.get("ref")
        if not _valid_ref(ref, rows, cols):
            errors.append(f"单元格规则 #{i} 引用越界: {ref}")
        ctype = rule.get("type")
        if ctype not in CELL_RULE_TYPES:
            errors.append(f"单元格规则 #{i} 类型无效: {ctype}")
        for bound in ("min", "max"):
            if rule.get(bound) is not None and not isinstance(rule.get(bound), (int, float, str)):
                errors.append(f"单元格规则 #{i} {bound} 必须为数字")
        if rule.get("severity") not in (None, "error", "warning", "info"):
            errors.append(f"单元格规则 #{i} severity 无效")
        if rule.get("pattern"):
            if len(str(rule["pattern"])) > 200:
                errors.append(f"单元格规则 #{i} 正则表达式过长")
            else:
                try:
                    re.compile(str(rule["pattern"]))
                except re.error:
                    errors.append(f"单元格规则 #{i} 正则表达式无效")
        if ctype == "formula" and not (rule.get("formula") or rule.get("expression")):
            errors.append(f"单元格规则 #{i} 公式校验缺少 formula")
        if ctype == "decimal" and rule.get("scale") is not None:
            try:
                if not 0 <= int(rule["scale"]) <= 10:
                    errors.append(f"单元格规则 #{i} scale 必须在 0-10")
            except (TypeError, ValueError):
                errors.append(f"单元格规则 #{i} scale 必须为整数")
    for i, rule in enumerate(table_rules.get("row_rules") or []):
        if not isinstance(rule, dict):
            errors.append(f"行规则 #{i} 必须为对象")
            continue
        try:
            row = int(rule.get("row"))
        except (TypeError, ValueError):
            errors.append(f"行规则 #{i} row 必须为整数")
            continue
        if not 0 <= row < rows:
            errors.append(f"行规则 #{i} 行号越界: {row}")
        for col in (rule.get("required_cols") or []) + (rule.get("sum_cols") or []):
            try:
                col_idx = int(col)
            except (TypeError, ValueError):
                pos = ref_to_rc(f"{str(col).upper()}1")
                col_idx = pos[1] if pos else -1
            if not 0 <= col_idx < cols:
                errors.append(f"行规则 #{i} 列引用越界: {col}")
        condition = rule.get("condition")
        if condition is not None:
            if not isinstance(condition, dict) or not _valid_ref(condition.get("ref"), rows, cols):
                errors.append(f"行规则 #{i} condition.ref 越界或无效")
    for i, rule in enumerate(table_rules.get("total_rules") or []):
        if not isinstance(rule, dict):
            errors.append(f"合计规则 #{i} 必须为对象")
            continue
        if not _valid_ref(rule.get("cell"), rows, cols):
            errors.append(f"合计规则 #{i} 目标单元格越界")
        if not rule.get("formula"):
            errors.append(f"合计规则 #{i} 缺少 formula")

    normalized_formulas, formula_errors = validate_formulas(formulas or {}, rows, cols)
    errors.extend(formula_errors)
    if normalized_formulas and not _valid_ref(next(iter(normalized_formulas)), rows, cols):
        errors.append("公式目标单元格越界")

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


def metadata_snapshot(tpl: Template) -> dict:
    return {
        "template_code": tpl.template_code,
        "template_name": tpl.template_name,
        "category": tpl.category,
        "professional_type": tpl.professional_type,
        "applicable_region": tpl.applicable_region,
        "standard_reference": tpl.standard_reference,
        "document_type": tpl.document_type,
        "project_type": tpl.project_type,
        "standard_code": tpl.standard_code,
        "standard_name": tpl.standard_name,
        "standard_version": tpl.standard_version,
        "standard_effective_date": tpl.standard_effective_date.isoformat() if tpl.standard_effective_date else None,
        "standard_expiry_date": tpl.standard_expiry_date.isoformat() if tpl.standard_expiry_date else None,
        "keywords": tpl.keywords,
        "applicable_scope": tpl.applicable_scope,
        "source_note": tpl.source_note,
        "description": tpl.description,
        "schema_version": "1.2",
    }


def _new_version(tpl: Template, version: int, data, user_id: str, summary: str) -> TemplateVersion:
    return TemplateVersion(
        template_id=tpl.id, version=version, field_schema=data.field_schema,
        table_layout=data.table_layout, validation_rules=data.validation_rules,
        print_config=data.print_config, formulas=data.formulas or {},
        status="draft", change_summary=summary, created_by=user_id,
        schema_version="1.2",
    )


def create_template(db: Session, data: TemplateCreate, user_id: str) -> tuple[Template, TemplateVersion]:
    result = validate_template(data.field_schema, data.table_layout,
                               data.validation_rules, data.print_config, data.formulas)
    if not result.valid:
        err(422, "INVALID_TEMPLATE", "模板结构校验失败", result.errors)
    if db.execute(select(Template).where(Template.template_code == data.template_code)).scalar_one_or_none():
        err(409, "TEMPLATE_CODE_EXISTS", "模板编码已存在")
    if (data.standard_effective_date and data.standard_expiry_date
            and data.standard_effective_date > data.standard_expiry_date):
        err(422, "INVALID_STANDARD_DATES", "标准实施日期不能晚于失效日期")
    tpl = Template(
        template_code=data.template_code, template_name=data.template_name,
        category=data.category, professional_type=data.professional_type,
        applicable_region=data.applicable_region, standard_reference=data.standard_reference,
        source_note=data.source_note, description=data.description,
        document_type=data.document_type, project_type=data.project_type,
        standard_code=data.standard_code, standard_name=data.standard_name,
        standard_version=data.standard_version,
        standard_effective_date=data.standard_effective_date,
        standard_expiry_date=data.standard_expiry_date,
        keywords=data.keywords, applicable_scope=data.applicable_scope,
        visibility=data.visibility, tags=data.tags, stages=data.stages,
        document_category=data.document_category, usage_notes=data.usage_notes,
        status="draft", current_version=1, created_by=user_id,
        status_changed_at=_now(), status_changed_by=user_id,
    )
    db.add(tpl)
    db.flush()
    ver = _new_version(tpl, 1, data, user_id, "初始版本")
    db.add(ver)
    db.flush()
    tpl.current_version = 1
    if data.publish:
        _publish_in_session(db, tpl, ver)
        tpl.review_state = "none"
        tpl.approved_review_id = None
        tpl.approved_content_hash = ""
    else:
        tpl.review_state = "none"
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        err(409, "TEMPLATE_CONFLICT", "模板编码或版本冲突，请刷新后重试")
    db.refresh(tpl)
    db.refresh(ver)
    return tpl, ver


def _publish_in_session(db: Session, tpl: Template, ver: TemplateVersion) -> TemplateVersion:
    result = validate_template(ver.field_schema, ver.table_layout,
                               ver.validation_rules, ver.print_config, ver.formulas)
    if not result.valid:
        err(422, "INVALID_TEMPLATE", "模板结构校验失败，禁止发布", result.errors)
    others = db.execute(
        select(TemplateVersion).where(TemplateVersion.template_id == tpl.id,
                                      TemplateVersion.id != ver.id)
    ).scalars().all()
    for other in others:
        if other.status in PUBLISHED_STATES:
            other.status = "archived"
            db.add(other)
    ver.status = "published"
    tpl.status = "published"
    tpl.current_version = ver.version
    tpl.status_changed_at = _now()
    tpl.status_reason = ""
    db.add(tpl)
    db.flush()
    ver.metadata_snapshot = metadata_snapshot(tpl)
    ver.published_at = _now()
    db.add(ver)
    db.flush()
    return ver


def publish_version(db: Session, tpl: Template, ver: TemplateVersion, user,
                    force: bool = False, reason: str = "") -> TemplateVersion:
    """发布必须绑定已批准审核快照；系统管理员可显式强制发布并留下审计。"""
    ver = db.execute(
        select(TemplateVersion).where(TemplateVersion.id == ver.id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one()
    tpl = db.execute(
        select(Template).where(Template.id == tpl.id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one()
    if force:
        if user.role != "system_admin":
            err(403, "ADMIN_REQUIRED", "仅系统管理员可强制发布")
    else:
        if tpl.review_state != "approved":
            err(409, "REVIEW_REQUIRED", "模板必须完成审核批准后才能发布")
        if not tpl.approved_review_id or tpl.review_version_id != ver.id:
            err(409, "REVIEW_VERSION_MISMATCH", "审批绑定的模板版本与当前发布版本不一致")
        # 不能只信任模板上的反规范化列：加载审核行做三方一致性断言。
        review = db.execute(
            select(TemplateReview).where(TemplateReview.id == tpl.approved_review_id)
            .with_for_update().execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if (not review or review.state != "approved"
                or review.template_version_id != ver.id
                or review.content_hash != tpl.approved_content_hash):
            err(409, "REVIEW_VERSION_MISMATCH", "审批记录与当前版本不一致，请重新审批")
        if tpl.approved_content_hash != content_hash(ver):
            err(409, "REVIEW_CONTENT_CHANGED", "模板内容与审批快照不一致，请重新审批")
    _publish_in_session(db, tpl, ver)
    if force and tpl.review_state != "approved":
        tpl.review_state = "none"
        tpl.approved_review_id = None
        tpl.approved_content_hash = ""
    db.commit()
    db.refresh(ver)
    return ver


def create_version(db: Session, tpl: Template, data: VersionCreate, user_id: str,
                   user=None) -> TemplateVersion:
    if user is not None and user.role != "system_admin" and tpl.created_by != user.id:
        err(403, "TEMPLATE_FORBIDDEN", "仅模板作者或系统管理员可创建新版本")
    result = validate_template(data.field_schema, data.table_layout,
                               data.validation_rules, data.print_config, data.formulas)
    if not result.valid:
        err(422, "INVALID_TEMPLATE", "模板结构校验失败", result.errors)
    locked = db.execute(
        select(Template).where(Template.id == tpl.id).with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if locked is not None:
        tpl = locked
    # 内容变更使原有审批/批准快照立即失效，禁止旧审批复用到新版本。
    invalidate_active_reviews(db, tpl.id, "模板内容变更，审批自动失效", user_id)
    tpl.approved_review_id = None
    tpl.approved_content_hash = ""
    tpl.review_version_id = None
    tpl.review_state = "none"
    max_version = db.execute(
        select(func.max(TemplateVersion.version)).where(TemplateVersion.template_id == tpl.id)
    ).scalar_one() or 0
    next_v = max(tpl.current_version, max_version) + 1
    ver = _new_version(tpl, next_v, data, user_id, data.change_summary)
    db.add(ver)
    tpl.current_version = next_v
    db.add(tpl)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        err(409, "TEMPLATE_VERSION_CONFLICT", "模板版本已被其他操作创建，请刷新后重试")
    if data.publish:
        if user is not None and user.role != "system_admin":
            err(403, "ADMIN_REQUIRED", "普通作者不能直接发布版本，请提交审核")
        _publish_in_session(db, tpl, ver)
        tpl.review_state = "none"
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        err(409, "TEMPLATE_VERSION_CONFLICT", "模板版本已被其他操作创建，请刷新后重试")
    db.refresh(ver)
    return ver


def change_status(db: Session, tpl: Template, target: str, reason: str, user_id: str) -> Template:
    if target not in LIFECYCLE_STATES:
        err(422, "INVALID_TEMPLATE_STATUS", "无效的模板状态")
    if target in {"deprecated", "disabled"} and not reason.strip():
        err(422, "STATUS_REASON_REQUIRED", "废止或停用模板必须填写原因")
    current = "published" if tpl.status == "active" else tpl.status
    allowed = {
        "draft": {"review", "published", "disabled"},
        "review": {"draft", "published", "disabled"},
        "published": {"deprecated", "disabled"},
        "deprecated": {"published", "disabled"},
        "disabled": {"draft"},
    }
    if target == current:
        return tpl
    if target not in allowed.get(current, set()):
        err(409, "INVALID_STATUS_TRANSITION", f"不允许从 {current} 变更为 {target}")
    if target == "published":
        # 发布必须绑定已批准的内容快照；管理员直接创建/强制发布走独立 publish 接口并审计。
        if tpl.status == "published":
            return tpl
        if tpl.review_state != "approved" or not tpl.approved_review_id:
            err(409, "REVIEW_REQUIRED", "模板必须完成审核批准后才能发布")
        reviewed = db.get(TemplateVersion, tpl.review_version_id) if tpl.review_version_id else None
        if not reviewed or reviewed.status not in PUBLISHED_STATES:
            err(409, "REVIEW_VERSION_MISMATCH", "审批绑定的模板版本不是已发布版本")
        if content_hash(reviewed) != tpl.approved_content_hash:
            err(409, "REVIEW_CONTENT_CHANGED", "模板内容与审批快照不一致")
    tpl.status = target
    tpl.status_reason = reason
    tpl.status_changed_at = _now()
    tpl.status_changed_by = user_id
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


def get_active_version(db: Session, version_id: str) -> TemplateVersion:
    ver = db.get(TemplateVersion, version_id)
    if not ver or ver.status not in PUBLISHED_STATES:
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    tpl = db.get(Template, ver.template_id)
    if not tpl or tpl.status == "disabled":
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板已停用")
    return ver


def can_view_template(tpl: Template, user, db: Session | None = None) -> bool:
    if user.role == "system_admin" or tpl.visibility == "public":
        return True
    if tpl.created_by and tpl.created_by == user.id:
        return True
    if db is not None:
        from app.models.review import ReviewStep, TemplateReview
        return bool(db.execute(select(ReviewStep.id).join(
            TemplateReview, TemplateReview.id == ReviewStep.review_id).where(
            ReviewStep.reviewer_id == user.id,
            TemplateReview.template_id == tpl.id)).first())
    return False
