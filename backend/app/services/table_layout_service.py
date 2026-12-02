"""表格布局解析与校验。

模板布局（table_layout）在资料创建后不可变；单份资料的结构性修改存放在
DocumentData.data["__layout"] 中，读取时叠加到模板布局上。该模块是后端唯一
的布局解析入口，导出、校验和保存都必须使用它，保证屏幕/打印/PDF/XLSX 一致。
"""
from __future__ import annotations

import re
from typing import Any

MAX_ROWS = 5000
MAX_COLS = 100
MAX_MERGE_CELLS = 2000
ALLOWED_CELL_TYPES = {"text", "date", "number", "signature", "select"}
_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")


def ref_to_rc(ref: str) -> tuple[int, int] | None:
    m = _REF_RE.fullmatch(str(ref).upper())
    if not m:
        return None
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)) - 1, col - 1


def rc_to_ref(row: int, col: int) -> str:
    letters = ""
    n = col + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{row + 1}"


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _floats(value: Any, length: int, default: float, low: float, high: float) -> list[float]:
    raw = value if isinstance(value, list) else []
    result: list[float] = []
    for i in range(length):
        try:
            item = float(raw[i])
        except (IndexError, TypeError, ValueError):
            item = default
        result.append(min(high, max(low, item)))
    return result


def _normalize_merges(raw: Any, rows: int, cols: int, clamp: bool = True) -> list[dict]:
    merges: list[dict] = []
    seen: set[tuple[int, int, int, int]] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            r1, c1, r2, c2 = (int(item["r1"]), int(item["c1"]), int(item["r2"]), int(item["c2"]))
        except (KeyError, TypeError, ValueError):
            continue
        if clamp:
            r1, r2 = sorted((max(0, r1), min(rows - 1, r2)))
            c1, c2 = sorted((max(0, c1), min(cols - 1, c2)))
        if r1 > r2 or c1 > c2 or (r1 == r2 and c1 == c2):
            continue
        key = (r1, c1, r2, c2)
        if key in seen:
            continue
        seen.add(key)
        merges.append({"r1": r1, "c1": c1, "r2": r2, "c2": c2})
    return merges


def resolve_layout(base: dict | None, data: dict | None = None, strict: bool = False) -> dict:
    """合并模板布局与资料级 __layout，并补齐默认值。"""
    source = dict(base or {})
    data = data or {}
    override = data.get("__layout") if isinstance(data.get("__layout"), dict) else {}

    rows = _int(override.get("rows", source.get("rows", 10)), 10)
    cols = _int(override.get("cols", source.get("cols", 8)), 8)
    header_rows = _int(override.get("headerRows", source.get("headerRows", 0)), 0)
    if not strict:
        rows = min(MAX_ROWS, max(1, rows))
        cols = min(MAX_COLS, max(1, cols))
        header_rows = min(rows, max(0, header_rows))

    if "merges" in override:
        merges = _normalize_merges(override.get("merges"), rows, cols, clamp=not strict)
    else:
        merges = _normalize_merges(source.get("merges"), rows, cols, clamp=not strict)
    legacy = data.get("__merges")
    if isinstance(legacy, list):
        existing = {(m["r1"], m["c1"], m["r2"], m["c2"]) for m in merges}

        def overlaps(a: dict, b: dict) -> bool:
            return not (a["r2"] < b["r1"] or a["r1"] > b["r2"]
                        or a["c2"] < b["c1"] or a["c1"] > b["c2"])

        for m in _normalize_merges(legacy, rows, cols, clamp=not strict):
            key = (m["r1"], m["c1"], m["r2"], m["c2"])
            # 旧版前端允许在模板合并上再合并；为兼容旧资料，冲突的__merges跳过，
            # 不因此拒绝保存。新数据以 __layout.merges 为准，非法/重叠仍会校验失败。
            if key in existing or any(overlaps(m, item) for item in merges):
                continue
            existing.add(key)
            merges.append(m)

    styles = source.get("styles") if isinstance(source.get("styles"), dict) else {}
    override_styles = override.get("styles")
    if isinstance(override_styles, dict):
        styles = {**styles, **override_styles}
    cell_types = source.get("cellTypes") if isinstance(source.get("cellTypes"), dict) else {}
    override_types = override.get("cellTypes")
    if isinstance(override_types, dict):
        cell_types = {**cell_types, **override_types}

    return {
        "rows": rows,
        "cols": cols,
        "headerRows": header_rows,
        "rowHeights": _floats(
            override.get("rowHeights", source.get("rowHeights")), rows, 10.0, 3.0, 200.0),
        "colWidths": _floats(
            override.get("colWidths", source.get("colWidths")), cols, 40.0, 5.0, 1000.0),
        "merges": merges,
        "styles": styles,
        "cellTypes": cell_types,
        "repeatHeader": bool(override.get("repeatHeader", source.get("repeatHeader", True))),
        "showPageNumbers": bool(override.get("showPageNumbers", source.get("showPageNumbers", True))),
        "showTotalPages": bool(override.get("showTotalPages", source.get("showTotalPages", True))),
        "footer": str(override.get("footer", source.get("footer", "")) or "")[:200],
    }


