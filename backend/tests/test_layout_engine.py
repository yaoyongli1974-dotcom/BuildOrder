"""v1.1 表格布局引擎：兼容性、资料级结构覆盖、XLSX 结构与 PDF 分页/页码。"""
import base64
import glob
import io
import json
import re
from pathlib import Path
import time
import zlib

from conftest import auth, login, register
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from app.core.database import SessionLocal
from app.main import app
from app.models.template import TemplateVersion
from app.services.template_service import validate_template

BASE = "/api/v1"


def _template_payload(code="LAYOUT-001", rows=12):
    return {
        "template_code": code,
        "template_name": "复杂布局检验记录（示例模板）",
        "category": "施工质量",
        "professional_type": "建筑工程",
        "applicable_region": "示例（不限地区）",
        "standard_reference": "示例模板，非法定表格",
        "source_note": "筑序原创示例，仅用于布局引擎验证",
        "field_schema": {"fields": [
            {"name": "project_name", "label": "工程名称", "type": "autofill",
             "autoFill": "project.name"},
            {"name": "item", "label": "检查项目", "type": "text"},
            {"name": "result", "label": "检查结果", "type": "text"},
        ]},
        "table_layout": {
            "rows": rows, "cols": 4, "headerRows": 2,
            "colWidths": [30, 30, 20, 20], "rowHeights": [12] * rows,
            "merges": [{"r1": 0, "c1": 0, "r2": 0, "c2": 3}],
            "styles": {"A1": {"bold": True, "align": "center", "font_size": 12}},
            "cellTypes": {"A3": {"type": "date"}, "B3": {"type": "number"}},
        },
        "print_config": {
            "page_size": "A4", "orientation": "portrait",
            "margins": {"top": 16, "bottom": 16, "left": 14, "right": 14},
            "signature": True, "font_size": 10,
        },
        "publish": True,
    }


def _pdf_stream_text(pdf: bytes) -> str:
    chunks: list[bytes] = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        raw = m.group(1).strip()
        try:
            raw = base64.a85decode(raw, adobe=True)
        except Exception:
            pass
        try:
            chunks.append(zlib.decompress(raw))
        except zlib.error:
            chunks.append(raw)

    def decode_literal(literal: bytes) -> str:
        out = bytearray()
        i = 0
        while i < len(literal):
            if literal[i] == 0x5C and i + 1 < len(literal):
                nxt = literal[i + 1]
                if 0x30 <= nxt <= 0x37:
                    j, octal = i + 1, ""
                    while j < len(literal) and len(octal) < 3 and 0x30 <= literal[j] <= 0x37:
                        octal += chr(literal[j])
                        j += 1
                    out.append(int(octal, 8))
                    i = j
                    continue
                out.append(nxt)
                i += 2
                continue
            out.append(literal[i])
            i += 1
        return bytes(out).decode("utf-16-be", "ignore")

    return "".join(
        decode_literal(m.group(1))
        for m in re.finditer(rb"\((.*?)(?<!\\)\)\s*Tj", b"\n".join(chunks), re.S)
    )


def _setup(c, username="layout_admin"):
    info = register(c, username)
    assert info["role"] == "system_admin"
    token = login(c, username)["access_token"]
    r = c.post(f"{BASE}/templates", json=_template_payload(), headers=auth(token))
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    with SessionLocal() as s:
        ver = s.execute(select(TemplateVersion).where(TemplateVersion.template_id == tid)).scalar()
        ver_id = ver.id
    pid = c.post(f"{BASE}/projects", json={
        "name": "布局引擎验证工程", "code": "LAYOUT-PRJ-01",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位",
    }, headers=auth(token)).json()["id"]
    cat = c.post(f"{BASE}/projects/{pid}/categories", json={"name": "检验记录"},
                 headers=auth(token)).json()["id"]
    did = c.post(f"{BASE}/projects/{pid}/documents", json={
        "category_id": cat, "template_version_id": ver_id,
        "title": "复杂布局检验记录", "code": "LAYOUT-DOC-01",
    }, headers=auth(token)).json()["id"]
    return token, pid, did, ver_id


def test_all_starter_templates_validate_with_v11_engine():
    files = sorted(glob.glob(str(Path(__file__).resolve().parents[2] / "templates" / "starter" / "*.json")))
    assert len(files) == 15
    for path in files:
        data = json.load(open(path, encoding="utf-8"))
        result = validate_template(data["field_schema"], data["table_layout"],
                                   data.get("validation_rules"), data.get("print_config"))
        assert result.valid, (path, result.errors)


