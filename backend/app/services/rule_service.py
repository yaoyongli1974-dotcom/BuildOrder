"""统一规则执行：字段、单元格、行、表格与公式校验，结果可定位到字段/单元格。"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.document import ValidateOut, ValidationIssue
from app.services.formula_service import FormulaError, evaluate_expression, ref_to_rc, rc_to_ref, _cell_raw, _dec
from app.services.table_layout_service import resolve_layout

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAFE_PATTERN_MAX = 200


def _safe_regex(pattern: str) -> re.Pattern | None:
    if not pattern or len(pattern) > SAFE_PATTERN_MAX:
        return None
    # 拒绝常见灾难性回溯结构：(a+)+ / (.*)* / 嵌套量词
    if re.search(r"\([^)]*[+*][^)]*\)[+*{]", pattern) or re.search(r"\([^)]*\|[^)]*\)[+*]", pattern):
        return None
    try:
        return re.compile(pattern)
    except re.error:
        return None


def _severity(rule: dict | None) -> str:
    value = str((rule or {}).get("severity", "error")).lower()
    return value if value in {"error", "warning", "info"} else "error"


def _issue(field: str, message: str, *, severity="error", rule_type="", rule_id="",
           actual=None, expected=None) -> ValidationIssue:
    pos = ref_to_rc(field) if re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,3}", str(field).upper()) else None
    return ValidationIssue(
        field=field, message=message, severity=severity, rule_id=rule_id,
        rule_type=rule_type, coordinate=field.upper() if pos else None,
        row_index=pos[0] if pos else None, column_index=pos[1] if pos else None,
        actual_value=None if actual is None else str(actual)[:200],
        expected_value=None if expected is None else str(expected)[:200],
        validation_status="failed",
    )


def _cell_text(cells: dict, ref: str, formula_results: dict | None = None) -> str:
    results = formula_results or {}
    if ref in results:
        return str(results[ref])
    return _cell_raw(cells, ref)


def _num(text: str) -> Decimal | None:
    return _dec(text)


def validate_document_data(ver, data: dict, cells: dict,
                           formula_results: dict | None = None,
                           formula_errors: dict | None = None) -> ValidateOut:
    data = data or {}
    cells = cells or {}
    formula_results = formula_results or {}
    issues: list[ValidationIssue] = []
    fields = (ver.field_schema or {}).get("fields", []) or []

    # 字段级校验（保留 v1.0 契约，并补充文本长度）
    for f in fields:
        if not isinstance(f, dict):
            continue
        name = f.get("name") or f.get("key")
        if not name:
            continue
        value = data.get(name)
        empty = value is None or value == "" or value == []
        label = f.get("label", name)
        if f.get("required") and empty:
            issues.append(_issue(name, f"必填字段「{label}」未填写", rule_type="required",
                                 rule_id=f"field:{name}"))
            continue
        if empty:
            continue
        ftype = f.get("type")
        if ftype == "number":
            num = _num(str(value))
            if num is None:
                issues.append(_issue(name, "必须为数字", rule_type="number", rule_id=f"field:{name}"))
            else:
                if f.get("min") is not None and num < Decimal(str(f["min"])):
                    issues.append(_issue(name, f"数值小于最小值 {f['min']}", rule_type="min",
                                         rule_id=f"field:{name}", actual=value, expected=f["min"]))
                if f.get("max") is not None and num > Decimal(str(f["max"])):
                    issues.append(_issue(name, f"数值大于最大值 {f['max']}", rule_type="max",
                                         rule_id=f"field:{name}", actual=value, expected=f["max"]))
        if ftype == "date":
            try:
                datetime.strptime(str(value), "%Y-%m-%d")
            except ValueError:
                issues.append(_issue(name, "日期格式应为 YYYY-MM-DD", rule_type="date",
                                     rule_id=f"field:{name}"))
        if ftype in {"select", "multiselect"}:
            opts = [str(o.get("value", o)) if isinstance(o, dict) else str(o) for o in f.get("options", [])]
            vals = value if isinstance(value, list) else [value]
            for v in vals:
                if str(v) not in opts:
                    issues.append(_issue(name, f"选项 {v} 不在允许范围内", rule_type="options",
                                         rule_id=f"field:{name}", actual=v))
        if f.get("pattern"):
            compiled = _safe_regex(str(f["pattern"]))
            if compiled and not compiled.match(str(value)):
                issues.append(_issue(name, "格式校验失败", rule_type="pattern",
                                     rule_id=f"field:{name}"))
        if ftype in {"text", "textarea"}:
            text = str(value)
            if f.get("min_length") is not None and len(text) < int(f["min_length"]):
                issues.append(_issue(name, f"文本长度不能少于 {f['min_length']}", rule_type="text_length",
                                     rule_id=f"field:{name}", actual=len(text), expected=f["min_length"]))
            if f.get("max_length") is not None and len(text) > int(f["max_length"]):
                issues.append(_issue(name, f"文本长度不能超过 {f['max_length']}", rule_type="text_length",
                                     rule_id=f"field:{name}", actual=len(text), expected=f["max_length"]))

    layout = resolve_layout(ver.table_layout, data)
    rows, cols = layout["rows"], layout["cols"]
    table_rules = (ver.validation_rules or {}).get("table_rules") or {}

    for ref in table_rules.get("required_cells", []) or []:
        ref = str(ref).upper()
        if not _cell_text(cells, ref, formula_results):
            issues.append(_issue(ref, f"单元格 {ref} 为必填", rule_type="required",
                                 rule_id=f"required:{ref}"))

    for idx, rule in enumerate(table_rules.get("cell_rules", []) or []):
        if not isinstance(rule, dict):
            continue
        ref = str(rule.get("ref", "")).upper()
        pos = ref_to_rc(ref)
        if pos is None or not (0 <= pos[0] < rows and 0 <= pos[1] < cols):
            continue
        value = _cell_text(cells, ref, formula_results)
        if not value:
            if rule.get("required"):
                issues.append(_issue(ref, rule.get("message") or f"单元格 {ref} 为必填",
                                     severity=_severity(rule), rule_type="required",
                                     rule_id=f"cell:{idx}:{ref}"))
            continue
        ctype = rule.get("type", "text")
        severity = _severity(rule)
        message = rule.get("message") or f"单元格 {ref} 格式校验失败"
        rid = f"cell:{idx}:{ref}"
        if ctype in {"number", "integer", "decimal", "min", "max"}:
            num = _num(value)
            if num is None:
                issues.append(_issue(ref, message, severity=severity, rule_type="number",
                                     rule_id=rid, actual=value))
                continue
            if ctype == "integer" and num != num.to_integral_value():
                issues.append(_issue(ref, message, severity=severity, rule_type="integer",
                                     rule_id=rid, actual=value))
            if ctype == "decimal":
                scale = int(rule.get("scale", 2))
                quant = Decimal(1).scaleb(-scale)
                if num.quantize(quant) != num:
                    issues.append(_issue(ref, message, severity=severity, rule_type="decimal",
                                         rule_id=rid, actual=value,
                                         expected=f"最多 {scale} 位小数"))
            if rule.get("min") is not None and num < Decimal(str(rule["min"])):
                issues.append(_issue(ref, message, severity=severity, rule_type="min",
                                     rule_id=rid, actual=value, expected=rule["min"]))
            if rule.get("max") is not None and num > Decimal(str(rule["max"])):
                issues.append(_issue(ref, message, severity=severity, rule_type="max",
                                     rule_id=rid, actual=value, expected=rule["max"]))
        elif ctype == "date":
            try:
                parsed = datetime.strptime(value, "%Y-%m-%d").date()
                bad = False
                if rule.get("min") and parsed < datetime.strptime(str(rule["min"]), "%Y-%m-%d").date():
                    bad = True
                if rule.get("max") and parsed > datetime.strptime(str(rule["max"]), "%Y-%m-%d").date():
                    bad = True
                if bad:
                    issues.append(_issue(ref, message, severity=severity, rule_type="date",
                                         rule_id=rid, actual=value))
            except ValueError:
                issues.append(_issue(ref, message, severity=severity, rule_type="date",
                                     rule_id=rid, actual=value))
        elif ctype in {"text", "text_length", "regex"}:
            if rule.get("min_length") is not None and len(value) < int(rule["min_length"]):
                issues.append(_issue(ref, message, severity=severity, rule_type="text_length",
                                     rule_id=rid, actual=len(value), expected=rule["min_length"]))
            if rule.get("max_length") is not None and len(value) > int(rule["max_length"]):
                issues.append(_issue(ref, message, severity=severity, rule_type="text_length",
                                     rule_id=rid, actual=len(value), expected=rule["max_length"]))
            pattern = rule.get("pattern")
            if pattern:
                compiled = _safe_regex(str(pattern))
                if compiled is None:
                    continue
                if not compiled.fullmatch(value):
                    issues.append(_issue(ref, message, severity=severity, rule_type="regex",
                                         rule_id=rid, actual=value))
        elif ctype == "options":
            opts = [str(x) for x in (rule.get("options") or [])]
            if opts and value not in opts:
                issues.append(_issue(ref, message, severity=severity, rule_type="options",
                                     rule_id=rid, actual=value, expected=",".join(opts)))
        elif ctype == "formula":
            expr = rule.get("formula") or rule.get("expression") or ""
            try:
                expected = evaluate_expression(str(expr), cells, rows, cols)
                actual = _num(value)
                if actual is None:
                    issues.append(_issue(ref, message, severity=severity, rule_type="formula",
                                         rule_id=rid, actual=value, expected=str(expected)))
                else:
                    tolerance = Decimal(str(rule.get("tolerance", "0.01")))
                    if abs(actual - expected) > tolerance:
                        issues.append(_issue(ref, message, severity=severity, rule_type="formula",
                                             rule_id=rid, actual=value, expected=str(expected)))
            except FormulaError as exc:
                issues.append(_issue(ref, exc.message, severity=severity, rule_type="formula",
                                     rule_id=rid, actual=value))

    for idx, rule in enumerate(table_rules.get("row_rules", []) or []):
        if not isinstance(rule, dict):
            continue
        try:
            row = int(rule.get("row"))
        except (TypeError, ValueError):
            continue
        if not 0 <= row < rows:
            continue
        condition = rule.get("condition")
        if isinstance(condition, dict):
            cond_ref = str(condition.get("ref", "")).upper()
            if cond_ref and _cell_text(cells, cond_ref, formula_results) != str(condition.get("equals", "")):
                continue
        severity = _severity(rule)
        for col in (rule.get("required_cols") or []):
            try:
                col_idx = int(col)
            except (TypeError, ValueError):
                pos = ref_to_rc(f"{str(col).upper()}1")
                col_idx = pos[1] if pos else -1
            if not 0 <= col_idx < cols:
                continue
            ref = rc_to_ref(row, col_idx)
            if not _cell_text(cells, ref, formula_results):
                issues.append(_issue(ref, rule.get("message") or f"第 {row + 1} 行必填单元格 {ref} 未填写",
                                     severity=severity, rule_type="row_required",
                                     rule_id=f"row:{idx}:{ref}"))
        sum_cols = rule.get("sum_cols") or []
        if sum_cols and rule.get("min_sum") is not None:
            total = Decimal(0)
            for col in sum_cols:
                try:
                    col_idx = int(col)
                except (TypeError, ValueError):
                    pos = ref_to_rc(str(col))
                    col_idx = pos[1] if pos else -1
                if 0 <= col_idx < cols:
                    num = _num(_cell_text(cells, rc_to_ref(row, col_idx), formula_results))
                    if num is not None:
                        total += num
            if total < Decimal(str(rule["min_sum"])):
                ref = rc_to_ref(row, int(sum_cols[0]) if str(sum_cols[0]).isdigit() else 0)
                issues.append(_issue(ref, rule.get("message") or f"第 {row + 1} 行合计小于 {rule['min_sum']}",
                                     severity=severity, rule_type="row_sum", rule_id=f"rowsum:{idx}",
                                     actual=str(total), expected=rule["min_sum"]))

    for idx, rule in enumerate(table_rules.get("total_rules", []) or []):
        if not isinstance(rule, dict):
            continue
        ref = str(rule.get("cell", "")).upper()
        if not ref:
            continue
        actual_text = _cell_text(cells, ref, formula_results)
        actual = _num(actual_text)
        message = rule.get("message") or f"单元格 {ref} 合计校验失败"
        severity = _severity(rule)
        rid = f"total:{idx}:{ref}"
        if actual is None:
            issues.append(_issue(ref, message, severity=severity, rule_type="total",
                                 rule_id=rid, actual=actual_text))
            continue
        try:
            expected = evaluate_expression(str(rule.get("formula", "")), cells, rows, cols)
        except FormulaError as exc:
            issues.append(_issue(ref, exc.message, severity=severity, rule_type="total", rule_id=rid))
            continue
        tolerance = Decimal(str(rule.get("tolerance", "0.01")))
        if abs(actual - expected) > tolerance:
            issues.append(_issue(ref, message, severity=severity, rule_type="total", rule_id=rid,
                                 actual=actual_text, expected=str(expected)))

    for rule in (ver.validation_rules or {}).get("rules", []) or []:
        if not isinstance(rule, dict):
            continue
        expr = str(rule.get("expression", ""))
        m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*(>=|<=|>|<|==)\s*([A-Za-z_][A-Za-z0-9_]*)", expr.strip())
        if m:
            left, op, right = m.groups()
            try:
                a, b = Decimal(str(data.get(left, 0))), Decimal(str(data.get(right, 0)))
                ok = {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "==": a == b}[op]
                if not ok:
                    issues.append(_issue(left, rule.get("message", "业务规则校验失败"),
                                         severity=_severity(rule), rule_type="business",
                                         rule_id=f"business:{left}"))
            except (InvalidOperation, TypeError):
                pass

    for ref, err in (formula_errors or {}).items():
        issues.append(_issue(str(ref), str(err.get("message", "公式计算失败")),
                             severity="error", rule_type="formula_error",
                             rule_id=f"formula:{ref}"))

    # 同一字段同类问题去重，保证前端定位稳定
    seen = set()
    unique: list[ValidationIssue] = []
    for issue in issues:
        key = (issue.field, issue.message, issue.rule_id)
        if key not in seen:
            seen.add(key)
            unique.append(issue)
    error_count = sum(1 for i in unique if i.severity == "error")
    warning_count = sum(1 for i in unique if i.severity == "warning")
    return ValidateOut(valid=error_count == 0, issues=unique,
                       error_count=error_count, warning_count=warning_count)
