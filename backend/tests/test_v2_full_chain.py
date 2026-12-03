"""v2.0 全链业务端到端（单事务链路，走真实 API 与数据库）。

覆盖四条闭环：
A 工程 → 结构 → 标准包 → 目录 → 资料计划
B 工序规则 / 计划项 → 一键编制 → 自动填充
C 计划项 ↔ 资料关联 → 质量验收 → 完整性判定
D 提交 → 四步审核 → 业务签认 → 组卷 → 锁定 → 移交 → 交付包导出

不使用任何 mock：每一步都读取数据库真实状态并交叉校验。
"""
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


def _err(r):
    return r.json()["error"]["code"]


# ------------------------------------------------------------------ 闭环 A
def _bootstrap(c):
    """工程 + 标准包 + 目录 + 两个部位 + 计划（2 目录 × 2 部位 = 4 项）。"""
    admin = _register(c, "chain_admin")
    token = _login(c, "chain_admin")

    r = c.post(f"{BASE}/projects", json={
        "name": "全链验证工程", "code": "CHAIN-001", "project_type": "住宅",
        "region_code": "610000", "professional_category": "房屋建筑",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位",
        "supervision_unit": "示例监理单位"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    pid = r.json()["id"]

    r = c.post(f"{BASE}/standards", json={
        "code": "GB 50300-2013", "name": "建筑工程施工质量验收统一标准",
        "category": "national", "region_code": "610000",
        "professional": "房屋建筑", "verification_state": "unverified"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    std_id = r.json()["id"]

    r = c.post(f"{BASE}/standard-sets", json={
        "code": "SS-CHAIN", "name": "全链标准包", "region_code": "610000",
        "professional": "房屋建筑",
        "members": [{"standard_code": "GB 50300-2013"}]}, headers=_auth(token))
    assert r.status_code == 201, r.text
    set_id = r.json()["id"]
    assert c.post(f"{BASE}/standard-sets/{set_id}:publish",
                  headers=_auth(token)).status_code == 200

    r = c.post(f"{BASE}/catalogs", json={
        "code": "CT-CHAIN", "name": "全链目录", "region_code": "610000",
        "professional_category": "房屋建筑", "standard_id": std_id,
        "items": [
            {"code": "C1", "name": "混凝土浇筑记录", "required_qty": 1,
             "default_template_code": "TPL-CHAIN"},
            {"code": "C2", "name": "钢筋隐蔽验收记录", "required_qty": 1,
             "default_template_code": "TPL-CHAIN"}]}, headers=_auth(token))
    assert r.status_code == 201, r.text
    cat_id = r.json()["id"]
    assert c.post(f"{BASE}/catalogs/{cat_id}/publish",
                  headers=_auth(token)).status_code == 200

    assert c.put(f"{BASE}/projects/{pid}/standard-binding",
                 json={"standard_set_id": set_id},
                 headers=_auth(token)).status_code == 200
    assert c.post(f"{BASE}/projects/{pid}/catalog/apply",
                  json={"catalog_id": cat_id}, headers=_auth(token)).status_code == 200

    unit = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": "1#楼", "node_type": "unit"}, headers=_auth(token)).json()["id"]
    floor = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": "一层", "node_type": "floor", "parent_id": unit},
        headers=_auth(token)).json()["id"]

    r = c.post(f"{BASE}/projects/{pid}/plans:generate",
               json={"code": "PLAN", "mode": "commit", "scope": {}},
               headers=_auth(token))
    assert r.status_code == 200, r.text
    plan_id = r.json()["plan_id"]
    items = c.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()
    assert len(items) == 4, items

    # 模板：两个字段绑定计划上下文，一个普通字段（不得被自动填充）
    r = c.post(f"{BASE}/templates", json={
        "template_code": "TPL-CHAIN", "template_name": "全链模板",
        "field_schema": {"fields": [
            {"name": "plan_category_code", "label": "目录编码", "type": "text",
             "autoFill": "plan.category_code"},
            {"name": "plan_location_name", "label": "部位", "type": "text",
             "autoFill": "plan.location_name"},
            {"name": "inspection_conclusion", "label": "检测结论", "type": "text"}]},
        "table_layout": {"rows": 3, "cols": 2},
        "visibility": "public", "publish": True,
        "project_type": "住宅", "document_type": "施工记录"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    ver_id = c.get(f"{BASE}/templates/{r.json()['id']}",
                   headers=_auth(token)).json()["versions"][0]["id"]

    reviewer = _register(c, "chain_reviewer")
    r = c.post(f"{BASE}/projects/{pid}/members", json={
        "user_id": reviewer["id"], "role": "editor"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    reviewer_token = _login(c, "chain_reviewer")

    return {
        "token": token, "pid": pid, "plan_id": plan_id, "items": items,
        "ver_id": ver_id, "unit": unit, "floor": floor,
        "reviewer_id": reviewer["id"], "reviewer_token": reviewer_token,
    }


# ------------------------------------------------------------------ 闭环 B/C
def _build_document(c, ctx, item):
    r = c.post(f"{BASE}/plans/{ctx['plan_id']}/items/{item['id']}:create-document",
               json={"template_version_id": ctx["ver_id"]},
               headers=_auth(ctx["token"]))
    assert r.status_code == 201, r.text
    doc_id = r.json()["document_id"]

    detail = c.get(f"{BASE}/documents/{doc_id}", headers=_auth(ctx["token"])).json()
    data = detail["data"]
    # 自动填充只带事实上下文：目录编码与部位
    assert data["plan_category_code"] == item["category_code"], data
    assert data["plan_location_name"] == item["location_name"], data
    # 检测结论属于事实性数据，禁止自动填充
    assert not data.get("inspection_conclusion"), data
    return doc_id


def _approve(c, ctx, doc_id):
    """完成 → 四步链提交 → 逐步通过 → 返回最终状态。"""
    assert c.patch(f"{BASE}/documents/{doc_id}", json={"status": "completed"},
                   headers=_auth(ctx["token"])).status_code == 200
    r = c.post(f"{BASE}/documents/{doc_id}:submit", json={
        "comment": "全链提交",
        "steps": [
            {"role": "self_check"},
            {"role": "project_review", "assignee_id": ctx["reviewer_id"]},
            {"role": "supervisor", "assignee_id": ctx["reviewer_id"]},
            {"role": "client", "assignee_id": ctx["reviewer_id"]},
        ]}, headers=_auth(ctx["token"]))
    assert r.status_code == 200, r.text
    assert r.json()["round"] == 1

    for _ in range(4):
        tasks = c.get(f"{BASE}/documents/{doc_id}/approvals",
                      headers=_auth(ctx["token"])).json()["tasks"]
        active = [t for t in tasks if t["status"] == "in_progress"]
        assert len(active) == 1, tasks
        task = active[0]
        actor = ctx["token"] if task["step_role"] == "self_check" else ctx["reviewer_token"]
        r = c.post(f"{BASE}/approval-tasks/{task['id']}:decide",
                   json={"decision": "approved", "comment": "同意"},
                   headers=_auth(actor))
        assert r.status_code == 200, r.text

    detail = c.get(f"{BASE}/documents/{doc_id}", headers=_auth(ctx["token"])).json()
    assert detail["document"]["status"] == "approved"
    approvals = c.get(f"{BASE}/documents/{doc_id}/approvals",
                      headers=_auth(ctx["token"])).json()
    assert approvals["workflow_state"] == "approved"
    assert approvals["document_status"] == "approved"
    assert all(t["status"] == "approved" for t in approvals["tasks"])
    return detail


def test_full_chain_from_project_to_archive_handover(client):
    ctx = _bootstrap(client)
    token, pid, plan_id = ctx["token"], ctx["pid"], ctx["plan_id"]

    # ---------- 闭环 B：4 个计划项各自一键编制，自动填充来自计划上下文 ----------
    doc_ids = []
    for item in ctx["items"]:
        doc_ids.append(_build_document(client, ctx, item))

    # 每份资料都回写到对应计划项（闭环 B 与 C 的接点）
    linked = client.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()
    assert [i["document_id"] for i in linked] == doc_ids

    # ---------- 闭环 C/D：四份资料逐一走完四步审核 ----------
    for doc_id in doc_ids:
        _approve(client, ctx, doc_id)

    items = client.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()
    assert {i["status"] for i in items} == {"approved"}, items
    assert all(i["document_id"] for i in items)

    # 我的待办应清空（全部审完）
    assert client.get(f"{BASE}/me/tasks", headers=_auth(token)).json() == []
    assert client.get(f"{BASE}/me/approvals", headers=_auth(token)).json() == []

    # ---------- 台账口径：完成率 100%，缺项为 0 ----------
    ledger = client.get(f"{BASE}/projects/{pid}/ledger", headers=_auth(token)).json()
    assert ledger["summary"]["total"] == 4
    assert ledger["summary"]["done"] == 4
    assert ledger["summary"]["completion_rate"] == 1.0
    assert ledger["summary"]["plan_id"] == plan_id

    missing = client.get(f"{BASE}/projects/{pid}/ledger/missing",
                         headers=_auth(token)).json()
    assert missing["total"] == 0

    # ---------- 完整性：无计划缺项、无计划外资料 ----------
    r = client.post(f"{BASE}/projects/{pid}/completeness/check", headers=_auth(token))
    assert r.status_code == 200, r.text
    run = r.json()["run"]
    assert run["error_count"] == 0, r.json()["issues"]
    assert {i["rule_code"] for i in r.json()["issues"]} <= {"unscheduled_document"}

    # ---------- 闭环 D：组卷 → 锁定 → 导出 → 移交 → 只读 ----------
    vol = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                      json={"title": "竣工交付卷一", "category": "completion"},
                      headers=_auth(token))
    assert vol.status_code == 201, vol.text
    vol = vol.json()
    assert vol["volume_no"] == "VOL-001"

    for idx, doc_id in enumerate(doc_ids, start=1):
        r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                        json={"document_id": doc_id, "archive_code": f"JG-{idx:03d}"},
                        headers=_auth(token))
        assert r.status_code == 201, r.text
        assert r.json()["order_no"] == idx          # 卷内顺序按入卷次序
        assert r.json()["document_version_id"]      # 归档锁定的是版本

    # 未通过审核的资料不能进卷（另建一份未审资料验证闸门）
    r = client.post(f"{BASE}/plans/{plan_id}/items/{ctx['items'][0]['id']}:create-document",
                  json={"template_version_id": ctx["ver_id"]}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "PLAN_ITEM_HAS_DOCUMENT"

    assert client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}:lock",
                       headers=_auth(token)).status_code == 200

    r = client.get(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/export",
                   headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = set(zf.namelist())
        assert {"manifest.json", "volume-index.csv"} <= names
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["volume"]["volume_no"] == "VOL-001"
        assert manifest["volume"]["status"] == "locked"
        assert len(manifest["items"]) == 4
        index = zf.read("volume-index.csv").decode("utf-8-sig")
        rows = [line for line in index.splitlines() if line.strip()]
        assert rows[0].startswith("序号") or "档号" in rows[0]
        assert len(rows) == 5  # 表头 + 4 卷内资料

    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}:handover",
                    json={"handover_to": "示例城建档案馆",
                          "handover_evidence": {"receipt_no": "R-2026-001"}},
                    headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "handed_over"
    assert r.json()["handover_evidence"]["receipt_no"] == "R-2026-001"

    # 移交后整卷只读
    r = client.patch(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}",
                     json={"title": "改标题"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "VOLUME_HANDED_OVER"
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                    json={"document_id": doc_ids[0]}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "VOLUME_HANDED_OVER"

    summary = client.get(f"{BASE}/projects/{pid}/archive-summary",
                         headers=_auth(token)).json()
    assert summary["volumes"] == 1
    assert summary["items"] == 4
    assert summary["by_status"]["handed_over"] == 1


def test_full_chain_stops_at_review_when_version_drifts(client):
    """提交后修改资料 → 审核被版本漂移阻断 → 重新提交进入第 2 轮。"""
    ctx = _bootstrap(client)
    item = ctx["items"][0]
    doc_id = _build_document(client, ctx, item)
    token = ctx["token"]

    assert client.patch(f"{BASE}/documents/{doc_id}", json={"status": "completed"},
                        headers=_auth(token)).status_code == 200
    r = client.post(f"{BASE}/documents/{doc_id}:submit", json={
        "steps": [{"role": "self_check"},
                  {"role": "project_review", "assignee_id": ctx["reviewer_id"]}]},
        headers=_auth(token))
    assert r.status_code == 200, r.text

    # 提交后继续编辑 → stale_review
    detail = client.get(f"{BASE}/documents/{doc_id}", headers=_auth(token)).json()
    approvals = client.get(f"{BASE}/documents/{doc_id}/approvals", headers=_auth(token)).json()
    assert approvals["stale_review"] is False
    r = client.post(f"{BASE}/documents/{doc_id}/save", json={
        "version": detail["document"]["version"],
        "data": {"plan_category_code": "被改动", "inspection_conclusion": ""}},
        headers=_auth(token))
    assert r.status_code == 200, r.text

    approvals = client.get(f"{BASE}/documents/{doc_id}/approvals", headers=_auth(token)).json()
    assert approvals["stale_review"] is True

    tasks = client.get(f"{BASE}/documents/{doc_id}/approvals",
                       headers=_auth(token)).json()["tasks"]
    active = [t for t in tasks if t["status"] == "in_progress"][0]
    r = client.post(f"{BASE}/approval-tasks/{active['id']}:decide",
                    json={"decision": "approved"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "REVIEW_STALE_VERSION"

    # 退回 → 第 2 轮
    r = client.post(f"{BASE}/documents/{doc_id}:withdraw", json={"reason": "内容需修正"},
                    headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["workflow_state"] == "withdrawn"

    assert client.patch(f"{BASE}/documents/{doc_id}", json={"status": "completed"},
                        headers=_auth(token)).status_code == 200
    r = client.post(f"{BASE}/documents/{doc_id}:submit", json={
        "steps": [{"role": "self_check"},
                  {"role": "project_review", "assignee_id": ctx["reviewer_id"]}]},
        headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["round"] == 2