def test_document_layout_override_roundtrip_and_invalid_rejected():
    with TestClient(app) as c:
        token, _pid, did, _ver = _setup(c, "layout_roundtrip")
        runtime_layout = {
            "rows": 14, "cols": 5, "headerRows": 2,
            "rowHeights": [12] * 14, "colWidths": [25, 25, 20, 15, 15],
            "merges": [
                {"r1": 0, "c1": 0, "r2": 0, "c2": 4},
                {"r1": 2, "c1": 1, "r2": 3, "c2": 2},
                {"r1": 4, "c1": 3, "r2": 5, "c2": 4},
            ],
            "cellTypes": {
                "A3": {"type": "date"},
                "B3": {"type": "number"},
                "C3": {"type": "select", "options": ["合格", "不合格"]},
                "D3": {"type": "signature"},
            },
            "repeatHeader": True, "showPageNumbers": True,
            "showTotalPages": True, "footer": "筑序布局引擎",
        }
        payload = {
            "version": 1,
            "data": {"project_name": "布局引擎验证工程", "item": "混凝土",
                     "result": "合格", "__layout": runtime_layout},
            "cells": {"A1": "复杂布局检验记录", "B2": "检查项", "B3": "12.5",
                      "C3": "合格", "D4": "签名"},
            "reason": "布局覆盖",
        }
        r = c.post(f"{BASE}/documents/{did}/save", json=payload, headers=auth(token))
        assert r.status_code == 200, r.text
        detail = c.get(f"{BASE}/documents/{did}", headers=auth(token)).json()
        got = detail["data"]["__layout"]
        assert got["rows"] == 14 and got["cols"] == 5
        assert len(got["merges"]) == 3
        assert got["cellTypes"]["C3"]["options"] == ["合格", "不合格"]
        assert detail["cells"]["B3"] == "12.5"

        bad_cases = [
            {"rows": 14, "cols": 5, "merges": [{"r1": 0, "c1": 0, "r2": 20, "c2": 1}]},
            {"rows": 14, "cols": 5, "merges": [
                {"r1": 2, "c1": 1, "r2": 3, "c2": 2},
                {"r1": 3, "c1": 2, "r2": 4, "c2": 3},
            ]},
            {"rows": 14, "cols": 5, "headerRows": 2,
             "merges": [{"r1": 1, "c1": 0, "r2": 2, "c2": 1}]},
            {"rows": 14, "cols": 5, "cellTypes": {"A1": {"type": "barcode"}}},
            {"rows": 14, "cols": 5,
             "cellTypes": {"A1": {"type": "select", "options": []}}},
        ]
        for case in bad_cases:
            r = c.post(f"{BASE}/documents/{did}/save", json={
                "version": 2, "data": {"__layout": case}, "cells": {}, "reason": "非法布局",
            }, headers=auth(token))
            assert r.status_code == 422, (case, r.text)
            assert r.json()["error"]["code"] == "INVALID_LAYOUT"

        # 旧资料兼容：__merges 与模板合并区域重叠时跳过冲突项，不得导致无法保存。
        r = c.post(f"{BASE}/documents/{did}/save", json={
            "version": 2,
            "data": {"__merges": [
                {"r1": 0, "c1": 0, "r2": 0, "c2": 2},
                {"r1": 5, "c1": 0, "r2": 6, "c2": 1},
            ]},
            "cells": {"A1": "旧版合并兼容"},
            "reason": "旧版 __merges 兼容",
        }, headers=auth(token))
        assert r.status_code == 200, r.text
        detail = c.get(f"{BASE}/documents/{did}", headers=auth(token)).json()
        assert len(detail["data"]["__merges"]) == 2


