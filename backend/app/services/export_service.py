import io
import re
from datetime import datetime, timezone

from fastapi import Request
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from reportlab.lib.colors import black
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas as pdfcanvas
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.config import settings
from app.core.errors import err
from app.models.export import ExportJob
from app.services.storage import storage

try:
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    PDF_FONT = "STSong-Light"
except Exception:  # pragma: no cover - 极端环境回退，仍能生成有效 PDF
    PDF_FONT = "Helvetica"


def _cell_value(cells: dict, ref: str, styles: dict):
    v = cells.get(ref, "")
    if isinstance(v, dict):
        return v.get("value", v.get("text", "")), v.get("style") or styles.get(ref, {})
    return v, styles.get(ref, {})


def _ref_to_rc(ref: str) -> tuple[int, int]:
    m = re.fullmatch(r"([A-Z]+)(\d+)", str(ref).upper())
    if not m:
        return 0, 0
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)) - 1, col - 1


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


def export_xlsx(db: Session, user, doc, dd, ver, request: Request | None = None) -> ExportJob:
    layout = ver.table_layout or {}
    rows = max(1, min(int(layout.get("rows", 10)), settings.MAX_IMPORT_ROWS))
    cols = max(1, min(int(layout.get("cols", 8)), settings.MAX_IMPORT_COLS))
    cells = dd.cells or {}
    styles = layout.get("styles", {}) or {}
    wb = Workbook()
    ws = wb.active
    ws.title = "资料表格"
    thin = Side(style="thin", color="000000")
    base_border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for ref, _ in cells.items():
        value, style = _cell_value(cells, ref, styles)
        r, c = _ref_to_rc(ref)
        if r >= settings.MAX_IMPORT_ROWS or c >= settings.MAX_IMPORT_COLS:
            continue
        cell = ws.cell(row=r + 1, column=c + 1)
        cell.value = value
        cell.border = base_border
        cell.alignment = Alignment(
            wrap_text=True,
            horizontal=style.get("align", "left"),
            vertical="center",
        )
        if style.get("bold"):
            cell.font = Font(bold=True, size=style.get("font_size", 11))
        elif style.get("font_size"):
            cell.font = Font(size=style["font_size"])
    for i, w in enumerate(layout.get("colWidths", []) or []):
        if i < cols and isinstance(w, (int, float)) and 0 < w < 500:
            ws.column_dimensions[get_column_letter(i + 1)].width = float(w)
    for i, h in enumerate(layout.get("rowHeights", []) or []):
        if i < rows and isinstance(h, (int, float)) and 0 < h < 500:
            ws.row_dimensions[i + 1].height = float(h)
    for m in layout.get("merges", []) or []:
        try:
            ws.merge_cells(start_row=m["r1"] + 1, start_column=m["c1"] + 1,
                           end_row=m["r2"] + 1, end_column=m["c2"] + 1)
        except (KeyError, ValueError):
            continue
    ws.freeze_panes = "A2" if layout.get("freeze_header", True) else None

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
                 {"export_id": job.id, "rows": rows, "cols": cols})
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
    layout = ver.table_layout or {}
    rows = max(1, min(int(layout.get("rows", 10)), 500))
    cols = max(1, min(int(layout.get("cols", 8)), 100))
    mm = 72 / 25.4
    size_name = pc.get("page_size", "A4")
    sizes = {"A4": (210, 297), "A3": (297, 420), "B5": (176, 250), "Letter": (216, 279)}
    pw_mm, ph_mm = sizes.get(size_name, (210, 297))
    if pc.get("orientation", "portrait") == "landscape":
        pw_mm, ph_mm = ph_mm, pw_mm
    W, H = pw_mm * mm, ph_mm * mm
    margins = pc.get("margins", {}) or {}
    L = float(margins.get("left", 15)) * mm
    R = float(margins.get("right", 15)) * mm
    T = float(margins.get("top", 18)) * mm
    B = float(margins.get("bottom", 18)) * mm
    available_w = W - L - R

    colw = layout.get("colWidths", []) or []
    if len(colw) != cols or not all(isinstance(x, (int, float)) for x in colw):
        colw = [available_w / cols] * cols
    else:
        total = float(sum(colw))
        colw = [float(x) / total * available_w for x in colw]
    rowh = layout.get("rowHeights", []) or []
    if len(rowh) != rows or not all(isinstance(x, (int, float)) for x in rowh):
        rowh = [9 * mm] * rows
    else:
        rowh = [max(5 * mm, float(x) * mm) for x in rowh]

    cells = dd.cells or {}
    styles = layout.get("styles", {}) or {}
    merges = layout.get("merges", []) or []
    occupied = set()
    span = {}
    for m in merges:
        try:
            r1, c1, r2, c2 = (int(m["r1"]), int(m["c1"]), int(m["r2"]), int(m["c2"]))
        except (KeyError, ValueError, TypeError):
            continue
        span[(r1, c1)] = (r2 - r1 + 1, c2 - c1 + 1)
        for r in range(r1, min(r2, rows - 1) + 1):
            for c in range(c1, min(c2, cols - 1) + 1):
                if (r, c) != (r1, c1):
                    occupied.add((r, c))

    header_rows = max(0, min(int(layout.get("headerRows", 1)), rows))
    buf = io.BytesIO()
    c = pdfcanvas.Canvas(buf, pagesize=(W, H), pageCompression=1)
    c.setTitle(doc.title)
    c.setAuthor("筑序 · 建筑资料云")
    font_size = float(pc.get("font_size", 10))
    line_h = font_size * 1.35

    def draw_page(cv):
        cv.saveState()
        cv.setFont(PDF_FONT, 9)
        cv.drawString(L, H - T + 6, f"{project.name}  |  {doc.title}")
        cv.setStrokeColor(black)
        cv.setLineWidth(0.5)
        cv.line(L, H - T + 3, W - R, H - T + 3)
        cv.drawString(L, B - 8, f"工程编号：{project.code}")
        cv.drawRightString(W - R, B - 8, f"第 {cv.getPageNumber()} 页")
        cv.restoreState()

    c.onPage = draw_page
    y = H - T - 4

    def paint_row(r: int):
        nonlocal y
        for col in range(cols):
            if (r, col) in occupied:
                continue
            nr, nc = span.get((r, col), (1, 1))
            nr, nc = max(1, min(nr, rows - r)), max(1, min(nc, cols - col))
            x = L + sum(colw[:col])
            width = sum(colw[col:col + nc]) - 2
            height = sum(rowh[r:r + nr])
            value, style = _cell_value(cells, _excel_ref(r, col), styles)
            c.setLineWidth(0.6 if style.get("bold") else 0.4)
            c.setFont(PDF_FONT, font_size if not style.get("font_size") else float(style["font_size"]))
            rect_y = y - height
            c.rect(x, rect_y, width, height)
            txt = _wrap("" if value is None else str(value), PDF_FONT, font_size, width - 6)
            ty = y - 3 - font_size
            align = style.get("align", "left")
            for line in txt[:50]:
                if ty < rect_y + 2:
                    break
                tw = pdfmetrics.stringWidth(line, PDF_FONT, font_size)
                if align == "center":
                    tx = x + (width - tw) / 2
                elif align == "right":
                    tx = x + width - tw - 3
                else:
                    tx = x + 3
                c.drawString(tx, ty, line)
                ty -= line_h
        y -= (rowh[r] if r < len(rowh) else 9 * mm)

    def draw_row(r: int):
        nonlocal y
        rh = rowh[r] if r < len(rowh) else 9 * mm
        if y - rh < B + 2 * mm:
            c.showPage()
            y = H - T - 4
            # 跨页重复表头行
            for hr in range(header_rows):
                if hr != r:
                    paint_row(hr)
        paint_row(r)

    for r in range(rows):
        draw_row(r)

    # 结构化字段与动态行：与预览、打印、Excel 保持一致
    form_fields = (ver.field_schema or {}).get("fields", []) or []
    data = dd.data or {}
    computed = dd.computed or {}
    fields_font = min(font_size, 10.0)
    fields_line = fields_font * 1.35

    def ensure_fields_space(height: float):
        nonlocal y
        if y - height < B + 14 * mm:
            c.showPage()
            y = H - T - 4

    def field_value(field):
        name = field.get("name")
        if field.get("type") == "autofill":
            return computed.get(name, data.get(name, ""))
        return data.get(name, computed.get(name, ""))

    scalar_fields = [f for f in form_fields if f.get("type") != "dynamic_table" and
                     str(field_value(f) or "") != ""]
    dynamic_fields = [f for f in form_fields if f.get("type") == "dynamic_table" and
                      isinstance(data.get(f.get("name")), list) and data.get(f.get("name"))]
    if scalar_fields or dynamic_fields:
        ensure_fields_space(fields_line * 2)
        y -= 4 * mm
        c.setFont(PDF_FONT, fields_font + 1)
        c.drawString(L, y - fields_font, "资料字段信息")
        y -= fields_line + 2

    for field in scalar_fields:
        name = field.get("name")
        label = field.get("label") or name
        text = f"{label}：{field_value(field)}"
        for line in _wrap(text, PDF_FONT, fields_font, available_w - 4):
            ensure_fields_space(fields_line + 1)
            c.setFont(PDF_FONT, fields_font)
            c.drawString(L, y - fields_font, line)
            y -= fields_line

    for field in dynamic_fields:
        name = field.get("name")
        label = field.get("label") or name
        columns = field.get("columns") or []
        rows_data = [row for row in (data.get(name) or []) if isinstance(row, dict)]
        if not rows_data:
            continue
        ensure_fields_space(fields_line * 3)
        y -= 2 * mm
        c.setFont(PDF_FONT, fields_font)
        c.drawString(L, y - fields_font, f"{label}：")
        y -= fields_line + 1
        if not columns:
            columns = [{"name": key, "label": key} for key in rows_data[0].keys()]
        col_count = max(1, len(columns))
        cell_w = available_w / col_count

        def draw_dyn_row(row_data: dict, header: bool):
            nonlocal y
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
                c.rect(x, y - row_h, cell_w, row_h)
                c.setFont(PDF_FONT, fields_font)
                ty = y - fields_font - 1
                for line in lines:
                    c.drawString(x + 3, ty, line)
                    ty -= fields_line
                x += cell_w
            y -= row_h

        draw_dyn_row({}, True)
        for row in rows_data[:200]:
            draw_dyn_row(row, False)

    if pc.get("signature", True):
        sy = y - 12 * mm
        if sy < B + 10 * mm:
            c.showPage()
            sy = H - T - 20 * mm
        c.setFont(PDF_FONT, 10)
        c.drawString(L, sy, "编制人：____________    审核人：____________    日期：______年____月____日")
    c.showPage()
    c.save()
    content = buf.getvalue()
    if not content.startswith(b"%PDF") or b"%%EOF" not in content[-2048:]:
        err(500, "PDF_GENERATION_FAILED", "PDF 文件生成校验失败")
    job = _create_job(db, user, doc.project_id, doc.id, "pdf", f"{doc.code or doc.title}.pdf", content)
    record_audit(db, request, "document.export_pdf", "document", doc.id, doc.project_id,
                 {"export_id": job.id, "page_size": size_name, "orientation": pc.get("orientation", "portrait")})
    db.commit()
    return job


def _excel_ref(r: int, c: int) -> str:
    letters = ""
    n = c + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{r + 1}"
