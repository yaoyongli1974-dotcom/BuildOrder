"""v1.5 AI 辅助编制：上下文、结构化建议、人工确认、条文来源与降级。

安全边界：
- 模型输出永远只落 ai_suggestions（pending），不得直接写 documents/document_data；
- 采纳必须由具备 edit 能力的成员显式调用 accept API；
- source_type=standard_clause 时必须能追溯到管理员导入的 standard_clauses 记录；
- 模型不可用/超时/输出非法时自动降级到本地规则引擎。
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core import metrics
from app.core.errors import err
from app.models.ai_billing import AiCall
from app.models.ai_governance import StandardClause
from app.models.document import Document, DocumentData
from app.models.product import AiSuggestion
from app.models.project import Project
from app.models.template import Template, TemplateVersion
from app.schemas.document import DocumentSaveIn
from app.services import ai_billing_service as billing
from app.services import ai_model_adapters as adapters
from app.services.billing_service import check_feature
from app.services.document_service import save_document
from app.services.permission import check_project_access

PROVIDER = "local-rules"
PROJECT_FIELD_MAP = {
    "project_name": "name", "engineering_name": "name", "project_code": "code",
    "build_unit": "build_unit", "builder_name": "build_unit",
    "construction_unit": "construction_unit", "supervision_unit": "supervision_unit",
    "design_unit": "design_unit", "survey_unit": "survey_unit",
    "address": "address", "project_manager": "project_manager",
    "start_date": "start_date", "planned_end_date": "planned_end_date",
    "building_area": "building_area", "floors": "floors",
    "project_type": "project_type", "structure_type": "structure_type",
}


def _project_value(project: Project, field: str) -> str:
    attr = PROJECT_FIELD_MAP.get(field)
    if not attr:
        return ""
    value = getattr(project, attr, None)
    if value in (None, ""):
        value = (project.basic_info or {}).get(field)
    return str(value) if value not in (None, "") else ""


def _document_context(db: Session, user, project_id: str, document_id: str):
    """加载并校验资料上下文；跨租户/跨项目一律 403/404。"""
    check_project_access(db, user, project_id, "viewer")
    doc = db.get(Document, document_id)
    if not doc or doc.project_id != project_id:
        err(404, "DOCUMENT_NOT_FOUND", "资料不存在或不属于当前工程")
    project = db.get(Project, project_id)
    ver = db.get(TemplateVersion, doc.template_version_id) if doc.template_version_id else None
    if ver is None:
        err(422, "TEMPLATE_VERSION_UNAVAILABLE", "资料缺少模板版本，无法构建上下文")
    dd = db.execute(select(DocumentData).where(
        DocumentData.document_id == doc.id)).scalar_one_or_none()
    data = dict(dd.data or {}) if dd else {}
    schema_fields = [f for f in (ver.field_schema or {}).get("fields", [])
                     if isinstance(f, dict)]
    template = db.get(Template, ver.template_id)
    clause_rows = []
    if template is not None and template.standard_code:
        clause_rows = db.execute(select(StandardClause).where(
            StandardClause.code == template.standard_code
        ).order_by(StandardClause.clause_no).limit(50)).scalars().all()
    return doc, project, ver, data, schema_fields, clause_rows


def _snapshot(project: Project, data: dict, schema_fields: list[dict],
              clause_rows: list[StandardClause]) -> tuple[dict, dict[str, dict], str]:
    fields = []
    for item in schema_fields:
        name = item.get("name") or item.get("key")
        if not name:
            continue
        fields.append({
            "name": str(name)[:150],
            "label": adapters.sanitize_text(item.get("label") or "", 100),
            "required": bool(item.get("required")),
            "default": adapters.sanitize_text(item.get("default") or "", 500),
            "current": bool(data.get(name)),
        })
    project_view = {}
    for field in fields:
        value = _project_value(project, field["name"])
        if value:
            project_view[field["name"]] = adapters.sanitize_text(value, 500)
    clause_index = {
        row.id: {"id": row.id, "code": row.code, "clause_no": row.clause_no,
                 "title": row.title, "version": row.version,
                 "source_document": row.source_document,
                 "content": adapters.sanitize_text(row.content, 2000)}
        for row in clause_rows
    }
    context = {
        "project": project_view,
        "fields": fields,
        "clauses": [{"id": c["id"], "code": c["code"], "clause_no": c["clause_no"],
                     "title": c["title"], "version": c["version"]}
                    for c in clause_index.values()],
    }
    canonical = json.dumps(context, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return context, clause_index, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def context_snapshot(db: Session, user, project_id: str, document_id: str) -> dict:
    doc, project, ver, data, schema_fields, clause_rows = _document_context(
        db, user, project_id, document_id)
    context, clause_index, context_hash = _snapshot(project, data, schema_fields, clause_rows)
    return {
        "project_id": project_id, "document_id": doc.id,
        "template_version_id": ver.id, "context_hash": context_hash,
        "project": context["project"], "fields": context["fields"],
        "clauses": context["clauses"],
    }


def _existing_suggestions(db: Session, call_id: str) -> list[AiSuggestion]:
    return list(db.execute(select(AiSuggestion).where(
        AiSuggestion.ai_call_id == call_id).order_by(
        AiSuggestion.created_at.asc())).scalars().all())


def _run_provider(db: Session, user, project: Project, doc: Document,
                  provider, context: dict, request_id: str):
    """执行一次供应商调用并落账本；异常由调用方决定降级/释放。"""
    organization_id = getattr(project, "organization_id", None)
    model = getattr(provider, "model", None) or getattr(provider, "version", "")
    call, _ = billing.reserve_call(
        db, user=user, organization_id=organization_id, project_id=project.id,
        document_id=doc.id, provider=provider.name, model=str(model)[:120],
        request_id=request_id, context=context,
        output_reserve=(0 if provider.name == "local-rules" else 800))
    try:
        if hasattr(provider, "call"):
            result = provider.call(context, idempotency_key=call.request_id)
        else:  # 兼容第三方适配器仅实现 suggest()
            result = adapters.ProviderResult(suggestions=provider.suggest(context))
    except adapters.ProviderUnknown as exc:
        billing.mark_unknown(db, call, error_type=type(exc).__name__)
        metrics.inc("ai_calls_total", {"provider": provider.name, "status": "unknown"})
        raise
    except Exception as exc:
        billing.release_call(db, call, status="failed", error_type=type(exc).__name__)
        metrics.inc("ai_calls_total", {"provider": provider.name, "status": "failed"})
        raise
    billing.settle_success(db, call, usage=result.usage, result_summary={
        "attempts": result.attempts, "provider_request_id": result.provider_request_id,
        "latency_ms": result.latency_ms,
    })
    labels = {"provider": provider.name, "model": str(model)[:60]}
    metrics.inc("ai_calls_total", {**labels, "status": "succeeded"})
    metrics.inc("ai_tokens_total", {**labels, "direction": "input"}, call.input_tokens)
    metrics.inc("ai_tokens_total", {**labels, "direction": "output"}, call.output_tokens)
    metrics.inc("ai_cost_micros_total", labels, call.billed_cost_micros)
    metrics.observe("ai_call_latency_seconds", max(call.latency_ms, 0) / 1000.0, labels)
    return call, result


def suggest(db: Session, user, project_id: str, document_id: str,
            fields: list[str] | None = None, request=None,
            preferred_provider: str | None = None,
            request_id: str | None = None) -> list[AiSuggestion]:
    check_project_access(db, user, project_id, "editor")
    check_feature(db, user, "ai_suggestions", project_id=project_id)
    doc, project, ver, data, schema_fields, clause_rows = _document_context(
        db, user, project_id, document_id)
    context, clause_index, context_hash = _snapshot(project, data, schema_fields, clause_rows)

    wanted = [n for n in (fields or []) if n]
    candidates = [f["name"] for f in context["fields"] if not f["current"]]
    if wanted:
        candidates = [n for n in candidates if n in set(wanted)]
    if not candidates:
        err(422, "NOTHING_TO_SUGGEST", "没有需要补充的字段")
    context = dict(context)
    context["fields"] = [f for f in context["fields"] if f["name"] in set(candidates)]
    allowed = set(candidates)

    base_request_id = (request_id or "").strip()[:100] or uuid.uuid4().hex
    candidate_ids = [base_request_id, f"{base_request_id}:http",
                     f"{base_request_id}:local"]
    existing_calls = db.execute(select(AiCall).where(
        AiCall.request_id.in_(candidate_ids)).order_by(
        AiCall.created_at.asc())).scalars().all()
    for existing in existing_calls:
        if existing.status == "succeeded":
            rows = _existing_suggestions(db, existing.id)
            if rows:
                return rows
    if existing_calls:
        latest = existing_calls[-1]
        err(409, "AI_REQUEST_DUPLICATE", "该 request_id 已处理或正在处理，请更换 request_id",
            {"status": latest.status, "ai_call_id": latest.id})

    fallback_reason = ""
    provider = adapters.resolve_provider(preferred_provider)
    http_request_id = (base_request_id if provider.name == "local-rules"
                       else f"{base_request_id}:http")
    call: AiCall | None = None
    try:
        if not provider.available():
            raise adapters.ProviderUnavailable("provider unavailable")
        call, result = _run_provider(db, user, project, doc, provider, context,
                                     http_request_id)
        drafts = adapters.validate_suggestions(result.suggestions, allowed, clause_index)
    except Exception as exc:  # 任何模型异常都不得阻断人工填写，直接降级
        fallback_reason = adapters.sanitize_text(str(exc), 300)
        provider = adapters.REGISTRY["local-rules"]
        try:
            call, result = _run_provider(
                db, user, project, doc, provider, context, f"{base_request_id}:local")
            drafts = adapters.validate_suggestions(result.suggestions, allowed, clause_index)
        except Exception as fallback_exc:
            fallback_reason = adapters.sanitize_text(str(fallback_exc), 300)
            drafts = []
    if not drafts:
        err(422, "NOTHING_TO_SUGGEST", "没有可用的工程档案或默认值可生成建议")

    model_version = provider.version
    if fallback_reason:
        model_version = f"{model_version}+fallback"
    out: list[AiSuggestion] = []
    for draft in drafts:
        row = AiSuggestion(
            project_id=project_id, document_id=doc.id, field=draft.field,
            suggestion=draft.value,
            rationale=draft.rationale + "；仅为建议，需人工确认后写入。",
            source=draft.source_type, provider=provider.name,
            status="pending", requested_by=user.id,
            source_ref=draft.source_ref or {"type": draft.source_type},
            model_version=model_version, context_hash=context_hash,
            confidence=draft.confidence, ai_call_id=call.id if call else None,
        )
        db.add(row)
        out.append(row)
    record_audit(db, request, "ai.suggest", "document", doc.id, project_id, {
        "fields": [r.field for r in out], "provider": provider.name,
        "model_version": model_version, "context_hash": context_hash,
        "fallback": fallback_reason[:200],
        "ai_call_id": call.id if call else None,
        "request_id": base_request_id,
        "billed_cost_micros": call.billed_cost_micros if call else 0,
    })
    db.commit()
    for row in out:
        db.refresh(row)
    return out


def list_suggestions(db: Session, user, project_id: str, document_id: str) -> list[AiSuggestion]:
    check_project_access(db, user, project_id, "viewer")
    return list(db.execute(select(AiSuggestion).where(
        AiSuggestion.project_id == project_id, AiSuggestion.document_id == document_id
    ).order_by(AiSuggestion.created_at.desc())).scalars().all())


def decide(db: Session, user, project_id: str, suggestion_id: str, accept: bool,
           value: str | None = None, reason: str = "", request=None) -> AiSuggestion:
    check_project_access(db, user, project_id, "editor")
    row = db.get(AiSuggestion, suggestion_id)
    if not row or row.project_id != project_id:
        err(404, "AI_SUGGESTION_NOT_FOUND", "AI 建议不存在")
    if row.status != "pending":
        err(409, "AI_SUGGESTION_DECIDED", "该建议已处理")
    if accept:
        final_value = (value if value is not None else row.suggestion).strip()
        if not final_value:
            err(422, "AI_SUGGESTION_EMPTY", "采纳内容不能为空")
        doc = db.get(Document, row.document_id)
        dd = db.execute(select(DocumentData).where(
            DocumentData.document_id == row.document_id)).scalar_one_or_none()
        if doc is None or dd is None:
            err(404, "DOCUMENT_NOT_FOUND", "资料不存在")
        data = dict(dd.data or {})
        data[row.field] = adapters.sanitize_text(final_value, adapters.MAX_VALUE_LEN)
        save_document(db, user, doc, DocumentSaveIn(
            version=doc.version, data=data, cells=dd.cells or {},
            reason=f"采纳 AI 建议（{row.provider}/{row.model_version or 'n/a'}）",
            status=doc.status), request=request)
        row.original_value = row.suggestion
        row.status = "accepted"
        row.applied_version = doc.version
        row.suggestion = final_value
    else:
        row.status = "rejected"
    row.decision_reason = adapters.sanitize_text(reason, 500)
    row.decided_by = user.id
    row.decided_at = utcnow()
    db.add(row)
    record_audit(db, request, "ai.accept" if accept else "ai.reject",
                 "ai_suggestion", row.id, project_id, {
                     "field": row.field, "reason": row.decision_reason[:200],
                     "model_version": row.model_version,
                     "context_hash": row.context_hash,
                     "source_ref": row.source_ref or {},
                 })
    db.commit()
    db.refresh(row)
    return row


# ---------- 资料质量检查（不依赖模型，确定性规则） ----------

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_FIELDS = {"start_date", "planned_end_date", "actual_start_date", "actual_end_date"}


def check_document(db: Session, user, project_id: str, document_id: str) -> dict:
    """缺项、逻辑冲突、格式错误检查；只读，不修改任何资料。"""
    doc, project, ver, data, schema_fields, _clauses = _document_context(
        db, user, project_id, document_id)
    issues: list[dict] = []
    for field in schema_fields:
        name = field.get("name") or field.get("key")
        if not name:
            continue
        value = data.get(name)
        label = field.get("label") or name
        if field.get("required") and value in (None, ""):
            issues.append({"field": name, "label": label, "severity": "error",
                           "code": "REQUIRED_MISSING", "message": f"{label}为必填项，尚未填写"})
            continue
        if value in (None, ""):
            continue
        text = str(value).strip()
        if field.get("type") == "email" or name in {"email", "contact_email"}:
            if not EMAIL_RE.match(text):
                issues.append({"field": name, "label": label, "severity": "error",
                               "code": "INVALID_EMAIL", "message": f"{label}不是合法邮箱"})
        if name in DATE_FIELDS:
            try:
                date.fromisoformat(text[:10])
            except ValueError:
                issues.append({"field": name, "label": label, "severity": "error",
                               "code": "INVALID_DATE", "message": f"{label}不是合法日期"})
        if name in {"building_area", "floors"}:
            try:
                float(text)
            except ValueError:
                issues.append({"field": name, "label": label, "severity": "warning",
                               "code": "INVALID_NUMBER", "message": f"{label}应为数字"})
        pattern = field.get("pattern")
        if isinstance(pattern, str) and pattern:
            try:
                if not re.fullmatch(pattern, text):
                    issues.append({"field": name, "label": label, "severity": "error",
                                   "code": "PATTERN_MISMATCH",
                                   "message": f"{label}格式不符合模板规则"})
            except re.error:
                issues.append({"field": name, "label": label, "severity": "warning",
                               "code": "INVALID_PATTERN",
                               "message": f"{label}的模板校验规则无效"})
    start, end = data.get("start_date"), data.get("planned_end_date")
    if start and end:
        try:
            if date.fromisoformat(str(start)[:10]) > date.fromisoformat(str(end)[:10]):
                issues.append({"field": "planned_end_date", "label": "计划竣工日期",
                               "severity": "error", "code": "DATE_ORDER_CONFLICT",
                               "message": "计划竣工日期早于开工日期"})
        except ValueError:
            pass
    counts = {level: sum(1 for i in issues if i["severity"] == level)
              for level in ("error", "warning", "info")}
    return {"project_id": project_id, "document_id": doc.id,
            "issues": issues, "counts": counts, "ok": counts["error"] == 0}


# ---------- 规范条文来源库（仅管理员导入，系统不编造） ----------

def list_clauses(db: Session, user, code: str | None = None, limit: int = 100) -> list[StandardClause]:
    if not getattr(user, "id", None):
        err(401, "UNAUTHORIZED", "请先登录")
    q = select(StandardClause)
    if code:
        q = q.where(StandardClause.code == code)
    return list(db.execute(q.order_by(StandardClause.code, StandardClause.clause_no)
                           .limit(min(max(limit, 1), 500))).scalars().all())


def _parse_effective_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def import_clauses(db: Session, user, rows: list[dict], request=None, *,
                   dry_run: bool = False, strict: bool = False,
                   overwrite: bool = True) -> dict:
    """批量导入规范条文。

    逐行判定，不因单行失败中断整批；返回逐行动作与计数，便于人工核对来源。

    - dry_run：只计算将发生的动作，不写库、不写审计；
    - strict：要求条文的 code 已在 standards 主数据登记，否则该行 rejected；
      已登记但 verification_state != verified 时给出 STANDARD_UNVERIFIED 警告；
    - overwrite=False：同 (code, clause_no, version) 内容变化时不覆盖，记为 conflict。
    """
    if getattr(user, "role", None) != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可导入规范条文")
    from app.models.standard import Standard  # 局部导入，避免循环依赖

    counts = {"created": 0, "updated": 0, "skipped": 0, "conflict": 0, "rejected": 0}
    report_rows: list[dict] = []
    seen: set[tuple[str, str, str]] = set()

    def reject(index: int, code: str, clause_no: str, version: str, reason: str) -> None:
        counts["rejected"] += 1
        report_rows.append({"index": index, "code": code, "clause_no": clause_no,
                            "version": version, "action": "rejected", "reason": reason,
                            "warnings": []})

    for index, raw in enumerate(rows, start=1):
        code = str(raw.get("code") or "").strip()
        clause_no = str(raw.get("clause_no") or "").strip()
        version = str(raw.get("version") or "").strip()
        content = str(raw.get("content") or "").strip()
        source_document = str(raw.get("source_document") or "").strip()
        missing = [name for name, value in (("code", code), ("version", version),
                                            ("content", content),
                                            ("source_document", source_document)) if not value]
        if missing:
            reject(index, code, clause_no, version,
                   f"CLAUSE_INCOMPLETE: 缺少 {'/'.join(missing)}")
            continue

        key = (code, clause_no, version)
        if key in seen:
            reject(index, code, clause_no, version,
                   "DUPLICATE_IN_PAYLOAD: 同一批次内重复的 (code, clause_no, version)")
            continue
        seen.add(key)

        warnings: list[str] = []
        if strict:
            standard = db.execute(
                select(Standard).where(Standard.code == code)).scalars().first()
            if standard is None:
                reject(index, code, clause_no, version,
                       "STANDARD_NOT_REGISTERED: 标准未在标准主数据登记，禁止导入条文")
                continue
            if standard.verification_state != "verified":
                warnings.append("STANDARD_UNVERIFIED: 标准尚未核实，条文不得作为合规依据")

        effective_date = _parse_effective_date(raw.get("effective_date"))
        if raw.get("effective_date") not in (None, "") and effective_date is None:
            reject(index, code, clause_no, version,
                   "INVALID_EFFECTIVE_DATE: effective_date 必须为 YYYY-MM-DD")
            continue

        checksum = hashlib.sha256(
            f"{code}|{clause_no}|{version}|{content}".encode("utf-8")).hexdigest()
        existing = db.execute(select(StandardClause).where(
            StandardClause.code == code, StandardClause.clause_no == clause_no,
            StandardClause.version == version)).scalar_one_or_none()

        if existing is None:
            action, reason = "created", "新条文"
            if not dry_run:
                db.add(StandardClause(
                    code=code[:100], clause_no=clause_no[:60],
                    title=str(raw.get("title") or "")[:255], content=content,
                    source_document=source_document[:255],
                    source_url=str(raw.get("source_url") or "")[:500],
                    version=version[:60], effective_date=effective_date,
                    checksum=checksum, imported_by=user.id))
        elif existing.checksum == checksum:
            action, reason = "skipped", "内容未变化"
        elif not overwrite:
            action, reason = "conflict", "CLAUSE_VERSION_CONFLICT: 同版本内容已存在且 overwrite=False"
        else:
            action, reason = "updated", "内容变化，已按 overwrite=True 覆盖"
            if not dry_run:
                existing.content = content
                existing.title = str(raw.get("title") or "")[:255]
                existing.source_document = source_document[:255]
                existing.source_url = str(raw.get("source_url") or "")[:500]
                existing.effective_date = effective_date
                existing.checksum = checksum
                existing.imported_by = user.id
                db.add(existing)

        counts[action] += 1
        report_rows.append({"index": index, "code": code, "clause_no": clause_no,
                            "version": version, "action": action, "reason": reason,
                            "warnings": warnings})

    if dry_run:
        db.rollback()
    else:
        record_audit(db, request, "ai.clauses_import", "standard_clause", "", None,
                     {**counts, "strict": strict, "overwrite": overwrite})
        db.commit()
    return {
        **counts,
        "dry_run": dry_run,
        "rows": report_rows,
        "note": ("预演结果，未写入任何数据。" if dry_run else
                 "内容真实性由导入管理员负责；系统不生成或改写规范条文。"),
    }