def test_xlsx_structure_and_pdf_page_numbers_and_repeat_header():
    with TestClient(app) as c:
        token, _pid, did, _ver = _setup(c, "layout_export")
        rows = 36
        merges = [
            {"r1": 0, "c1": 0, "r2": 1, "c2": 1},
            {"r1": 0, "c1": 2, "r2": 0, "c2": 4},
            {"r1": 2, "c1": 1, "r2": 3, "c2": 2},
        ]
        runtime = {
            "rows": rows, "cols": 5, "headerRows": 2,
            "rowHeights": [11] * rows, "colWidths": [24, 24, 20, 16, 16],
            "merges": merges,
            "cellTypes": {"A3": {"type": "date"}, "B3": {"type": "number"},
                          "C3": {"type": "select", "options": ["合格", "不合格"]}},
            "footer": "筑序分页验证",
        }
        cells = {"A1": "分页检验记录（表头）", "A3": "2026-12-01", "B3": "3.14", "C3": "合格"}
        for i in range(4, rows + 1):
            cells[f"A{i}"] = "混凝土浇筑质量检查记录" * 8
            cells[f"B{i}"] = "合格"
            cells[f"C{i}"] = "2026-12-01"
        # 非合并单元格的长文本必须自动增高并完整绘制，不能被行高截断。
        cells["A10"] = "混凝土浇筑质量检查记录" * 8 + "尾部标记END"
        started = time.monotonic()
        r = c.post(f"{BASE}/documents/{did}/save", json={
            "version": 1, "data": {"__layout": runtime, "item": "分页验证", "result": "合格"},
            "cells": cells, "reason": "分页验证",
        }, headers=auth(token))
        assert r.status_code == 200, r.text

        xlsx_job = c.post(f"{BASE}/documents/{did}/export/xlsx", headers=auth(token)).json()
        xlsx = c.get(f"{BASE}/exports/{xlsx_job['id']}", headers=auth(token)).content
        wb = load_workbook(io.BytesIO(xlsx))
        ws = wb["资料表格"]
        merged = {str(x) for x in ws.merged_cells.ranges}
        assert "A1:B2" in merged  # 表头内部跨行合并
        assert "B3:C4" in merged  # 0-index merge r1=2,c1=1,r2=3,c2=2 -> B3:C4
        assert ws["B3"].value == 3.14
        assert ws["A3"].number_format == "yyyy-mm-dd"
        assert ws.column_dimensions["A"].width > 5
        assert ws.row_dimensions[1].height >= 30
        assert ws.print_title_rows == "$1:$2"
        assert "第 &P 页 / 共 &N 页" in ws.oddFooter.center.text

        pdf_job = c.post(f"{BASE}/documents/{did}/export/pdf", headers=auth(token)).json()
        pdf = c.get(f"{BASE}/exports/{pdf_job['id']}", headers=auth(token)).content
        elapsed = time.monotonic() - started
        assert pdf.startswith(b"%PDF") and b"%%EOF" in pdf[-2048:]
        pages = len(re.findall(rb"/Type\s*/Page[^s]", pdf))
        assert pages >= 2
        text = _pdf_stream_text(pdf)
        assert f"共 {pages} 页" in text
        assert "第 1 页" in text
        assert "筑序分页验证" in text
        # 表头在每个表格页重复绘制；末页可能只承载字段/签字栏，不重复表头。
        assert text.count("分页检验记录（表头）") >= pages - 1
        assert text.count("分页检验记录（表头）") >= 2
        assert "尾部标记END" in text
        assert elapsed < 20


def test_table_row_and_cell_validation_rules():
    with TestClient(app) as c:
        register(c, "layout_rules")
        token = login(c, "layout_rules")["access_token"]
        payload = _template_payload(code="LAYOUT-RULES-01")
        payload["validation_rules"] = {"table_rules": {
            "required_cells": ["A3"],
            "cell_rules": [{"ref": "B3", "type": "number", "min": 0, "message": "B3 必须为非负数字"}],
            "row_rules": [{"row": 2, "required_cols": [0, 1], "message": "第 3 行必填"}],
        }}
        r = c.post(f"{BASE}/templates", json=payload, headers=auth(token))
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        with SessionLocal() as s:
            ver_id = s.execute(select(TemplateVersion.id).where(TemplateVersion.template_id == tid)).scalar()
        pid = c.post(f"{BASE}/projects", json={"name": "表格校验工程", "code": "RULE-PRJ"},
                     headers=auth(token)).json()["id"]
        cat = c.post(f"{BASE}/projects/{pid}/categories", json={"name": "记录"},
                     headers=auth(token)).json()["id"]
        did = c.post(f"{BASE}/projects/{pid}/documents", json={
            "category_id": cat, "template_version_id": ver_id, "title": "规则校验",
        }, headers=auth(token)).json()["id"]

        empty = c.post(f"{BASE}/documents/{did}/validate", headers=auth(token)).json()
        assert empty["valid"] is False
        fields = {i["field"] for i in empty["issues"]}
        assert {"A3", "B3"} <= fields

        r = c.post(f"{BASE}/documents/{did}/save", json={
            "version": 1, "data": {}, "cells": {"A3": "2026-12-01", "B3": "abc"},
        }, headers=auth(token))
        assert r.status_code == 200, r.text
        bad = c.post(f"{BASE}/documents/{did}/validate", headers=auth(token)).json()
        assert bad["valid"] is False
        assert any(i["field"] == "B3" and "非负数字" in i["message"] for i in bad["issues"])

        r = c.post(f"{BASE}/documents/{did}/save", json={
            "version": 2, "data": {}, "cells": {"A3": "2026-12-01", "B3": "12"},
        }, headers=auth(token))
        assert r.status_code == 200, r.text
        good = c.post(f"{BASE}/documents/{did}/validate", headers=auth(token)).json()
        assert good["valid"] is True, good


def test_invalid_table_rules_are_rejected_at_template_creation():
    with TestClient(app) as c:
        register(c, "layout_bad_rules")
        token = login(c, "layout_bad_rules")["access_token"]
        payload = _template_payload(code="LAYOUT-BAD-RULES-01")
        payload["validation_rules"] = {"table_rules": {
            "required_cells": ["Z99"],
            "cell_rules": [{"ref": "A999", "type": "barcode"}],
            "row_rules": [{"row": 999, "required_cols": ["ZZ"]}],
        }}
        r = c.post(f"{BASE}/templates", json=payload, headers=auth(token))
        assert r.status_code == 422, r.text
        details = r.json()["error"]["details"]
        joined = "\n".join(str(item) for item in details)
        assert "Z99" in joined and "A999" in joined and "999" in joined
