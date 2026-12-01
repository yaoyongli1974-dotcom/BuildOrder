import io
import re
from datetime import datetime, timezone

from fastapi import Request
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from reportlab.lib.colors import black
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas as pdfcanvas
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.config import settings
from app.core.errors import err
from app.models.export import ExportJob
from app.services.formula_service import effective_cells, evaluate_formulas, normalize_formulas
from app.services.rule_service import validate_document_data
from app.services.storage import storage
from app.services.table_layout_service import merged_span_map, resolve_layout

try:
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    PDF_FONT = "STSong-Light"
except Exception:  # pragma: no cover
    PDF_FONT = "Helvetica"

MM = 72 / 25.4
PAPER_SIZES = {"A4": (210, 297), "A3": (297, 420), "B5": (176, 250), "Letter": (216, 279)}
OPENPYXL_PAPER = {"A4": 9, "A3": 8, "B5": 13, "Letter": 1}


def _cell_value(cells: dict, ref: str, styles: dict):
    v = cells.get(ref, "")
    if isinstance(v, dict):
        return v.get("value", v.get("text", "")), {**styles.get(ref, {}), **(v.get("style") or {})}
    return v, styles.get(ref, {})


def _ref_to_rc(ref: str) -> tuple[int, int]:
    m = re.fullmatch(r"([A-Z]+)(\d+)", str(ref).upper())
    if not m:
        return 0, 0
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)) - 1, col - 1


def _excel_ref(r: int, c: int) -> str:
    letters = ""
    n = c + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{r + 1}"


