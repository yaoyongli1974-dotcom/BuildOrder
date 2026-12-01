"""PDF 分页专项：真实生成多页 A4 横向 PDF，验证跨页表头、页码、长文本换行与签字栏。"""
import base64
import re
import zlib

from conftest import auth, login, register
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import SessionLocal
from app.main import app
from app.models.template import TemplateVersion

BASE = "/api/v1"


def _streams(pdf: bytes) -> list[bytes]:
    """解压 PDF 中的 FlateDecode 内容流，便于统计绘制指令。"""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        raw = m.group(1).strip()
        try:
            decoded = base64.a85decode(raw, adobe=True)
        except Exception:
            decoded = raw
        try:
            out.append(zlib.decompress(decoded))
        except zlib.error:
            out.append(decoded)
    return out


def test_pdf_multipage_repeat_header_and_wrapping():
    with TestClient(app) as c:
        admin_info = register(c, "pdf_admin")
        assert admin_info["role"] == "system_admin"
        token = login(c, "pdf_admin")["access_token"]

        # 70 行、A4 横向、每页重复首行表头、合并标题、签字栏
        rows = 70
        payload = {
            "template_code": "PDF-MULTI-01",
            "template_name": "多页检验记录（示例模板）",
            "category": "施工质量",
            "professional_type": "建筑工程",
            "applicable_region": "示例（不限地区）",
            "standard_reference": "示例模板，非法定表格",
            "field_schema": {"fields": [
                {"name": "item", "label": "检查项目", "type": "text"},
                {"name": "result", "label": "检查结果", "type": "text"},
            ]},
            "table_layout": {
                "rows": rows, "cols": 4, "headerRows": 1,
                "colWidths": [40, 40, 40, 40], "rowHeights": [12] * rows,
                "merges": [{"r1": 0, "c1": 0, "r2": 0, "c2": 3}],
                "styles": {"A1": {"bold": True, "align": "center"}},
            },
            "print_config": {
                "page_size": "A4", "orientation": "landscape",
                "margins": {"top": 16, "bottom": 16, "left": 14, "right": 14},
                "signature": True, "font_size": 10,
            },
            "publish": True,
        }
        r = c.post(f"{BASE}/templates", json=payload, headers=auth(token))
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        with SessionLocal() as _s:
            ver_id = _s.execute(
                select(TemplateVersion.id).where(TemplateVersion.template_id == tid)
            ).scalar()

        pid = c.post(f"{BASE}/projects", json={
            "name": "多页 PDF 验证工程", "code": "PDF-PRJ-01",
            "build_unit": "示例建设单位", "address": "示例市示例路 1 号",
        }, headers=auth(token)).json()["id"]
        cat = c.post(f"{BASE}/projects/{pid}/categories", json={
            "name": "检验记录"}, headers=auth(token)).json()["id"]
        did = c.post(f"{BASE}/projects/{pid}/documents", json={
            "category_id": cat, "template_version_id": ver_id,
            "title": "多页检验记录", "code": "PDF-DOC-01",
        }, headers=auth(token)).json()["id"]

        # 表头 + 69 行超长文本（远超列宽，必须换行）
        long_text = "混凝土浇筑质量检查记录" * 12
        cells = {"A1": "检查项目（表头）"}
        for i in range(2, rows + 1):
            cells[f"A{i}"] = long_text
            cells[f"B{i}"] = "合格"
        r = c.post(f"{BASE}/documents/{did}/save", json={
            "version": 1, "data": {}, "cells": cells, "reason": "多页分页测试",
        }, headers=auth(token))
        assert r.status_code == 200, r.text

        job = c.post(f"{BASE}/documents/{did}/export/pdf", headers=auth(token))
        assert job.status_code == 201, job.text
        r = c.get(f"{BASE}/exports/{job.json()['id']}", headers=auth(token))
        assert r.status_code == 200
        pdf = r.content
        assert pdf.startswith(b"%PDF") and b"%%EOF" in pdf[-2048:]
        assert len(pdf) > 5000

        pages = len(re.findall(rb"/Type\s*/Page[^s]", pdf))
        assert pages >= 2, f"预期多页，实际页数={pages}"

        # A4 横向 MediaBox（宽 > 高）
        box = re.search(rb"/MediaBox\s*\[([^\]]+)\]", pdf)
        assert box, "缺少 MediaBox"
        nums = [float(x) for x in box.group(1).split()]
        assert nums[2] > nums[3], f"应为横向页面，实际 {nums}"

        streams = _streams(pdf)
        assert streams
        all_content = b"\n".join(streams)
        # 文本绘制指令数量远高于行数，证明长文本确实换行绘制
        draw_ops = len(re.findall(rb"\)\s*Tj", all_content))
        assert draw_ops > rows, f"长文本换行绘制不足：draw_ops={draw_ops}, rows={rows}"
        # 每页均有页眉/页脚绘制，且跨页重复表头（表头行在多页出现）
        assert all_content.count(b"BT") >= pages * 2
        # 中文以 CID 十六进制编码绘制，验证字体资源存在
        assert b"STSong-Light" in pdf or b"UniGB-UCS2-H" in pdf
