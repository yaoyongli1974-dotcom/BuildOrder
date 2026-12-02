"""v1.2 模板治理、公式、规则与历史资料迁移的真实 API 集成测试。"""
from fastapi.testclient import TestClient

from app.main import app


BASE = "/api/v1"


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register(c, username):
    r = c.post(f"{BASE}/auth/register", json={
        "username": username, "email": f"{username}@example.com",
        "password": "StrongPass123!"})
    assert r.status_code == 201, r.text
    return r.json()


def _login(c, username):
    r = c.post(f"{BASE}/auth/login", json={
        "username": username, "password": "StrongPass123!"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _template_payload(code, fields, rules=None, formulas=None, rows=3, cols=3, **meta):
    return {
        "template_code": code, "template_name": f"{code} 模板",
        "category": meta.pop("category", "施工管理"),
        "professional_type": meta.pop("professional_type", "建筑工程"),
        "applicable_region": meta.pop("applicable_region", "示例地区"),
        "standard_reference": "示例标准，非法定表格",
        "source_note": "筑序测试原创模板",
        "field_schema": {"fields": fields},
        "table_layout": {"rows": rows, "cols": cols, "headerRows": 1},
        "validation_rules": rules or {},
        "print_config": {"page_size": "A4", "orientation": "portrait"},
        "formulas": formulas or {},
        "publish": True,
        **meta,
    }


def _project(c, token, code):
    r = c.post(f"{BASE}/projects", json={"name": f"{code} 工程", "code": code},
               headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _doc(c, token, pid, ver_id, title="v1.2 测试资料"):
    r = c.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver_id, "title": title}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _save(c, token, did, version, data, cells, status=None):
    payload = {"version": version, "data": data, "cells": cells,
               "reason": "测试保存"}
    if status:
        payload["status"] = status
    return c.post(f"{BASE}/documents/{did}/save", json=payload, headers=_auth(token))


def test_template_governance_metadata_filters_lifecycle_and_history():
    with TestClient(app) as c:
        _register(c, "gov_admin")
        admin = _login(c, "gov_admin")
        _register(c, "gov_other")
        other = _login(c, "gov_other")

        payload = _template_payload(
            "GOV-001", [{"name": "a", "label": "A", "type": "text", "required": True}],
            category="质量验收", professional_type="土建", applicable_region="示例省",
            document_type="检验批", project_type="住宅", standard_code="GB-EXAMPLE",
            standard_name="示例验收标准", standard_version="2026版",
            standard_effective_date="2026-01-01",
            standard_expiry_date="2030-12-31", keywords="混凝土,验收",
            applicable_scope="仅用于引擎测试", visibility="public")
        r = c.post(f"{BASE}/templates", json=payload, headers=_auth(admin))
        assert r.status_code == 201, r.text
        tpl = r.json()
        tid = tpl["id"]
        assert tpl["status"] == "published" and tpl["standard_code"] == "GB-EXAMPLE"
        assert tpl["standard_effective_date"] == "2026-01-01"

        r = c.get(f"{BASE}/templates", params={"category": "质量验收",
                                               "professional_type": "土建",
                                               "standard_version": "2026版",
                                               "effective_only": "true"},
                  headers=_auth(other))
        assert r.status_code == 200 and r.json()["total"] == 1

        r = c.get(f"{BASE}/templates/meta", headers=_auth(admin))
        meta = r.json()
        assert "质量验收" in meta["categories"] and "土建" in meta["professional_types"]
        assert "2026版" in meta["standard_versions"]

        private = _template_payload(
            "GOV-PRIVATE", [{"name": "x", "label": "X", "type": "text"}],
            visibility="private")
        r = c.post(f"{BASE}/templates", json=private, headers=_auth(admin))
        assert r.status_code == 201, r.text
        private_id = r.json()["id"]
        assert c.get(f"{BASE}/templates/{private_id}", headers=_auth(other)).status_code == 404
        assert c.get(f"{BASE}/templates", params={"search": "GOV-PRIVATE"},
                     headers=_auth(other)).json()["total"] == 0

        detail = c.get(f"{BASE}/templates/{tid}", headers=_auth(admin)).json()
        ver1 = detail["versions"][0]
        pid = _project(c, admin, "GOV-PRJ")
        doc = _doc(c, admin, pid, ver1["id"])
        assert _save(c, admin, doc["id"], 1, {"a": "历史资料"}, {"A2": "历史资料"}).status_code == 200

        # 状态机：published -> deprecated 必须有原因；历史资料仍可打开和保存。
        assert c.patch(f"{BASE}/templates/{tid}/status", json={"status": "deprecated"},
                       headers=_auth(admin)).status_code == 422
        r = c.patch(f"{BASE}/templates/{tid}/status",
                    json={"status": "deprecated", "reason": "示例标准已更新"}, headers=_auth(admin))
        assert r.status_code == 200 and r.json()["status"] == "deprecated", r.text
        assert c.get(f"{BASE}/documents/{doc['id']}", headers=_auth(admin)).status_code == 200
        assert _save(c, admin, doc["id"], 2, {"a": "历史资料-继续维护"},
                     {"A2": "历史资料-继续维护"}).status_code == 200

        # 停用后禁止新建资料，但历史资料读取/保存/导出不受影响。
        r = c.patch(f"{BASE}/templates/{tid}/status",
                    json={"status": "disabled", "reason": "退出使用"}, headers=_auth(admin))
        assert r.status_code == 200 and r.json()["status"] == "disabled"
        assert c.post(f"{BASE}/projects/{pid}/documents", json={
            "template_version_id": ver1["id"], "title": "禁止新建"},
            headers=_auth(admin)).status_code == 404
        assert c.get(f"{BASE}/documents/{doc['id']}", headers=_auth(admin)).status_code == 200
        assert _save(c, admin, doc["id"], 3, {"a": "停用后仍可维护"},
                     {"A2": "停用后仍可维护"}).status_code == 200
        r = c.post(f"{BASE}/documents/{doc['id']}/export/pdf", headers=_auth(admin))
        assert r.status_code == 201, r.text
        assert c.get(f"{BASE}/exports/{r.json()['id']}", headers=_auth(admin)).content.startswith(b"%PDF")

        from sqlalchemy import select
        from app.core.database import SessionLocal
        from app.models.audit import AuditLog
        with SessionLocal() as session:
            actions = set(session.execute(select(AuditLog.action)).scalars())
        assert "template.status_change" in actions


def test_formula_engine_calculates_rejects_cycles_and_unsafe_expressions():
    with TestClient(app) as c:
        _register(c, "formula_admin")
        admin = _login(c, "formula_admin")
        fields = [
            {"name": "a", "label": "A", "type": "text"},
            {"name": "b", "label": "B", "type": "number"},
        ]
        formulas = {"D1": "=SUM(B1:B3)", "D2": "=ROUND(D1/3,2)",
                    "D3": "=AVERAGE(B1:B3)"}
        r = c.post(f"{BASE}/templates", json=_template_payload(
            "FORM-001", fields, formulas=formulas, rows=5, cols=4), headers=_auth(admin))
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        ver = c.get(f"{BASE}/templates/{tid}/versions", headers=_auth(admin)).json()[0]
        pid = _project(c, admin, "FORM-PRJ")
        doc = _doc(c, admin, pid, ver["id"])
        did = doc["id"]

        r = _save(c, admin, did, 1, {"a": "x", "b": 1},
                  {"B1": "1", "B2": "2.5", "B3": "3"})
        assert r.status_code == 200, r.text
        detail = c.get(f"{BASE}/documents/{did}", headers=_auth(admin)).json()
        assert detail["formula_results"]["D1"] == "6.5"
        assert detail["formula_results"]["D2"] == "2.17"
        assert detail["formula_results"]["D3"].startswith("2.1666")
        assert detail["formula_errors"] == {}

        # 除零、文本参与求和与非法类型均明确报错，不伪装为有效结果。
        r = _save(c, admin, did, 2, {"a": "x", "b": 1},
                  {"B1": "1", "B2": "文本", "B3": "0"})
        assert r.status_code == 200
        detail = c.get(f"{BASE}/documents/{did}", headers=_auth(admin)).json()
        assert "D1" in detail["formula_errors"] and "D2" in detail["formula_errors"]
        assert detail["formula_results"].get("D1") is None

        # 完成状态与正式导出必须被公式错误阻断。
        r = _save(c, admin, did, 3, {"a": "x", "b": 1},
                  {"B1": "1", "B2": "文本", "B3": "0"}, status="completed")
        assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_FAILED"
        assert c.post(f"{BASE}/documents/{did}/export/pdf",
                      headers=_auth(admin)).status_code == 422

        # 循环引用在保存阶段拒绝。
        cyc = c.post(f"{BASE}/templates", json=_template_payload(
            "FORM-CYCLE", fields, formulas={"A1": "=A2", "A2": "=A1"}), headers=_auth(admin))
        assert cyc.status_code == 422 and ("循环" in cyc.text or "CIRCULAR" in cyc.text), cyc.text
        token_c = admin
        pid2 = _project(c, token_c, "CYCLE-PRJ")
        ver2 = c.get(f"{BASE}/templates/{tid}/versions", headers=_auth(admin)).json()[0]
        # 直接保存资料级循环公式，不能绕过模板级校验。
        doc2 = _doc(c, admin, pid2, ver2["id"])
        r = _save(c, admin, doc2["id"], 1, {"a": "x", "b": 1, "__formulas": {"C3": "=C4", "C4": "=C3"}},
                  {"B1": "1"})
        assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_FORMULA"

        # 恶意表达式只能被解析器拒绝，绝不执行代码。
        for expr in ("=__import__('os').system('id')", "=SUM(A1:A2);DROP TABLE users",
                     "=EVIL(1)", "=1e999999"):
            er = c.post(f"{BASE}/templates", json=_template_payload(
                f"FORM-BAD-{abs(hash(expr)) % 100000}", fields,
                formulas={"C3": expr}), headers=_auth(admin))
            assert er.status_code == 422, (expr, er.text)


def test_rule_engine_error_locations_and_completion_export_policy():
    with TestClient(app) as c:
        _register(c, "rule_admin")
        admin = _login(c, "rule_admin")
        rules = {"table_rules": {
            "required_cells": ["B2"],
            "cell_rules": [
                {"ref": "B2", "type": "integer", "min": 0, "max": 10,
                 "message": "B2 必须是 0-10 的整数", "severity": "error"},
                {"ref": "C2", "type": "text_length", "max_length": 3,
                 "message": "C2 最多 3 字", "severity": "warning"},
            ],
            "row_rules": [{"row": 2, "required_cols": ["A", "B"], "message": "第 3 行必填"}],
            "total_rules": [{"cell": "D2", "formula": "=SUM(B2:B3)", "min": 0,
                             "message": "合计不能为负"}],
        }}
        fields = [{"name": "remark", "label": "备注", "type": "text"}]
        r = c.post(f"{BASE}/templates", json=_template_payload(
            "RULE-001", fields, rules=rules, rows=5, cols=4), headers=_auth(admin))
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        ver = c.get(f"{BASE}/templates/{tid}/versions", headers=_auth(admin)).json()[0]
        pid = _project(c, admin, "RULE-PRJ")
        did = _doc(c, admin, pid, ver["id"])["id"]

        r = _save(c, admin, did, 1, {"remark": "空表"}, {})
        assert r.status_code == 200
        result = c.post(f"{BASE}/documents/{did}/validate", headers=_auth(admin)).json()
        assert result["valid"] is False and result["error_count"] >= 2
        fields_hit = {i["field"] for i in result["issues"]}
        assert "B2" in fields_hit and "A3" in fields_hit
        issue = next(i for i in result["issues"] if i["field"] == "B2")
        assert issue["rule_type"] == "required" and issue["coordinate"] == "B2"
        assert issue["row_index"] == 1 and issue["column_index"] == 1

        r = _save(c, admin, did, 2, {"remark": "空表"}, {}, status="completed")
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "VALIDATION_FAILED"

        # 警告不阻断完成；错误阻断。
        r = _save(c, admin, did, 2, {"remark": "完成"},
                  {"A3": "项目", "B2": "5", "B3": "2", "C2": "太长警告",
                   "D2": "7"}, status="completed")
        assert r.status_code == 200, r.text
        result = c.post(f"{BASE}/documents/{did}/validate", headers=_auth(admin)).json()
        assert any(i["severity"] == "warning" and i["field"] == "C2" for i in result["issues"])

        # B2 越界 -> 阻止完成与导出，并定位到具体单元格。
        r = _save(c, admin, did, 3, {"remark": "越界"},
                  {"A3": "项目", "B2": "99", "B3": "2", "C2": "ok",
                   "D2": "101"}, status="completed")
        assert r.status_code == 422
        issues = r.json()["error"]["details"]
        bad = next(i for i in issues if i["coordinate"] == "B2")
        assert bad["rule_type"] == "max" and bad["actual_value"] == "99"
        r = _save(c, admin, did, 3, {"remark": "越界"},
                  {"A3": "项目", "B2": "99", "B3": "2", "C2": "ok",
                   "D2": "101"})
        assert r.status_code == 200
        assert c.post(f"{BASE}/documents/{did}/export/xlsx",
                      headers=_auth(admin)).status_code == 422


def test_template_migration_preview_rollback_and_history_compatibility():
    with TestClient(app) as c:
        _register(c, "mig_admin")
        admin = _login(c, "mig_admin")
        v1_fields = [{"name": "a", "label": "A", "type": "text", "required": True},
                     {"name": "b", "label": "B", "type": "number"}]
        r = c.post(f"{BASE}/templates", json=_template_payload(
            "MIG-001", v1_fields, rows=4, cols=3), headers=_auth(admin))
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        ver1 = c.get(f"{BASE}/templates/{tid}/versions", headers=_auth(admin)).json()[0]
        pid = _project(c, admin, "MIG-PRJ")
        did = _doc(c, admin, pid, ver1["id"])["id"]
        r = _save(c, admin, did, 1, {"a": "原始内容", "b": 2},
                  {"A2": "原始内容", "B2": "2"})
        assert r.status_code == 200

        v2_fields = [{"name": "a_name", "label": "A 新", "type": "text", "required": True},
                     {"name": "b", "label": "B", "type": "number"},
                     {"name": "c", "label": "C", "type": "select",
                      "options": ["默认", "其他"], "default": "默认", "required": True}]
        r = c.post(f"{BASE}/templates/{tid}/versions", json={
            "field_schema": {"fields": v2_fields},
            "table_layout": {"rows": 4, "cols": 3, "headerRows": 1},
            "validation_rules": {"table_rules": {"required_cells": ["B2"]}},
            "print_config": {"page_size": "A4"},
            "formulas": {}, "change_summary": "字段重命名与整数化", "publish": True,
        }, headers=_auth(admin))
        assert r.status_code == 201, r.text
        ver2 = r.json()

        mapping = {"field_mappings": [
                       {"source": "a", "target": "a_name"},
                       {"source": "b", "target": "b", "type": "integer"}],
                   "layout": "target", "allow_unmapped": False}
        preview = c.post(f"{BASE}/documents/{did}/migrations/preview", json={
            "target_template_version_id": ver2["id"], "mapping": mapping},
            headers=_auth(admin))
        assert preview.status_code == 200, preview.text
        pv = preview.json()
        assert pv["added_fields"] == ["c"] and pv["removed_fields"] == []
        assert any(x["source"] == "a" and x["target"] == "a_name" for x in pv["changed_fields"])
        assert any(x["source"] == "b" and x["type"] == "integer" for x in pv["field_mappings"])
        assert pv["can_migrate"] is True, {k: pv[k] for k in ("can_migrate", "errors", "conflicts", "validation", "lost_cells")}
        # 预览只读。
        assert c.get(f"{BASE}/documents/{did}", headers=_auth(admin)).json()["document"]["version"] == 2

        run = c.post(f"{BASE}/documents/{did}/migrations", json={
            "target_template_version_id": ver2["id"], "mapping": mapping,
            "expected_version": 2, "reason": "升级到整数数量字段"}, headers=_auth(admin))
        assert run.status_code == 200, run.text
        migration = run.json()
        assert migration["migration_status"] == "completed"
        assert migration["source_template_version_id"] == ver1["id"]
        assert migration["target_template_version_id"] == ver2["id"]

        detail = c.get(f"{BASE}/documents/{did}", headers=_auth(admin)).json()
        assert detail["document"]["version"] == 3
        assert detail["data"]["a_name"] == "原始内容"
        assert detail["data"]["b"] == 2 and isinstance(detail["data"]["b"], int)
        assert detail["data"]["c"] == "默认"
        assert detail["template"]["id"] == tid
        versions = c.get(f"{BASE}/documents/{did}/versions", headers=_auth(admin)).json()
        old = next(v for v in versions if v["version"] == 2)
        assert old["data"]["a"] == "原始内容"
        assert old["template_version_id"] == ver1["id"]

        # 并发版本不符必须拒绝。
        stale = c.post(f"{BASE}/documents/{did}/migrations", json={
            "target_template_version_id": ver2["id"], "mapping": mapping,
            "expected_version": 2, "reason": "过期预览"}, headers=_auth(admin))
        assert stale.status_code in (400, 409)

        # 目标版本增加必填且无默认值字段：预览禁止迁移，执行失败且资料不变。
        r = c.post(f"{BASE}/templates/{tid}/versions", json={
            "field_schema": {"fields": v2_fields + [
                {"name": "d", "label": "D", "type": "text", "required": True}]},
            "table_layout": {"rows": 4, "cols": 3, "headerRows": 1},
            "validation_rules": {}, "print_config": {}, "formulas": {},
            "change_summary": "新增必填字段", "publish": True,
        }, headers=_auth(admin))
        assert r.status_code == 201, r.text
        ver3 = r.json()
        preview3 = c.post(f"{BASE}/documents/{did}/migrations/preview", json={
            "target_template_version_id": ver3["id"], "mapping": {}}, headers=_auth(admin))
        assert preview3.status_code == 200
        assert preview3.json()["can_migrate"] is False
        before = c.get(f"{BASE}/documents/{did}", headers=_auth(admin)).json()["document"]["version"]
        run3 = c.post(f"{BASE}/documents/{did}/migrations", json={
            "target_template_version_id": ver3["id"], "mapping": {},
            "expected_version": before, "reason": "缺失必填"}, headers=_auth(admin))
        assert run3.status_code == 422
        assert c.get(f"{BASE}/documents/{did}", headers=_auth(admin)).json()["document"]["version"] == before

        records = c.get(f"{BASE}/documents/{did}/migrations", headers=_auth(admin)).json()
        assert len(records) == 1 and records[0]["migration_status"] == "completed"
        logs = c.get(f"{BASE}/projects/{pid}/audit-logs", headers=_auth(admin)).json()
        assert any(x["action"] == "document.migrate" for x in logs["items"])