def _create_job(db: Session, user, project_id: str, document_id: str | None,
                etype: str, file_name: str, content: bytes) -> ExportJob:
    rel, _ = storage.save(content, file_name, f"exports/{project_id[:8]}")
    job = ExportJob(
        project_id=project_id, document_id=document_id, export_type=etype,
        status="done", file_path=rel, file_name=file_name,
        created_by=user.id, finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _cell_type(layout: dict, ref: str) -> dict:
    raw = (layout.get("cellTypes") or {}).get(ref)
    if isinstance(raw, str):
        return {"type": raw}
    return raw if isinstance(raw, dict) else {}


def _validated_export_cells(dd, ver):
    """导出前统一计算公式并执行规则；ERROR 阻止正式文件输出，避免错误结果被当成有效数据。"""
    layout = resolve_layout(ver.table_layout, dd.data or {})
    merged_formulas = dict(ver.formulas or {})
    overrides = (dd.data or {}).get("__formulas") or {}
    if isinstance(overrides, dict):
        for ref, value in overrides.items():
            if value in (None, ""):
                merged_formulas.pop(str(ref).upper(), None)
            else:
                merged_formulas[str(ref).upper()] = value
    try:
        formulas = normalize_formulas(merged_formulas)
    except Exception as exc:
        err(422, "FORMULA_ERROR", "公式配置无效", [getattr(exc, "message", str(exc))])
    results, formula_errors = evaluate_formulas(
        dd.cells or {}, formulas, layout["rows"], layout["cols"])
    check = validate_document_data(ver, dd.data or {}, dd.cells or {}, results, formula_errors)
    errors = [i.model_dump() for i in check.issues if i.severity == "error"]
    if errors:
        err(422, "DOCUMENT_VALIDATION_FAILED", "资料校验未通过，禁止导出正式文件", errors)
    return effective_cells(dd.cells or {}, results), results


def export_xlsx(db: Session, user, doc, dd, ver, request: Request | None = None) -> ExportJob:
    layout = resolve_layout(ver.table_layout, dd.data or {})
    rows, cols = layout["rows"], layout["cols"]
    cells, formula_results = _validated_export_cells(dd, ver)
    styles = layout.get("styles", {}) or {}
    span, covered = merged_span_map(layout)
    wb = Workbook()
    ws = wb.active
    ws.title = "资料表格"
    thin = Side(style="thin", color="000000")
    base_border = Border(left=thin, right=thin, top=thin, bottom=thin)
    font_size = 11

    # 先铺满整张表，确保空白单元格也有边框和结构
    for r in range(rows):
        for c in range(cols):
            cell = ws.cell(row=r + 1, column=c + 1)
            cell.border = base_border
            cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left")
    for ref in cells:
        r, c = _ref_to_rc(ref)
        if not (0 <= r < rows and 0 <= c < cols) or (r, c) in covered:
            continue
        value, style = _cell_value(cells, ref, styles)
        cell = ws.cell(row=r + 1, column=c + 1)
        ctype = _cell_type(layout, ref)
        if ref in formula_results:
            try:
                cell.value = float(value)
                cell.alignment = Alignment(wrap_text=True, horizontal="right", vertical="center")
                continue
            except (TypeError, ValueError):
                pass
        if ctype.get("type") == "number" and value not in ("", None):
            try:
                cell.value = float(value)
            except (TypeError, ValueError):
                cell.value = value
        else:
            cell.value = value
        if ctype.get("type") == "date":
            cell.number_format = "yyyy-mm-dd"
        cell.alignment = Alignment(
            wrap_text=True,
            horizontal=style.get("align", "left"),
            vertical={"top": "top", "bottom": "bottom"}.get(style.get("valign"), "center"),
        )
        size = style.get("font_size", style.get("fontSize", font_size))
        cell.font = Font(
            bold=bool(style.get("bold")), italic=bool(style.get("italic")),
            underline="single" if style.get("underline") else None,
            size=float(size) if isinstance(size, (int, float)) else font_size,
            color=str(style.get("color") or "000000").replace("#", ""),
        )
        if style.get("background"):
            from openpyxl.styles import PatternFill
            cell.fill = PatternFill("solid", fgColor=str(style["background"]).replace("#", ""))

    total_weight = sum(layout["colWidths"]) or cols
    for i, w in enumerate(layout["colWidths"]):
        ws.column_dimensions[get_column_letter(i + 1)].width = max(5.0, (w / total_weight) * 80)
    for i, h in enumerate(layout["rowHeights"]):
        ws.row_dimensions[i + 1].height = max(12.0, float(h) * 2.83465)

    for m in layout.get("merges", []):
        try:
            ws.merge_cells(start_row=m["r1"] + 1, start_column=m["c1"] + 1,
                           end_row=m["r2"] + 1, end_column=m["c2"] + 1)
        except (KeyError, ValueError):
            continue
    header_rows = layout.get("headerRows", 0)
    ws.freeze_panes = f"A{header_rows + 1}" if header_rows else None

    page_size = (ver.print_config or {}).get("page_size", "A4")
    orientation = (ver.print_config or {}).get("orientation", "portrait")
    ws.page_setup.paperSize = OPENPYXL_PAPER.get(page_size, 9)
    ws.page_setup.orientation = "landscape" if orientation == "landscape" else "portrait"
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=False)
    if header_rows and layout.get("repeatHeader", True):
        ws.print_title_rows = f"1:{header_rows}"
    if layout.get("showPageNumbers", True):
        ws.oddFooter.center.text = "第 &P 页 / 共 &N 页"
    if layout.get("footer"):
        ws.oddFooter.left.text = str(layout["footer"])[:200]

    # 结构化字段与动态行也必须进入 Excel，避免只导出空白表格
    form_fields = (ver.field_schema or {}).get("fields", []) or []
    data = dd.data or {}
    computed = dd.computed or {}
    field_ws = wb.create_sheet("字段数据")
    field_ws.append(["字段", "值"])
    for field in form_fields:
        name = field.get("name")
        label = field.get("label") or name
        if field.get("type") == "dynamic_table":
            value = f"{len(data.get(name) or [])} 行"
        elif field.get("type") == "autofill":
            value = computed.get(name, data.get(name, ""))
        else:
            value = data.get(name, computed.get(name, ""))
        field_ws.append([label, value])
        if field.get("type") == "dynamic_table":
            columns = field.get("columns") or []
            rows_data = [row for row in (data.get(name) or []) if isinstance(row, dict)]
            if columns and rows_data:
                title = re.sub(r"[\\/*?:\[\]]", "-", str(label))[:31] or "动态行"
                dyn_ws = wb.create_sheet(title)
                dyn_ws.append([col.get("label") or col.get("name") for col in columns])
                for row in rows_data[: settings.MAX_IMPORT_ROWS]:
                    dyn_ws.append([row.get(col.get("name"), "") for col in columns])
    buf = io.BytesIO()
    wb.save(buf)
    content = buf.getvalue()
    job = _create_job(db, user, doc.project_id, doc.id, "xlsx", f"{doc.code or doc.title}.xlsx", content)
    record_audit(db, request, "document.export_xlsx", "document", doc.id, doc.project_id,
                 {"export_id": job.id, "rows": rows, "cols": cols,
                  "merges": len(layout.get("merges", []))})
    db.commit()
    return job


