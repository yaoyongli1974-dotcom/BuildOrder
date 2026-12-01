#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线校验筑序模板文件（纯标准库即可运行）。

校验内容：
1. 模板文件符合 templates/schemas/template.schema.json（Draft 2020-12）；
   若环境安装了 jsonschema，则额外执行严格的 Schema 校验，否则执行内置轻量校验。
2. 复刻后端 template_service.validate_template 的全部阻断规则（字段、选择项、
   合并单元格越界、规则引用、纸张、页边距等），保证 starter 模板可被 API 接受。
3. 交付合规约束：source_note 必须含原创/示例/地区/专业/版本说明；示例值必须以
   「示例」开头；不预置验收结论；同一批模板编码不重复。

用法：
    python3 scripts/validate_templates.py
    python3 scripts/validate_templates.py --dir templates/starter --schema templates/schemas/template.schema.json
    python3 scripts/validate_templates.py templates/starter/tpl-base-001.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

ALLOWED_TYPES = {
    "text", "textarea", "number", "date", "select", "multiselect",
    "checkbox", "dynamic_table", "autofill", "readonly",
}
AUTOFILL_SOURCES = {
    "project.name", "project.code", "project.build_unit",
    "project.construction_unit", "project.supervision_unit",
    "project.design_unit", "project.survey_unit", "project.address",
    "project.project_manager", "project.start_date", "project.planned_end_date",
    "structure.unit_name", "structure.part",
}
PAGE_SIZES = {"A4", "A3", "B5", "Letter"}
ORIENTATIONS = {"portrait", "landscape"}
TOP_LEVEL = {
    "template_code", "template_name", "category", "professional_type",
    "applicable_region", "standard_reference", "source_note", "description",
    "field_schema", "table_layout", "validation_rules", "print_config", "publish",
}
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
CODE_RE = re.compile(r"^[A-Z][A-Z0-9_-]{2,63}$")
RULE_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*\s*(>=|<=|>|<|==)\s*[A-Za-z_][A-Za-z0-9_]*$"
)
# 预置示例值中禁止出现任何验收结论性表述
BANNED_CONCLUSION = ("合格", "不合格", "验收通过", "同意验收", "符合要求", "整改完成")

try:  # 可选：有 jsonschema 时执行严格 Schema 校验
    from jsonschema import Draft202012Validator  # type: ignore
