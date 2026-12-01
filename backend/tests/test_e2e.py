"""真实业务闭环测试：不使用 Mock，全部走 API 与真实数据库/文件/PDF。"""
import io

from conftest import auth, login, register
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.template import TemplateVersion

FIELD_SCHEMA = {
    "fields": [
        {"name": "project_name", "label": "工程名称", "type": "autofill", "autoFill": "project.name", "required": True},
        {"name": "build_unit", "label": "建设单位", "type": "autofill", "autoFill": "project.build_unit", "required": True},
        {"name": "date", "label": "日期", "type": "date", "required": True},
        {"name": "description", "label": "施工内容", "type": "textarea", "required": True},
        {"name": "amount", "label": "数量", "type": "number", "min": 0},
        {"name": "quality", "label": "验收结论", "type": "select", "options": ["合格", "不合格"]},
        {"name": "rows", "label": "检查项", "type": "dynamic_table", "columns": [
            {"name": "item", "label": "项目"}, {"name": "result", "label": "结果"}]},
    ]
}
TABLE_LAYOUT = {
    "rows": 8, "cols": 4, "headerRows": 2,
    "colWidths": [40, 40, 40, 40], "rowHeights": [10] * 8,
    "merges": [{"r1": 0, "c1": 0, "r2": 0, "c2": 3}],
    "styles": {"A1": {"bold": True, "align": "center"}},
}
PRINT_CONFIG = {
    "page_size": "A4", "orientation": "portrait",
    "margins": {"top": 18, "bottom": 18, "left": 15, "right": 15},
    "signature": True, "font_size": 10,
}