def _wrap(text: str, font: str, size: float, max_w: float) -> list[str]:
    lines: list[str] = []
    for raw in str(text).split("\n"):
        cur = ""
        for ch in raw:
            if pdfmetrics.stringWidth(cur + ch, font, size) > max_w and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        lines.append(cur)
    return lines or [""]


def export_pdf(db: Session, user, doc, dd, ver, project, request: Request | None = None) -> ExportJob:
    pc = ver.print_config or {}
    layout = resolve_layout(ver.table_layout, dd.data or {})
    rows, cols = layout["rows"], layout["cols"]
    header_rows = layout.get("headerRows", 0)
    repeat_header = bool(layout.get("repeatHeader", True)) and header_rows > 0
    size_name = pc.get("page_size", "A4")
    pw_mm, ph_mm = PAPER_SIZES.get(size_name, (210, 297))
    if pc.get("orientation", "portrait") == "landscape":
        pw_mm, ph_mm = ph_mm, pw_mm
    W, H = pw_mm * MM, ph_mm * MM
    margins = pc.get("margins", {}) or {}
    L = float(margins.get("left", 15)) * MM
    R = float(margins.get("right", 15)) * MM
    T = float(margins.get("top", 18)) * MM
    B = float(margins.get("bottom", 18)) * MM
    available_w = W - L - R
    content_top = H - T - 4
    content_bottom = B + 2 * MM

    weights = layout["colWidths"]
    total_weight = sum(weights) or cols
    colw = [float(w) / total_weight * available_w for w in weights]
    font_size = float(pc.get("font_size", 10))
    cells, formula_results = _validated_export_cells(dd, ver)
    styles = layout.get("styles", {}) or {}
    span, covered = merged_span_map(layout)
    rowh = [max(3 * MM, float(h) * MM) for h in layout["rowHeights"]]

    def cell_size(ref: str, style: dict) -> float:
        raw = style.get("font_size", style.get("fontSize", font_size))
        try:
            return max(6.0, float(raw))
        except (TypeError, ValueError):
            return font_size

    # 自动行高：按真实文本换行需求扩展，避免长文本截断。
    # 普通单元格扩展本行；合并单元格不足的高度补到末行，保持合并块整体可容纳。
    for r in range(rows):
        for c in range(cols):
            if (r, c) in covered:
                continue
            ref = _excel_ref(r, c)
            value, style = _cell_value(cells, ref, styles)
            if value is None or str(value) == "":
                continue
            nr, nc = span.get((r, c), (1, 1))
            width = sum(colw[c:c + nc]) - 6
            size = cell_size(ref, style)
            need = len(_wrap(str(value), PDF_FONT, size, max(10.0, width))) * size * 1.35 + 5
            if nr == 1:
                rowh[r] = max(rowh[r], need)
            else:
                current = sum(rowh[r:r + nr])
                if current < need:
                    rowh[r + nr - 1] += need - current

    row_merge_end: dict[int, int] = {}
    for m in layout.get("merges", []):
        row_merge_end[m["r1"]] = max(row_merge_end.get(m["r1"], m["r1"]), m["r2"])
    blocks = []
    r = 0
    while r < rows:
        end = row_merge_end.get(r, r)
        blocks.append((r, end))
        r = end + 1

    def block_height(start: int, end: int) -> float:
        return sum(rowh[start:end + 1])

    header_h = sum(rowh[:header_rows]) if repeat_header else 0.0
    capacity = content_top - content_bottom
    groups: list[list[tuple[int, int]]] = []
    current: list[tuple[int, int]] = []
    used = 0.0
    first_page = True
    for start, end in blocks:
        if not first_page and repeat_header and start < header_rows:
            continue
        height = block_height(start, end)
        reserved = 0.0 if first_page else header_h
        if current and used + height > capacity - reserved:
            groups.append(current)
            current, used, first_page = [], 0.0, False
            reserved = 0.0 if first_page else header_h
        if not current and height > capacity - reserved:
            # 极端超高行/合并：按比例压缩到单页可容纳，避免越界和无限分页
            factor = (capacity - reserved) / height
            for i in range(start, end + 1):
                rowh[i] *= factor
            height = block_height(start, end)
        current.append((start, end))
        used += height
    if current:
        groups.append(current)
    if not groups:
        groups = [[]]

    def draw_footer(cv, page: int, total: int):
        cv.saveState()
        cv.setFont(PDF_FONT, 9)
        cv.drawString(L, H - T + 6, f"{project.name}  |  {doc.title}")
        cv.setStrokeColor(black)
        cv.setLineWidth(0.5)
        cv.line(L, H - T + 3, W - R, H - T + 3)
        cv.drawString(L, B - 8, f"工程编号：{project.code}")
        if layout.get("footer"):
            cv.drawCentredString(W / 2, B - 8, str(layout["footer"])[:120])
        if layout.get("showPageNumbers", True):
            label = f"第 {page} 页"
            if layout.get("showTotalPages", True) and total:
                label += f" / 共 {total} 页"
            cv.drawRightString(W - R, B - 8, label)
        cv.restoreState()

    def render(total_pages: int) -> tuple[bytes, int]:
        buf = io.BytesIO()
        cv = pdfcanvas.Canvas(buf, pagesize=(W, H), pageCompression=1)
        cv.setTitle(doc.title)
        cv.setAuthor("筑序 · 建筑资料云")
        page_no = 1
        draw_footer(cv, page_no, total_pages)
        y_pos = content_top

        def paint_block(start: int, end: int):
            for r0 in range(start, end + 1):
                for c0 in range(cols):
                    if (r0, c0) in covered:
                        continue
                    nr, nc = span.get((r0, c0), (1, 1))
                    nr = min(nr, rows - r0)
                    nc = min(nc, cols - c0)
                    x = L + sum(colw[:c0])
                    width = sum(colw[c0:c0 + nc]) - 2
                    height = sum(rowh[r0:r0 + nr])
                    ref = _excel_ref(r0, c0)
                    value, style = _cell_value(cells, ref, styles)
                    size = cell_size(ref, style)
                    cv.setLineWidth(0.7 if style.get("bold") else 0.4)
                    cv.setFont(PDF_FONT, size)
                    cv.rect(x, y_pos - height, width, height)
                    txt = _wrap("" if value is None else str(value), PDF_FONT, size, max(10.0, width - 6))
                    align = style.get("align", "left")
                    ty = y_pos - 3 - size
                    for line in txt:
                        if ty < y_pos - height + 2:
                            break
                        tw = pdfmetrics.stringWidth(line, PDF_FONT, size)
                        if align == "center":
                            tx = x + (width - tw) / 2
                        elif align == "right":
                            tx = x + width - tw - 3
                        else:
                            tx = x + 3
                        cv.drawString(tx, ty, line)
                        ty -= size * 1.35

        for page_index, group in enumerate(groups):
            if page_index > 0:
                cv.showPage()
                page_no += 1
                draw_footer(cv, page_no, total_pages)
                y_pos = content_top
                if repeat_header:
                    # 表头整体绘制，允许表头内部的跨行合并；高度按表头总高扣减。
                    paint_block(0, header_rows - 1)
                    y_pos -= header_h
            for start, end in group:
                paint_block(start, end)
                y_pos -= sum(rowh[start:end + 1])

        # 结构化字段与动态行
        form_fields = (ver.field_schema or {}).get("fields", []) or []
        data = dd.data or {}
        computed = dd.computed or {}
        fields_font = min(font_size, 10.0)
        fields_line = fields_font * 1.35

        def ensure_fields_space(height: float):
            nonlocal y_pos, page_no
            if y_pos - height < content_bottom + 12 * MM:
                cv.showPage()
                page_no += 1
                draw_footer(cv, page_no, total_pages)
                y_pos = content_top

        def field_value(field):
            name = field.get("name")
            if field.get("type") == "autofill":
                return computed.get(name, data.get(name, ""))
            return data.get(name, computed.get(name, ""))

        scalar_fields = [f for f in form_fields if f.get("type") != "dynamic_table"
                         and str(field_value(f) or "") != ""]
        dynamic_fields = [f for f in form_fields if f.get("type") == "dynamic_table"
                          and isinstance(data.get(f.get("name")), list) and data.get(f.get("name"))]
        if scalar_fields or dynamic_fields:
            ensure_fields_space(fields_line * 2)
            y_pos -= 4 * MM
            cv.setFont(PDF_FONT, fields_font + 1)
            cv.drawString(L, y_pos - fields_font, "资料字段信息")
            y_pos -= fields_line + 2

        for field in scalar_fields:
            label = field.get("label") or field.get("name")
            text = f"{label}：{field_value(field)}"
            for line in _wrap(text, PDF_FONT, fields_font, available_w - 4):
                ensure_fields_space(fields_line + 1)
                cv.setFont(PDF_FONT, fields_font)
                cv.drawString(L, y_pos - fields_font, line)
                y_pos -= fields_line

        for field in dynamic_fields:
            name = field.get("name")
            label = field.get("label") or name
            columns = field.get("columns") or []
            rows_data = [row for row in (data.get(name) or []) if isinstance(row, dict)]
            if not rows_data:
                continue
            ensure_fields_space(fields_line * 3)
            y_pos -= 2 * MM
            cv.setFont(PDF_FONT, fields_font)
            cv.drawString(L, y_pos - fields_font, f"{label}：")
            y_pos -= fields_line + 1
            if not columns:
                columns = [{"name": key, "label": key} for key in rows_data[0].keys()]
            cell_w = available_w / max(1, len(columns))

            def draw_dyn_row(row_data: dict, header: bool):
                nonlocal y_pos
                wrapped = [
                    _wrap(
                        str(col.get("label") if header else row_data.get(col.get("name"), "") or ""),
                        PDF_FONT, fields_font, cell_w - 6,
                    )[:6]
                    for col in columns
                ]
                row_h = max(1, max(len(lines) for lines in wrapped)) * fields_line + 2
                ensure_fields_space(row_h + 2)
                x = L
                for lines in wrapped:
                    cv.rect(x, y_pos - row_h, cell_w, row_h)
                    cv.setFont(PDF_FONT, fields_font)
                    ty = y_pos - fields_font - 1
                    for line in lines:
                        cv.drawString(x + 3, ty, line)
                        ty -= fields_line
                    x += cell_w
                y_pos -= row_h

            draw_dyn_row({}, True)
            for row in rows_data[:200]:
                draw_dyn_row(row, False)

        signature = pc.get("signature", True)
        if signature:
            sig_text = "编制人：____________    审核人：____________    日期：______年____月____日" \
                if signature is True else str(signature)
            sy = y_pos - 12 * MM
            if sy < content_bottom + 8 * MM:
                cv.showPage()
                page_no += 1
                draw_footer(cv, page_no, total_pages)
                sy = content_top - 12 * MM
            cv.setFont(PDF_FONT, 10)
            cv.drawString(L, sy, sig_text)
        cv.showPage()
        cv.save()
        return buf.getvalue(), page_no

    content, pages = render(1)
    if pages != 1:
        content, pages = render(pages)
    if not content.startswith(b"%PDF") or b"%%EOF" not in content[-2048:]:
        err(500, "PDF_GENERATION_FAILED", "PDF 文件生成校验失败")
    job = _create_job(db, user, doc.project_id, doc.id, "pdf", f"{doc.code or doc.title}.pdf", content)
    record_audit(db, request, "document.export_pdf", "document", doc.id, doc.project_id,
                 {"export_id": job.id, "page_size": size_name,
                  "orientation": pc.get("orientation", "portrait"), "pages": pages,
                  "merges": len(layout.get("merges", []))})
    db.commit()
    return job