def validate_layout(layout: dict) -> list[str]:
    errors: list[str] = []
    rows, cols = layout.get("rows"), layout.get("cols")
    if not isinstance(rows, int) or not 1 <= rows <= MAX_ROWS:
        errors.append(f"表格行数必须为 1-{MAX_ROWS}")
    if not isinstance(cols, int) or not 1 <= cols <= MAX_COLS:
        errors.append(f"表格列数必须为 1-{MAX_COLS}")
    if errors:
        return errors
    header_rows = layout.get("headerRows", 0)
    if not isinstance(header_rows, int) or not 0 <= header_rows <= rows:
        errors.append("headerRows 必须为 0 到表格行数之间")
        header_rows = 0
    rowh = layout.get("rowHeights")
    if not isinstance(rowh, list) or len(rowh) != rows or any(
            not isinstance(x, (int, float)) or x <= 0 for x in rowh):
        errors.append("rowHeights 长度必须等于行数且为正数")
    colw = layout.get("colWidths")
    if not isinstance(colw, list) or len(colw) != cols or any(
            not isinstance(x, (int, float)) or x <= 0 for x in colw):
        errors.append("colWidths 长度必须等于列数且为正数")

    merges = layout.get("merges") if isinstance(layout.get("merges"), list) else []
    occupied: set[tuple[int, int]] = set()
    for i, m in enumerate(merges):
        try:
            r1, c1, r2, c2 = (int(m["r1"]), int(m["c1"]), int(m["r2"]), int(m["c2"]))
        except (KeyError, TypeError, ValueError):
            errors.append(f"合并区域 #{i} 格式无效")
            continue
        if not (0 <= r1 <= r2 < rows and 0 <= c1 <= c2 < cols):
            errors.append(f"合并区域 #{i} 越界")
            continue
        if r1 == r2 and c1 == c2:
            errors.append(f"合并区域 #{i} 至少需要两个单元格")
            continue
        area = (r2 - r1 + 1) * (c2 - c1 + 1)
        if area > MAX_MERGE_CELLS:
            errors.append(f"合并区域 #{i} 超过 {MAX_MERGE_CELLS} 个单元格上限")
        if layout.get("repeatHeader", True) and header_rows and r1 < header_rows <= r2:
            errors.append(f"合并区域 #{i} 跨越重复表头边界，浏览器打印会错位")
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if (r, c) in occupied:
                    errors.append(f"合并区域 #{i} 与已有合并区域重叠")
                    break
                occupied.add((r, c))

    for ref in (layout.get("cellTypes") or {}):
        pos = ref_to_rc(ref)
        if not pos or not (0 <= pos[0] < rows and 0 <= pos[1] < cols):
            errors.append(f"单元格类型引用越界: {ref}")
    for ref, spec in (layout.get("cellTypes") or {}).items():
        if isinstance(spec, str):
            ctype = spec
            options = []
        elif isinstance(spec, dict):
            ctype = spec.get("type")
            options = spec.get("options") or []
        else:
            errors.append(f"单元格类型 {ref} 格式无效")
            continue
        if ctype not in ALLOWED_CELL_TYPES:
            errors.append(f"单元格类型 {ref} 无效: {ctype}")
        if ctype == "select" and (not isinstance(options, list) or not options):
            errors.append(f"选择型单元格 {ref} 必须提供 options")

    for ref in (layout.get("styles") or {}):
        pos = ref_to_rc(ref)
        if not pos or not (0 <= pos[0] < rows and 0 <= pos[1] < cols):
            errors.append(f"单元格样式引用越界: {ref}")
    return errors


def resolve_and_validate(base: dict | None, data: dict | None) -> tuple[dict, list[str]]:
    layout = resolve_layout(base, data, strict=True)
    return layout, validate_layout(layout)


def merged_span_map(layout: dict) -> tuple[dict[tuple[int, int], tuple[int, int]], set[tuple[int, int]]]:
    """返回 (锚点->(行跨度,列跨度), 被覆盖单元格集合)。"""
    span: dict[tuple[int, int], tuple[int, int]] = {}
    covered: set[tuple[int, int]] = set()
    rows, cols = layout["rows"], layout["cols"]
    for m in layout.get("merges", []):
        r1, c1, r2, c2 = m["r1"], m["c1"], m["r2"], m["c2"]
        if not (0 <= r1 <= r2 < rows and 0 <= c1 <= c2 < cols):
            continue
        span[(r1, c1)] = (r2 - r1 + 1, c2 - c1 + 1)
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if (r, c) != (r1, c1):
                    covered.add((r, c))
    return span, covered