except ImportError:  # pragma: no cover - 标准库回退路径在 CI 中也会执行
    Draft202012Validator = None  # type: ignore


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _strings(value: Any):
    """递归取出默认值/选项中的所有字符串，用于示例数据标注检查。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)


def check_schema_file(schema_path: Path, errors: list[str]) -> dict | None:
    """校验 Schema 文件本身是 Draft 2020-12，并尝试用 jsonschema 自检。"""
    try:
        schema = _load_json(schema_path)
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Schema 文件无法读取或不是合法 JSON: {schema_path}（{exc}）")
        return None
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        errors.append("Schema 的 $schema 必须为 https://json-schema.org/draft/2020-12/schema")
    for key in ("$defs", "properties", "required"):
        if key not in schema:
            errors.append(f"Schema 缺少 {key}")
    if Draft202012Validator is not None:
        try:
            Draft202012Validator.check_schema(schema)
        except Exception as exc:  # jsonschema.exceptions.SchemaError
            errors.append(f"Schema 自检失败: {exc}")
    return schema


def validate_template(tpl: Any, schema: dict | None, errors: list[str]) -> int:
    """返回字段数量；所有问题追加到 errors。"""
    if not isinstance(tpl, dict):
        errors.append("模板根节点必须是对象")
        return 0
    if Draft202012Validator is not None and schema is not None:
        validator = Draft202012Validator(schema)
        for issue in validator.iter_errors(tpl):
            where = "/".join(str(p) for p in issue.absolute_path) or "<root>"
            errors.append(f"[schema] {where}: {issue.message}")

    missing = sorted(TOP_LEVEL - set(tpl))
    if missing:
        errors.append(f"缺少顶层字段: {', '.join(missing)}")
        return 0

    code = str(tpl.get("template_code", ""))
    if not CODE_RE.fullmatch(code):
        errors.append(f"template_code 格式无效: {code!r}")
    note = str(tpl.get("source_note", ""))
    for token in ("原创", "示例", "适用地区", "适用专业", "版本"):
        if token not in note:
            errors.append(f"source_note 必须说明{token}")
    if not str(tpl.get("description", "")).strip():
        errors.append("description 不得为空")
    if tpl.get("publish") is not True:
        errors.append("publish 必须为 true（ Starter 模板应直接发布）")

    fields = tpl.get("field_schema", {}).get("fields") if isinstance(tpl.get("field_schema"), dict) else None
    if not isinstance(fields, list) or not fields:
        errors.append("field_schema.fields 必须为非空数组")
        fields = []
    names: set[str] = set()
    sample_values: list[str] = []
    for idx, fld in enumerate(fields):
        if not isinstance(fld, dict):
            errors.append(f"字段 #{idx} 必须为对象")
            continue
        name = fld.get("name")
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            errors.append(f"字段 #{idx} 的 name 无效: {name!r}")
            continue
        if name in names:
            errors.append(f"字段名重复: {name}")
        names.add(name)
        if not isinstance(fld.get("label"), str) or not fld["label"].strip():
            errors.append(f"字段 {name} 缺少 label")
        ftype = fld.get("type")
        if ftype not in ALLOWED_TYPES:
            errors.append(f"字段 {name} 类型无效: {ftype!r}")
        src = fld.get("autoFill")
        if src is not None and src not in AUTOFILL_SOURCES:
            errors.append(f"字段 {name} 的 autoFill 来源无效: {src!r}")
        if ftype in {"select", "multiselect"}:
            opts = fld.get("options")
            if not isinstance(opts, list) or not opts:
                errors.append(f"字段 {name} 为选择类型时必须提供非空 options")
            else:
                sample_values.extend(_strings(opts))
        if ftype == "dynamic_table":
            cols = fld.get("columns")
            if not isinstance(cols, list) or not cols:
                errors.append(f"字段 {name} 为动态表格时必须提供非空 columns")
            else:
                for col in cols:
                    if not isinstance(col, dict) or not NAME_RE.fullmatch(str(col.get("name", ""))):
                        errors.append(f"字段 {name} 的动态列 name 无效: {col!r}")
        if "default" in fld:
            sample_values.extend(_strings(fld["default"]))

    for value in sample_values:
        if not value.startswith("示例"):
            errors.append(f"示例数据必须以「示例」开头: {value!r}")
        for banned in BANNED_CONCLUSION:
            if banned in value:
                errors.append(f"示例数据中禁止预置验收结论「{banned}」: {value!r}")

    layout = tpl.get("table_layout")
    if not isinstance(layout, dict):
        errors.append("table_layout 必须为对象")
    else:
        rows, cols = layout.get("rows"), layout.get("cols")
        if not isinstance(rows, int) or isinstance(rows, bool) or not 1 <= rows <= 500:
            errors.append("table_layout.rows 必须为 1-500 的整数")
            rows = 1
        if not isinstance(cols, int) or isinstance(cols, bool) or not 1 <= cols <= 100:
            errors.append("table_layout.cols 必须为 1-100 的整数")
            cols = 1
        merges = layout.get("merges", [])
        if not isinstance(merges, list):
            errors.append("table_layout.merges 必须为数组")
        else:
            for i, merge in enumerate(merges):
                if not isinstance(merge, dict) or not all(k in merge for k in ("r1", "c1", "r2", "c2")):
                    errors.append(f"合并单元格 #{i} 格式无效")
                    continue
                r1, c1, r2, c2 = (merge.get("r1"), merge.get("c1"), merge.get("r2"), merge.get("c2"))
                if not all(isinstance(v, int) and not isinstance(v, bool) for v in (r1, c1, r2, c2)):
                    errors.append(f"合并单元格 #{i} 坐标必须为整数")
                elif not (0 <= r1 <= r2 < rows and 0 <= c1 <= c2 < cols):
                    errors.append(f"合并单元格 #{i} 越界（rows={rows}, cols={cols}）")
        for key, expected in (("colWidths", cols), ("rowHeights", rows)):
            if key in layout and (not isinstance(layout[key], list) or len(layout[key]) != expected):
                errors.append(f"table_layout.{key} 长度必须等于 {expected}")
        header_rows = layout.get("headerRows", 0)
        if not isinstance(header_rows, int) or not 0 <= header_rows <= rows:
            errors.append("table_layout.headerRows 必须在 0-rows 之间")

    rules = tpl.get("validation_rules", {}).get("rules") if isinstance(tpl.get("validation_rules"), dict) else None
    if rules is None:
        errors.append("validation_rules.rules 必须为数组")
    else:
        for rule in rules:
            if not isinstance(rule, dict):
                errors.append("校验规则必须为对象")
                continue
            if rule.get("field") not in names:
                errors.append(f"校验规则引用了不存在的字段: {rule.get('field')!r}")
            expr = str(rule.get("expression", ""))
            if not RULE_RE.fullmatch(expr.strip()):
                errors.append(f"校验规则表达式不是受控的简单比较: {expr!r}")

    pc = tpl.get("print_config")
    if not isinstance(pc, dict):
        errors.append("print_config 必须为对象")
    else:
        if pc.get("page_size") not in PAGE_SIZES:
            errors.append(f"print_config.page_size 无效: {pc.get('page_size')!r}")
        if pc.get("orientation") not in ORIENTATIONS:
            errors.append("print_config.orientation 必须为 portrait/landscape")
        margins = pc.get("margins", {})
        if not isinstance(margins, dict):
            errors.append("print_config.margins 必须为对象")
        else:
            for key in ("top", "bottom", "left", "right"):
                value = margins.get(key)
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 60:
                    errors.append(f"页边距 {key} 必须在 0-60mm")
        font_size = pc.get("font_size", 10)
        if not isinstance(font_size, (int, float)) or not 6 <= font_size <= 30:
            errors.append("print_config.font_size 必须在 6-30")
    return len(fields)


def main() -> int:
    parser = argparse.ArgumentParser(description="离线校验筑序模板 JSON 文件")
    parser.add_argument("paths", nargs="*", help="待校验的模板 JSON 文件（默认校验 --dir 下全部）")
    parser.add_argument("--dir", default=str(ROOT / "templates" / "starter"), help="模板目录")
    parser.add_argument(
        "--schema", default=str(ROOT / "templates" / "schemas" / "template.schema.json"),
        help="JSON Schema（Draft 2020-12）路径",
    )
    args = parser.parse_args()

    schema_errors: list[str] = []
    schema = check_schema_file(Path(args.schema), schema_errors)
    for message in schema_errors:
        print(f"[FAIL] Schema: {message}")

    if args.paths:
        files = [Path(p) for p in args.paths]
    else:
        files = sorted(Path(args.dir).glob("*.json"))
    if not files:
        print("[FAIL] 没有找到待校验的模板文件")
        return 1

    failed = 0
    total_fields = 0
    seen_codes: dict[str, str] = {}
    for path in files:
        errors: list[str] = []
        try:
            tpl = _load_json(path)
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"无法读取或解析 JSON: {exc}")
            tpl = None
        field_count = validate_template(tpl, schema, errors) if tpl is not None else 0
        if isinstance(tpl, dict):
            code = str(tpl.get("template_code", ""))
            if code in seen_codes:
                errors.append(f"模板编码重复: {code}（另见 {seen_codes[code]}）")
            else:
                seen_codes[code] = path.name
        if errors:
            failed += 1
            print(f"[FAIL] {path.name}")
            for message in errors:
                print(f"       - {message}")
        else:
            total_fields += field_count
            print(f"[ OK ] {path.name}（{field_count} 个字段）")

    print(f"校验完成：共 {len(files)} 个文件，通过 {len(files) - failed}，失败 {failed}，字段总数 {total_fields}")
    if schema_errors:
        print(f"Schema 问题：{len(schema_errors)}")
    return 1 if failed or schema_errors else 0


if __name__ == "__main__":
    sys.exit(main())
