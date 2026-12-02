"""v1.4 产品闭环：工作台、目录、质量、批量任务、套餐权益、AI 建议测试。"""
import io
import json
import zipfile

BASE = "/api/v1"


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register(c, username):
    r = c.post(f"{BASE}/auth/register", json={
        "username": username, "email": f"{username}@example.com",
        "password": "StrongPass123!", "full_name": username})
    assert r.status_code == 201, r.text
    return r.json()


def _login(c, username):
    r = c.post(f"{BASE}/auth/login", json={
        "username": username, "password": "StrongPass123!"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _template(c, token, code, fields=None):
    r = c.post(f"{BASE}/templates", json={
        "template_code": code, "template_name": f"{code} 模板",
        "field_schema": {"fields": fields or [
            {"name": "a", "label": "A", "type": "text", "required": True},
            {"name": "project_name", "label": "工程名称", "type": "text"}]},
        "table_layout": {"rows": 4, "cols": 3, "headerRows": 1},
        "visibility": "public", "publish": True,
        "project_type": "住宅", "document_type": "检验批",
        "tags": "主体,验收", "stages": "主体结构",
        "document_category": "施工记录", "usage_notes": "测试模板说明",
    }, headers=_auth(token))
    assert r.status_code == 201, r.text
    tpl = r.json()
    detail = c.get(f"{BASE}/templates/{tpl['id']}", headers=_auth(token)).json()
    return tpl, detail["versions"][0]


def _project(c, token, code="V14-P1"):
    r = c.post(f"{BASE}/projects", json={
        "name": f"{code} 工程", "code": code, "project_type": "住宅",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _doc(c, token, pid, ver_id, title, data=None):
    r = c.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver_id, "title": title}, headers=_auth(token))
    assert r.status_code == 201, r.text
    doc = r.json()
    if data is not None:
        detail = c.get(f"{BASE}/documents/{doc['id']}", headers=_auth(token)).json()
        s = c.post(f"{BASE}/documents/{doc['id']}/save", json={
            "version": detail["document"]["version"], "data": data, "cells": {},
            "reason": "测试"}, headers=_auth(token))
        assert s.status_code == 200, s.text
        doc = s.json()["document"]
    return doc


def _setup(c, username="v14_admin"):
    _register(c, username)
    token = _login(c, username)
    tpl, ver = _template(c, token, "V14-T1")
    pid = _project(c, token)
    return token, tpl, ver, pid


def test_workbench_uses_real_statistics(client):
    token, tpl, ver, pid = _setup(client)
    d1 = _doc(client, token, pid, ver["id"], "已完成资料", {"a": "1"})
    d2 = _doc(client, token, pid, ver["id"], "编制中资料")
    r = client.patch(f"{BASE}/documents/{d1['id']}", json={"status": "completed"},
                     headers=_auth(token))
    assert r.status_code == 200, r.text
    r = client.post(f"{BASE}/projects/{pid}/categories", json={"name": "施工记录", "code": "C1"},
                    headers=_auth(token))
    assert r.status_code in (200, 201), r.text

    wb = client.get(f"{BASE}/projects/{pid}/workbench", headers=_auth(token))
    assert wb.status_code == 200, wb.text
    data = wb.json()
    assert data["totals"]["documents"] == 2
    assert data["totals"]["completed"] == 1
    assert data["status_counts"]["completed"] == 1
    assert data["completion_rate"] == 50.0
    assert len(data["members"]) == 1
    assert data["quality"]["open_issues"]["error"] == 0
    assert data["units"]["build_unit"] == "示例建设单位"
    assert len(data["recent_activity"]) >= 1

    usage = client.get(f"{BASE}/projects/{pid}/template-usage", headers=_auth(token)).json()
    assert usage == [{"template_id": tpl["id"], "template_version_id": ver["id"],
                      "document_count": 2}]


def test_catalog_versioning_and_merge_does_not_delete_history(client):
    token, tpl, ver, pid = _setup(client, "v14_cat")
    payload = {"code": "CAT-A", "name": "房建目录", "engineering_type": "住宅",
               "items": [{"code": "N1", "name": "施工管理", "children": [
                   {"code": "N1-1", "name": "施工记录"}]}]}
    r = client.post(f"{BASE}/catalogs", json=payload, headers=_auth(token))
    assert r.status_code == 201, r.text
    v1 = r.json()
    assert v1["status"] == "draft" and v1["version"] == 1
    assert client.get(f"{BASE}/catalogs", headers=_auth(token)).json() == []
    assert client.post(f"{BASE}/catalogs/{v1['id']}/publish",
                       headers=_auth(token)).status_code == 200

    prev = client.post(f"{BASE}/projects/{pid}/catalog/apply",
                       json={"catalog_id": v1["id"], "mode": "preview"},
                       headers=_auth(token)).json()
    assert prev["create_count"] == 2 and prev["conflicts"] == []
    applied = client.post(f"{BASE}/projects/{pid}/catalog/apply",
                          json={"catalog_id": v1["id"], "mode": "merge"},
                          headers=_auth(token)).json()
    assert len(applied["created"]) == 2

    payload2 = json.loads(json.dumps(payload))
    payload2["items"][0]["children"].append({"code": "N1-2", "name": "隐蔽验收"})
    r = client.post(f"{BASE}/catalogs/{v1['id']}/versions", json=payload2,
                    headers=_auth(token))
    assert r.status_code == 201, r.text
    v2 = r.json()
    assert v2["version"] == 2 and v2["status"] == "draft"
    assert client.post(f"{BASE}/catalogs/{v2['id']}/publish",
                       headers=_auth(token)).status_code == 200
    listed = client.get(f"{BASE}/catalogs", headers=_auth(token)).json()
    assert len(listed) == 1 and listed[0]["version"] == 2

    again = client.post(f"{BASE}/projects/{pid}/catalog/apply",
                        json={"catalog_id": v2["id"], "mode": "merge"},
                        headers=_auth(token)).json()
    assert again["created"] == ["N1-2"] and again["updated"] == []
    cats = client.get(f"{BASE}/projects/{pid}/categories", headers=_auth(token)).json()
    flat = []
    def walk(nodes):
        for n in nodes:
            flat.append(n)
            walk(n.get("children") or [])
    walk(cats)
    assert len(flat) == 3  # 历史分类保留，未重复创建

    link = client.get(f"{BASE}/projects/{pid}/catalog", headers=_auth(token)).json()["catalog"]
    assert link["catalog_code"] == "CAT-A" and link["catalog_version"] == 2


def test_quality_single_document_and_advanced_gate(client):
    token, tpl, ver, pid = _setup(client, "v14_q")
    bad = _doc(client, token, pid, ver["id"], "缺字段资料")
    good = _doc(client, token, pid, ver["id"], "正常资料", {"a": "ok"})
    r = client.post(f"{BASE}/projects/{pid}/quality/check",
                    json={"document_ids": [bad["id"]]}, headers=_auth(token))
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["run"]["status"] == "completed"
    assert result["run"]["error_count"] >= 1
    issue = next(i for i in result["issues"] if i["rule_code"] == "required")
    assert issue["document_id"] == bad["id"] and issue["severity"] == "error"
    assert issue["suggestion"]

    blocked = client.post(f"{BASE}/projects/{pid}/quality/check",
                          json={"document_ids": [bad["id"], good["id"]]},
                          headers=_auth(token))
    assert blocked.status_code == 402, blocked.text
    assert blocked.json()["error"]["code"] == "PLAN_FEATURE_REQUIRED"

    summary = client.get(f"{BASE}/projects/{pid}/quality/summary",
                         headers=_auth(token)).json()
    assert summary["open"]["error"] >= 1
    resolved = client.post(
        f"{BASE}/projects/{pid}/quality/issues/{issue['id']}/resolve",
        headers=_auth(token))
    assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"


def test_generation_idempotent_and_partial_retry(client):
    token, tpl, ver, pid = _setup(client, "v14_gen")
    body = {"template_version_id": ver["id"], "count": 3, "title_prefix": "批量-",
            "title_start": 1, "idempotency_key": "gen-key-1",
            "common_data": {"a": "公共值"}}
    first = client.post(f"{BASE}/projects/{pid}/generation-jobs", json=body,
                        headers=_auth(token))
    assert first.status_code == 201, first.text
    job = first.json()
    assert job["status"] in {"queued", "running", "completed", "partial_failed"}, job
    second = client.post(f"{BASE}/projects/{pid}/generation-jobs", json=body,
                         headers=_auth(token))
    assert second.status_code == 201 and second.json()["id"] == job["id"]

    docs = client.get(f"{BASE}/projects/{pid}/documents", headers=_auth(token)).json()["items"]
    assert len(docs) == 3
    titles = sorted(d["title"] for d in docs)
    assert titles == ["批量-1", "批量-2", "批量-3"]
    detail = client.get(f"{BASE}/documents/{docs[0]['id']}",
                        headers=_auth(token)).json()
    assert detail["data"]["a"] == "公共值"

    detail_job = client.get(f"{BASE}/projects/{pid}/generation-jobs/{job['id']}",
                            headers=_auth(token)).json()
    assert detail_job["job"]["succeeded_count"] == 3
    assert all(i["status"] == "succeeded" for i in detail_job["items"])
    retried = client.post(f"{BASE}/projects/{pid}/generation-jobs/{job['id']}/retry",
                          headers=_auth(token))
    assert retried.status_code == 422
    assert retried.json()["error"]["code"] == "NOTHING_TO_RETRY"

    # 部分失败重试：模拟一条失败明细后重试，只为失败项补建资料
    from app.core.database import SessionLocal
    from app.models.product import GenerationJobItem
    db = SessionLocal()
    try:
        item = db.query(GenerationJobItem).filter_by(job_id=job["id"]).first()
        item.status, item.document_id, item.error_code = "failed", None, "INJECTED"
        item.error_message = "模拟失败"
        db.commit()
    finally:
        db.close()
    retried = client.post(f"{BASE}/projects/{pid}/generation-jobs/{job['id']}/retry",
                          headers=_auth(token))
    assert retried.status_code == 200, retried.text
    docs_after = client.get(f"{BASE}/projects/{pid}/documents",
                            headers=_auth(token)).json()["items"]
    assert len(docs_after) == 4


def test_export_batch_zip_integrity_and_manifest(client):
    token, tpl, ver, pid = _setup(client, "v14_exp")
    d1 = _doc(client, token, pid, ver["id"], "导出资料一", {"a": "1"})
    d2 = _doc(client, token, pid, ver["id"], "导出资料二", {"a": "2"})
    r = client.post(f"{BASE}/projects/{pid}/export-batches", json={
        "export_format": "xlsx", "document_ids": [d1["id"], d2["id"]]},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    batch = r.json()
    detail = client.get(f"{BASE}/projects/{pid}/export-batches/{batch['id']}",
                        headers=_auth(token)).json()
    assert detail["status"] == "completed", detail
    assert detail["succeeded_count"] == 2, detail

    dl = client.get(f"{BASE}/projects/{pid}/export-batches/{batch['id']}/download",
                    headers=_auth(token))
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("application/zip")
    zf = zipfile.ZipFile(io.BytesIO(dl.content))
    assert zf.testzip() is None
    names = zf.namelist()
    assert "manifest.json" in names
    assert len([n for n in names if n.endswith(".xlsx")]) == 2
    for n in names:
        if n.endswith(".xlsx"):
            assert zf.read(n)[:2] == b"PK"
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["format"] == "xlsx"
    assert len(manifest["entries"]) == 2
    assert all(e["status"] == "done" and e["size"] > 0 and len(e["sha256"]) == 64
               for e in manifest["entries"])


def test_plan_entitlements_and_backend_quota(client):
    token, tpl, ver, pid = _setup(client, "v14_plan")
    plans = client.get(f"{BASE}/billing/plans", headers=_auth(token)).json()
    assert {p["code"] for p in plans} >= {"free", "pro", "team", "enterprise"}
    ent = client.get(f"{BASE}/billing/entitlements", headers=_auth(token)).json()
    assert ent["plan_code"] == "free" and ent["features"]["quality_advanced"] is False
    usage = client.get(f"{BASE}/billing/usage", headers=_auth(token)).json()
    assert usage["metrics"]["projects"] == 1 and usage["metrics"]["documents"] == 0

    sub = client.post(f"{BASE}/billing/subscribe", json={"plan_code": "pro"},
                      headers=_auth(token))
    assert sub.status_code == 200, sub.text
    assert sub.json()["status"] == "active"
    ent2 = client.get(f"{BASE}/billing/entitlements", headers=_auth(token)).json()
    assert ent2["plan_code"] == "pro" and ent2["features"]["quality_advanced"] is True
    events = client.get(f"{BASE}/billing/events", headers=_auth(token)).json()
    assert any(e["event"] in {"subscription_created", "subscription_changed"} for e in events)

    # 后端强制额度：将免费套餐项目上限降为 1，已有 1 个工程时新建被 402 拦截
    free = next(p for p in plans if p["code"] == "free")
    free["features"] = {**free["features"], "max_projects": 1}
    r = client.patch(f"{BASE}/billing/plans/free", json=free, headers=_auth(token))
    assert r.status_code == 200, r.text
    # 当前用户已是 pro，取消订阅回落到 free
    client.post(f"{BASE}/billing/cancel", headers=_auth(token))
    limited = client.post(f"{BASE}/projects", json={"name": "超额工程", "code": "OVER-1"},
                          headers=_auth(token))
    assert limited.status_code == 402, limited.text
    assert limited.json()["error"]["code"] == "PLAN_LIMIT_EXCEEDED"


def test_trial_lifecycle_and_analytics_admin_only(client):
    token, tpl, ver, pid = _setup(client, "v14_trial")
    r = client.post(f"{BASE}/billing/trial", json={"plan_code": "pro"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "trialing"
    assert r.json()["trial_ends_at"]
    again = client.post(f"{BASE}/billing/trial", json={"plan_code": "team"},
                        headers=_auth(token))
    assert again.status_code == 409, again.text

    _register(client, "v14_normal")
    normal = _login(client, "v14_normal")
    assert client.get(f"{BASE}/admin/analytics", headers=_auth(normal)).status_code == 403
    analytics = client.get(f"{BASE}/admin/analytics", headers=_auth(token))
    assert analytics.status_code == 200, analytics.text
    data = analytics.json()
    assert data["users"]["total"] == 2
    assert data["projects"]["total"] == 1
    assert data["documents"]["total"] == 0
    assert data["plans"]["trials_started"] == 1
    assert "definitions" in data


def test_onboarding_reflects_real_actions(client):
    token, tpl, ver, pid = _setup(client, "v14_onb")
    state = client.get(f"{BASE}/onboarding", headers=_auth(token)).json()
    assert len(state["steps"]) == 6
    steps = {s["key"]: s for s in state["steps"]}
    assert steps["create_project"]["completed"] is True
    assert steps["create_document"]["completed"] is False

    _doc(client, token, pid, ver["id"], "首份资料", {"a": "1"})
    state2 = client.get(f"{BASE}/onboarding", headers=_auth(token)).json()
    steps2 = {s["key"]: s for s in state2["steps"]}
    assert steps2["create_document"]["completed"] is True
    assert state2["completion_rate"] == 50.0

    marked = client.post(f"{BASE}/onboarding/steps",
                         json={"step": "try_export", "completed": True},
                         headers=_auth(token))
    assert marked.status_code == 200
    assert {s["key"]: s for s in marked.json()["steps"]}["try_export"]["completed"] is True


def test_ai_suggestions_require_confirmation_and_plan(client):
    token, tpl, ver, pid = _setup(client, "v14_ai")
    doc = _doc(client, token, pid, ver["id"], "AI 资料")
    denied = client.post(f"{BASE}/projects/{pid}/documents/{doc['id']}/ai-suggestions",
                         json={"fields": ["project_name"]}, headers=_auth(token))
    assert denied.status_code == 402, denied.text

    client.post(f"{BASE}/billing/subscribe", json={"plan_code": "pro"}, headers=_auth(token))
    r = client.post(f"{BASE}/projects/{pid}/documents/{doc['id']}/ai-suggestions",
                    json={"fields": ["project_name"]}, headers=_auth(token))
    assert r.status_code == 200, r.text
    suggestion = r.json()[0]
    assert suggestion["status"] == "pending" and suggestion["suggestion"] == "V14-P1 工程"
    assert "建议" in suggestion["rationale"]

    before = client.get(f"{BASE}/documents/{doc['id']}", headers=_auth(token)).json()
    assert (before.get("data") or {}).get("project_name") in ("", None)
    accepted = client.post(
        f"{BASE}/projects/{pid}/ai-suggestions/{suggestion['id']}/accept",
        json={"value": "人工确认工程名"}, headers=_auth(token))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"
    after = client.get(f"{BASE}/documents/{doc['id']}", headers=_auth(token)).json()
    assert after["data"]["project_name"] == "人工确认工程名"


def test_template_metadata_and_cross_tenant_isolation(client):
    token, tpl, ver, pid = _setup(client, "v14_iso")
    r = client.patch(f"{BASE}/templates/{tpl['id']}/metadata", json={
        "tags": "主体,验收", "stages": "主体结构",
        "document_category": "施工记录", "usage_notes": "填写说明"},
        headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["tags"] == "主体,验收"
    filtered = client.get(f"{BASE}/templates?tag=主体&stage=主体结构", headers=_auth(token))
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total"] == 1
    meta = client.get(f"{BASE}/templates/meta", headers=_auth(token)).json()
    assert "主体" in meta["tags"] and "主体结构" in meta["stages"]

    _register(client, "v14_outsider")
    outsider = _login(client, "v14_outsider")
    for path in (f"{BASE}/projects/{pid}/workbench",
                 f"{BASE}/projects/{pid}/quality/runs",
                 f"{BASE}/projects/{pid}/generation-jobs",
                 f"{BASE}/projects/{pid}/export-batches",
                 f"{BASE}/projects/{pid}/catalog"):
        resp = client.get(path, headers=_auth(outsider))
        assert resp.status_code == 403, (path, resp.status_code, resp.text)
    blocked = client.post(f"{BASE}/projects/{pid}/quality/check",
                          json={"document_ids": []}, headers=_auth(outsider))
    assert blocked.status_code == 403