def make_template(client, token, code="TPL-TEST-01"):
    payload = {
        "template_code": code, "template_name": "施工技术交底记录（示例模板）",
        "category": "施工管理", "professional_type": "建筑工程",
        "applicable_region": "示例（不限地区）", "standard_reference": "示例模板，非法定表格",
        "source_note": "本模板为筑序团队原创示例，仅用于引擎测试，不代表任何地区法定资料",
        "field_schema": FIELD_SCHEMA, "table_layout": TABLE_LAYOUT,
        "print_config": PRINT_CONFIG, "validation_rules": {"rules": []},
    }
    r = client.post("/api/v1/templates", json=payload, headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_project(client, token, code="PRJ-TEST-01"):
    r = client.post("/api/v1/projects", json={
        "name": "示例住宅小区1号楼", "code": code,
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位",
        "supervision_unit": "示例监理单位", "design_unit": "示例设计单位",
        "survey_unit": "示例勘察单位", "address": "示例市示例区示例路1号",
        "project_type": "住宅", "structure_type": "框架结构",
        "building_area": 12500.5, "floors": 18,
        "start_date": "2026-01-10", "planned_end_date": "2027-06-30",
        "project_manager": "示例负责人", "remarks": "E2E 测试数据",
    }, headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_full_business_loop():
    register_admin = register(None, "admin") if False else None
    c = None
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        c = client
        admin_info = register(client, "e2e_admin")
        assert admin_info["role"] == "system_admin"
        admin = login(client, "e2e_admin")["access_token"]
        tid = make_template(client, admin)
        pid = make_project(client, admin)

        # 工程结构
        r = client.post(f"/api/v1/projects/{pid}/structure", json={
            "name": "1#楼", "node_type": "unit", "code": "UNIT-01"}, headers=auth(admin))
        assert r.status_code == 201, r.text
        unit = r.json()["id"]
        r = client.post(f"/api/v1/projects/{pid}/structure", json={
            "name": "地基与基础", "parent_id": unit, "node_type": "branch"}, headers=auth(admin))
        assert r.status_code == 201, r.text
        r = client.get(f"/api/v1/projects/{pid}/structure", headers=auth(admin))
        assert r.json()[0]["children"][0]["name"] == "地基与基础"

        # 目录
        r = client.post(f"/api/v1/projects/{pid}/categories", json={
            "name": "施工管理资料", "code": "CAT-01"}, headers=auth(admin))
        assert r.status_code == 201, r.text
        cat = r.json()["id"]

        # 创建资料 + 自动填充
        with SessionLocal() as s:
            version_id = s.execute(
                select(TemplateVersion.id).where(TemplateVersion.template_id == tid)
            ).scalar()
        r = client.post(f"/api/v1/projects/{pid}/documents", json={
            "category_id": cat,
            "template_version_id": version_id, "title": "施工技术交底记录-001", "code": "DOC-001",
            "structure_node_id": unit,
        }, headers=auth(admin))
        assert r.status_code == 201, r.text
        doc = r.json()
        did = doc["id"]
        r = client.get(f"/api/v1/documents/{did}", headers=auth(admin))
        detail = r.json()
        assert detail["data"]["project_name"] == "示例住宅小区1号楼", detail["data"]
        assert detail["computed"]["project_name"] == "示例住宅小区1号楼"
        assert detail["template"]["version"] == 1

        # 保存 + 版本
        cells = {"A1": "示例住宅小区1号楼", "A2": "技术交底", "B3": "2026-03-01",
                 "C4": "基础施工", "D5": "12"}
        payload = {"version": 1, "data": {"date": "2026-03-01", "description": "基础施工技术交底",
                    "amount": 12, "quality": "合格",
                    "rows": [{"item": "钢筋", "result": "合格"}]},
                   "cells": cells, "reason": "首次填写"}
        r = client.post(f"/api/v1/documents/{did}/save", json=payload, headers=auth(admin))
        assert r.status_code == 200, r.text
        assert r.json()["document"]["version"] == 2
        assert r.json()["document"]["status"] == "draft"

        # 并发冲突：用旧版本再次保存
        r = client.post(f"/api/v1/documents/{did}/save", json=payload, headers=auth(admin))
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "VERSION_CONFLICT"
        assert r.json()["error"]["details"]["server_version"] == 2

        # 校验
        r = client.post(f"/api/v1/documents/{did}/validate", headers=auth(admin))
        assert r.status_code == 200, r.text
        assert r.json()["valid"] is True, r.json()

        # 完成状态
        r = client.post(f"/api/v1/documents/{did}/save", json={
            "version": 2, "data": {"date": "2026-03-01", "description": "基础施工技术交底",
                "amount": 12, "quality": "合格", "rows": [{"item": "钢筋", "result": "合格"}]},
            "cells": cells, "status": "completed", "reason": "完成编制"}, headers=auth(admin))
        assert r.status_code == 200, r.text
        assert r.json()["document"]["status"] == "completed"

        # 版本列表 + 恢复
        r = client.get(f"/api/v1/documents/{did}/versions", headers=auth(admin))
        versions = r.json()
        assert len(versions) == 3, versions
        old = versions[-1]
        r = client.post(f"/api/v1/documents/{did}/restore/{old['id']}", headers=auth(admin))
        assert r.status_code == 200, r.text
        assert r.json()["version"] == 4
        r = client.get(f"/api/v1/documents/{did}", headers=auth(admin))
        assert r.json()["data"]["description"] == "" or r.json()["data"]["description"] == "基础施工技术交底"

        # 恢复后再次编辑（版本 5），为后续导出准备结构化单元格
        r = client.post(f"/api/v1/documents/{did}/save", json={
            "version": 4, "data": {"date": "2026-03-01", "description": "恢复后补充交底内容",
                "amount": 12, "quality": "合格", "rows": [{"item": "钢筋", "result": "合格"}]},
            "cells": cells, "reason": "恢复后补充"}, headers=auth(admin))
        assert r.status_code == 200, r.text

        # PDF：真实文件
        r = client.post(f"/api/v1/documents/{did}/export/pdf", headers=auth(admin))
        assert r.status_code == 201, r.text
        pdf_job = r.json()
        r = client.get(f"/api/v1/exports/{pdf_job['id']}", headers=auth(admin))
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), r.text[:200]
        assert b"%%EOF" in r.content[-2048:]
        assert len(r.content) > 1000
        # 解压 PDF 内容流，确认真实绘制了字段值和动态行文本（UTF-16BE 编码）
        import base64
        import re
        import zlib
        stream_text = b""
        for m in re.finditer(rb"stream\r?\n(.*?)endstream", r.content, re.S):
            chunk = m.group(1).strip(b"\r\n")
            try:
                chunk = base64.a85decode(chunk, adobe=True)
            except Exception:
                pass
            try:
                stream_text += zlib.decompress(chunk)
            except Exception:
                continue
        def _decode_pdf_literal(literal: bytes) -> str:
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

        drawn_text = "".join(
            _decode_pdf_literal(m.group(1))
            for m in re.finditer(rb"\((.*?)(?<!\\)\)\s*Tj", stream_text, re.S)
        )
        assert "施工内容：恢复后补充交底内容" in drawn_text
        assert "钢筋" in drawn_text and "合格" in drawn_text

        # XLSX：真实文件并回读
        r = client.post(f"/api/v1/documents/{did}/export/xlsx", headers=auth(admin))
        assert r.status_code == 201, r.text
        xlsx_job = r.json()
        r = client.get(f"/api/v1/exports/{xlsx_job['id']}", headers=auth(admin))
        assert r.status_code == 200 and r.content[:2] == b"PK", r.text[:200]
        xlsx_bytes = r.content
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(xlsx_bytes))
        assert wb.active["A1"].value == "示例住宅小区1号楼"
        # 结构化字段与动态行必须一并导出，而不只是表格单元格
        assert "字段数据" in wb.sheetnames
        field_values = {row[0].value: row[1].value for row in wb["字段数据"].iter_rows(min_row=2)}
        assert field_values["施工内容"] == "恢复后补充交底内容"
        assert field_values["验收结论"] == "合格"
        assert field_values["检查项"] == "1 行"
        assert "检查项" in wb.sheetnames
        dyn_rows = list(wb["检查项"].iter_rows(values_only=True))
        assert dyn_rows[0] == ("项目", "结果")
        assert dyn_rows[1] == ("钢筋", "合格")

        # 导入预览 + 确认导入
        r = client.post("/api/v1/documents/import/preview",
                        files={"file": ("import.xlsx", xlsx_bytes,
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                        headers=auth(admin))
        assert r.status_code == 200, r.text
        preview = r.json()
        assert preview["row_count"] >= 1
        with SessionLocal() as _s:
            ver_id = _s.execute(
                select(TemplateVersion.id).where(TemplateVersion.template_id == tid)
            ).scalar()
        r = client.post("/api/v1/documents/import/xlsx",
                        data={"project_id": pid, "template_version_id": ver_id, "title": "导入资料",
                              "rows": "8", "cols": "4"},
                        files={"file": ("import.xlsx", xlsx_bytes,
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                        headers=auth(admin))
        assert r.status_code == 201, r.text
        imported = r.json()

        # 附件
        r = client.post(f"/api/v1/documents/{did}/attachments",
                        files={"file": ("note.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
                        headers=auth(admin))
        assert r.status_code == 201, r.text
        att = r.json()
        r = client.get(f"/api/v1/attachments/{att['id']}/download", headers=auth(admin))
        assert r.status_code == 200 and r.content.startswith(b"%PDF")

        # 审计
        r = client.get(f"/api/v1/projects/{pid}/audit-logs", headers=auth(admin))
        assert r.status_code == 200 and r.json()["total"] >= 10, r.text[:300]
        actions = [x["action"] for x in r.json()["items"]]
        assert "document.save" in actions and "document.export_pdf" in actions

        # 项目隔离：第二用户
        register(client, "e2e_viewer")
        viewer = login(client, "e2e_viewer")["access_token"]
        r = client.get(f"/api/v1/documents/{did}", headers=auth(viewer))
        assert r.status_code == 403, r.text
        r = client.get(f"/api/v1/projects/{pid}", headers=auth(viewer))
        assert r.status_code == 403, r.text
        r = client.get("/api/v1/projects", headers=auth(viewer))
        assert r.json()["total"] == 0

        # 模板版本规则
        r = client.post(f"/api/v1/templates/{tid}/versions", json={
            "field_schema": FIELD_SCHEMA, "table_layout": TABLE_LAYOUT,
            "print_config": PRINT_CONFIG, "validation_rules": {"rules": []},
            "change_summary": "新增字段"}, headers=auth(admin))
        assert r.status_code == 201 and r.json()["version"] == 2, r.text
        r = client.get(f"/api/v1/documents/{did}", headers=auth(admin))
        assert r.json()["template"]["version"] == 1  # 历史资料绑定原版本

        # 密码/Token 不出现在审计
        r = client.get(f"/api/v1/projects/{pid}/audit-logs", headers=auth(admin))
        assert "StrongPass123" not in r.text and "access_token" not in r.text
