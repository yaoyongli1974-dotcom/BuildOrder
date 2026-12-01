import io
import re
import zipfile
from pathlib import Path

from fastapi import Request
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.config import settings
from app.core.errors import err
from app.models.project import Project
from app.models.template import Template, TemplateVersion
from app.models.document import DocumentData
from app.schemas.document import DocumentCreate, DocumentSaveIn, ImportConfirm
from app.services import document_service

MAX_UNCOMPRESSED = 80 * 1024 * 1024
MAX_ENTRIES = 1000
MAX_RATIO = 300
ALLOWED_EXT = {".xlsx", ".xlsm"}


def _check_zip_safety(content: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            infos = z.infolist()
            if len(infos) > MAX_ENTRIES:
                err(400, "UNSAFE_XLSX", "压缩文件成员数量异常")
            total = sum(i.file_size for i in infos)
            if total > MAX_UNCOMPRESSED:
                err(400, "UNSAFE_XLSX", "解压后数据过大")
            for i in infos:
                if i.compress_size and i.file_size / i.compress_size > MAX_RATIO:
                    err(400, "UNSAFE_XLSX", "检测到异常压缩比，已拒绝")
                name = i.filename.replace("\\", "/")
                if name.startswith("/") or ".." in name.split("/"):
                    err(400, "UNSAFE_XLSX", "压缩文件包含非法路径")
            if "xl/workbook.xml" not in [i.filename for i in infos]:
                err(400, "INVALID_XLSX", "不是有效的 Excel 工作簿")
    except zipfile.BadZipFile:
        err(400, "INVALID_XLSX", "无法解析 Excel 文件")


def parse_workbook(content: bytes, filename: str) -> dict:
    if Path(filename).suffix.lower() not in ALLOWED_EXT:
        err(400, "INVALID_FILE_TYPE", "仅支持 .xlsx / .xlsm 文件")
    if not content or len(content) > settings.MAX_UPLOAD_SIZE:
        err(400, "FILE_TOO_LARGE", "文件为空或超过大小限制")
    _check_zip_safety(content)
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=False)
    except Exception:
        err(400, "INVALID_XLSX", "无法读取 Excel 内容")
    warnings: list[str] = []
    sheets = []
    max_rows, max_cols = 0, 0
    for ws in wb.worksheets[:10]:
        cells = {}
        formulas = 0
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, settings.MAX_IMPORT_ROWS),
                                max_col=min(ws.max_column or 1, settings.MAX_IMPORT_COLS)):
            for cell in row:
                if cell.value is None:
                    continue
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    formulas += 1
                    continue  # 不执行公式，不导入公式文本
                ref = f"{get_column_letter(cell.column)}{cell.row}"
                cells[ref] = str(cell.value)
        merged = [
            {"r1": r.min_row - 1, "c1": r.min_col - 1, "r2": r.max_row - 1, "c2": r.max_col - 1}
            for r in ws.merged_cells.ranges
        ][:500]
        rows = min(ws.max_row or 0, settings.MAX_IMPORT_ROWS)
        cols = min(ws.max_column or 0, settings.MAX_IMPORT_COLS)
        max_rows = max(max_rows, rows)
        max_cols = max(max_cols, cols)
        if (ws.max_row or 0) > settings.MAX_IMPORT_ROWS:
            warnings.append(
                f"工作表「{ws.title}」共 {ws.max_row} 行，超过 {settings.MAX_IMPORT_ROWS} 行上限，仅导入前 {settings.MAX_IMPORT_ROWS} 行"
            )
        if (ws.max_column or 0) > settings.MAX_IMPORT_COLS:
            warnings.append(
                f"工作表「{ws.title}」共 {ws.max_column} 列，超过 {settings.MAX_IMPORT_COLS} 列上限，仅导入前 {settings.MAX_IMPORT_COLS} 列"
            )
        if formulas:
            warnings.append(f"工作表「{ws.title}」包含 {formulas} 个公式单元格，已跳过（不执行公式）")
        preview = [[cells.get(f"{get_column_letter(c+1)}{r+1}", "") for c in range(min(cols, 12))]
                   for r in range(min(rows, 20))]
        sheets.append({
            "name": ws.title, "rows": rows, "cols": cols,
            "cells": cells, "merged_cells": merged, "preview": preview,
        })
    return {"sheets": sheets, "row_count": max_rows, "col_count": max_cols, "warnings": warnings}


def import_to_document(db: Session, user, project: Project, data: ImportConfirm,
                       request: Request | None = None):
    ver = db.get(TemplateVersion, data.template_version_id)
    if not ver or ver.status not in {"published", "active"}:
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    tpl = db.get(Template, ver.template_id)
    if not tpl or tpl.status == "disabled":
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板已停用")
    if data.rows > settings.MAX_IMPORT_ROWS or data.cols > settings.MAX_IMPORT_COLS:
        err(400, "TOO_LARGE", "导入表格行列数超过限制")
    doc, _ = document_service.create_document(db, user, project, DocumentCreate(
        category_id=data.category_id, template_version_id=data.template_version_id,
        title=data.title, code="",
    ), request)
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    labels = {}
    for f in ver.field_schema.get("fields", []) or []:
        if isinstance(f, dict):
            name = f.get("name") or f.get("key")
            label = str(f.get("label", "")).strip()
            if name and label:
                labels[label] = name
    merged_data = dict(dd.data)
    headers = {}
    for idx in range(data.cols):
        key = f"{get_column_letter(idx+1)}1"
        label = str(data.cells.get(key, "")).strip()
        if label in labels:
            headers[labels[label]] = idx
    for name, idx in headers.items():
        col_letter = get_column_letter(idx + 1)
        values = [str(data.cells.get(f"{col_letter}{r}", ""))
                  for r in range(2, min(data.rows, 200) + 2)
                  if data.cells.get(f"{col_letter}{r}") is not None]
        merged_data[name] = values[0] if len(values) == 1 else values
    for f in ver.field_schema.get("fields", []) or []:
        if isinstance(f, dict) and f.get("type") == "dynamic_table":
            name = f.get("name") or f.get("key")
            rows = []
            for r in range(2, min(data.rows, 500) + 1):
                row = {str(fc.get("name") or fc.get("key")):
                       data.cells.get(f"{get_column_letter(ci+1)}{r}", "")
                       for ci, fc in enumerate(f.get("columns", []))}
                if any(v not in ("", None) for v in row.values()):
                    rows.append(row)
            if rows:
                merged_data[name] = rows
    layout = dict(ver.table_layout)
    layout["rows"] = data.rows
    layout["cols"] = data.cols
    layout["merges"] = data.merged_cells
    # 导入模板布局以新版本写入资料绑定：保持资料绑定原版本语义，
    # 这里仅将导入的结构存入资料单元格数据，不修改模板版本。
    save_payload = DocumentSaveIn(version=doc.version, data=merged_data,
                                  cells=data.cells, reason="Excel 导入",
                                  change_summary="由 Excel 导入生成")
    doc, _ = document_service.save_document(db, user, doc, save_payload, request)
    record_audit(db, request, "document.import_xlsx", "document", doc.id, doc.project_id,
                 {"rows": data.rows, "cols": data.cols, "title": data.title})
    db.commit()
    return doc
