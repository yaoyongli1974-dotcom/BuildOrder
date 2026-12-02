"""v2.0 P3：资料关联、完整性检查与计划项一键生成资料。"""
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


def _err(resp):
    return resp.json()["error"]["code"]


def _project(c, token, code="P3-P1"):
    r = c.post(f"{BASE}/projects", json={
        "name": f"{code} 工程", "code": code, "project_type": "住宅",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _template(c, token, code, fields=None):
    r = c.post(f"{BASE}/templates", json={
        "template_code": code, "template_name": f"{code} 模板",
        "field_schema": {"fields": fields or [
            {"name": "a", "label": "A", "type": "text"},
            {"name": "plan_category_code", "label": "目录编码", "type": "text",
             "autoFill": "plan.category_code"},
            {"name": "plan_location_name", "label": "部位", "type": "text",
             "autoFill": "plan.location_name"},
            {"name": "inspection_conclusion", "label": "验收结论", "type": "text"}]},
        "table_layout": {"rows": 3, "cols": 3, "headerRows": 1},
        "visibility": "public", "publish": True,
    }, headers=_auth(token))
    assert r.status_code == 201, r.text
    tpl = r.json()
    detail = c.get(f"{BASE}/templates/{tpl['id']}", headers=_auth(token)).json()
    return tpl, detail["versions"][0]


def _doc(c, token, pid, ver_id, title, **kw):
    body = {"template_version_id": ver_id, "title": title}
    body.update(kw)
    r = c.post(f"{BASE}/projects/{pid}/documents", json=body, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _standard(c, token, code):
    r = c.post(f"{BASE}/standards", json={
        "code": code, "name": f"{code} 标准", "category": "national",
        "region_code": "610000", "professional": "房屋建筑"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _published_set(c, token):
    _standard(c, token, "GB 50300-2013")
    r = c.post(f"{BASE}/standard-sets", json={
        "code": "SS-P3", "name": "P3 标准包", "region_code": "610000",
        "professional": "房屋建筑",
        "members": [{"standard_code": "GB 50300-2013"}]}, headers=_auth(token))
    sid = r.json()["id"]
    assert c.post(f"{BASE}/standard-sets/{sid}:publish", headers=_auth(token)).status_code == 200
    return sid


def _catalog(c, token, std_id):
    items = [{"code": "C1", "name": "混凝土浇筑记录", "required_qty": 1,
              "default_template_code": "TPL-P3"}]
    r = c.post(f"{BASE}/catalogs", json={
        "code": "CT-P3", "name": "P3 目录", "region_code": "610000",
        "professional_category": "房屋建筑", "standard_id": std_id, "items": items},
        headers=_auth(token))
    cid = r.json()["id"]
    assert c.post(f"{BASE}/catalogs/{cid}/publish", headers=_auth(token)).status_code == 200
    return cid


def _node(c, token, pid, name, node_type="unit", parent_id=None):
    r = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": name, "node_type": node_type, "parent_id": parent_id},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _plan_with_one_item(c):
    """工程 + 1 个计划项（C1 × 1#楼），返回 (token, pid, plan_id, item, ver_id, unit)。"""
    _register(c, "p3_admin")
    token = _login(c, "p3_admin")
    pid = _project(c, token)
    sid = _published_set(c, token)
    std = c.get(f"{BASE}/standards", headers=_auth(token)).json()["items"][0]
    cid = _catalog(c, token, std["id"])
    assert c.put(f"{BASE}/projects/{pid}/standard-binding",
                 json={"standard_set_id": sid}, headers=_auth(token)).status_code == 200
    assert c.post(f"{BASE}/projects/{pid}/catalog/apply",
                  json={"catalog_id": cid}, headers=_auth(token)).status_code == 200
    unit = _node(c, token, pid, "1#楼", "unit")
    r = c.post(f"{BASE}/projects/{pid}/plans:generate",
               json={"code": "PLAN", "mode": "commit"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    plan_id = r.json()["plan_id"]
    items = c.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()
    assert len(items) == 1
    _, ver = _template(c, token, "TPL-P3")
    return token, pid, plan_id, items[0], ver["id"], unit


# ---------------------------------------------------------------- 关联
def test_relation_crud_and_cycle(client):
    token, pid, *_ = _plan_with_one_item(client)
    _, ver = _template(client, token, "TPL-X")
    a = _doc(client, token, pid, ver["id"], "资料A")
    b = _doc(client, token, pid, ver["id"], "资料B")
    d = _doc(client, token, pid, ver["id"], "资料C")

    r = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": b["id"], "relation_code": "basis", "required": True},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    rel = r.json()
    assert rel["relation_code"] == "basis" and rel["required"] is True
    assert rel["relation_type"] == "basis"
    assert rel["document"]["id"] == b["id"]

    # 重复
    r = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": b["id"], "relation_code": "basis"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "RELATION_EXISTS"

    # 自关联
    r = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": a["id"], "relation_code": "basis"}, headers=_auth(token))
    assert r.status_code == 400 and _err(r) == "RELATION_SELF"

    # 非法编码
    r = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": b["id"], "relation_code": "unknown"}, headers=_auth(token))
    assert r.status_code == 422

    # 环：已有 a→b、b→d，此时 d→a 会闭合成环
    r = client.post(f"{BASE}/documents/{b['id']}/relations",
                    json={"target_id": d["id"], "relation_code": "basis"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    r = client.post(f"{BASE}/documents/{d['id']}/relations", json={
        "target_id": a["id"], "relation_code": "basis"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "RELATION_CYCLE", r.text

    # 反向不构成环：d 到不了 a，a→d 可建立
    r = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": d["id"], "relation_code": "basis"}, headers=_auth(token))
    assert r.status_code == 201, r.text

    # 列表：outgoing + incoming
    data = client.get(f"{BASE}/documents/{b['id']}/relations", headers=_auth(token)).json()
    assert data["document_id"] == b["id"]
    assert [x["from_document_id"] for x in data["incoming"]] == [a["id"]]
    assert len(data["outgoing"]) == 1

    # 解除
    r = client.delete(f"{BASE}/documents/{a['id']}/relations/{rel['id']}",
                      headers=_auth(token))
    assert r.status_code == 200
    # a→b 已解除，但 a→d 仍在
    remaining = client.get(f"{BASE}/documents/{a['id']}/relations",
                          headers=_auth(token)).json()["outgoing"]
    assert all(x["id"] != rel["id"] for x in remaining)
    assert [x["to_document_id"] for x in remaining] == [d["id"]]


def test_relation_cross_project_404(client):
    token, pid, *_ = _plan_with_one_item(client)
    _, ver = _template(client, token, "TPL-Y")
    a = _doc(client, token, pid, ver["id"], "本工程资料")
    other = _project(client, token, "P3-OTHER")
    b = _doc(client, token, other, ver["id"], "其他工程资料")
    r = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": b["id"], "relation_code": "supports"}, headers=_auth(token))
    assert r.status_code == 404 and _err(r) == "DOCUMENT_NOT_FOUND"


def test_required_relation_blocks_delete(client):
    token, pid, *_ = _plan_with_one_item(client)
    _, ver = _template(client, token, "TPL-Z")
    a = _doc(client, token, pid, ver["id"], "依据资料")
    b = _doc(client, token, pid, ver["id"], "被引用资料")
    rel = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": b["id"], "relation_code": "supports", "required": True},
        headers=_auth(token)).json()

    r = client.delete(f"{BASE}/documents/{b['id']}", headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "DOCUMENT_RELATION_REQUIRED", r.text
    assert "1" in r.json()["error"]["message"]

    client.delete(f"{BASE}/documents/{a['id']}/relations/{rel['id']}", headers=_auth(token))
    assert client.delete(f"{BASE}/documents/{b['id']}", headers=_auth(token)).status_code == 200


def test_relation_map(client):
    token, pid, *_ = _plan_with_one_item(client)
    _, ver = _template(client, token, "TPL-M")
    a = _doc(client, token, pid, ver["id"], "A")
    b = _doc(client, token, pid, ver["id"], "B")
    client.post(f"{BASE}/documents/{a['id']}/relations",
                json={"target_id": b["id"], "relation_code": "prerequisite"},
                headers=_auth(token))
    data = client.get(f"{BASE}/projects/{pid}/relation-map", headers=_auth(token)).json()
    assert data["project_id"] == pid
    assert {n["id"] for n in data["nodes"]} >= {a["id"], b["id"]}
    assert len(data["edges"]) == 1
    assert data["edges"][0]["relation_code"] == "prerequisite"


# ---------------------------------------------------- 计划项一键生成资料
def test_create_document_from_plan_item(client):
    token, pid, plan_id, item, ver_id, unit = _plan_with_one_item(client)

    r = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                    json={"template_version_id": ver_id}, headers=_auth(token))
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["plan_id"] == plan_id
    assert created["document_id"]
    assert created["status"] == "in_progress"
    assert created["document_status"] == "draft"
    assert "1#楼" in created["title"]

    # 资料已回写计划项
    items = client.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()
    assert items[0]["document_id"] == created["document_id"]
    assert items[0]["status"] == "in_progress"

    # 资料自动填充：只填事实字段，不写验收结论
    detail = client.get(f"{BASE}/documents/{created['document_id']}", headers=_auth(token)).json()
    data = detail["data"]
    assert data.get("plan_category_code") == "C1"
    assert data.get("plan_location_name") == "1#楼"
    assert not data.get("inspection_conclusion")

    # 重复生成
    r = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                    json={"template_version_id": ver_id}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "PLAN_ITEM_HAS_DOCUMENT"

    # 变更留痕
    logs = client.get(f"{BASE}/plans/{plan_id}/change-logs", headers=_auth(token)).json()
    assert any(log["reason"] == "由计划项生成资料" for log in logs)


def test_create_document_requires_published_template(client):
    token, pid, plan_id, item, *_ = _plan_with_one_item(client)
    # 目录模板编码 TPL-P3 对应模板存在，但换用一个不存在的模板版本
    r = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                    json={"template_version_id": "missing-version"}, headers=_auth(token))
    assert r.status_code == 404 and _err(r) == "TEMPLATE_VERSION_UNAVAILABLE", r.text


def test_waived_item_cannot_create_document(client):
    token, pid, plan_id, item, ver_id, _ = _plan_with_one_item(client)
    client.post(f"{BASE}/plan-items/{item['id']}:waive",
                json={"reason": "该部位取消"}, headers=_auth(token))
    r = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                    json={"template_version_id": ver_id}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "PLAN_ITEM_NOT_ACTIONABLE"


# ---------------------------------------------------------------- 完整性
def test_completeness_missing_and_unscheduled(client):
    token, pid, plan_id, item, ver_id, unit = _plan_with_one_item(client)
    # 计划外资料（无 plan_item_id）
    _doc(client, token, pid, ver_id, "计划外资料")

    r = client.post(f"{BASE}/projects/{pid}/completeness/check",
                    params={"plan_id": plan_id}, headers=_auth(token))
    assert r.status_code == 200, r.text
    run = r.json()
    codes = [i["rule_code"] for i in run["issues"]]
    assert "plan_missing" in codes
    assert "unscheduled_document" in codes
    assert run["run"]["rule_version"] == "2.0.0"

    # 生成并完成资料后，缺项消失
    created = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                          json={"template_version_id": ver_id}, headers=_auth(token)).json()
    client.patch(f"{BASE}/documents/{created['document_id']}",
                 json={"status": "completed"}, headers=_auth(token))
    run2 = client.post(f"{BASE}/projects/{pid}/completeness/check",
                       params={"plan_id": plan_id}, headers=_auth(token)).json()
    codes2 = [i["rule_code"] for i in run2["issues"]]
    assert "plan_missing" not in codes2

    # 运行历史
    runs = client.get(f"{BASE}/projects/{pid}/completeness/runs",
                      headers=_auth(token)).json()
    assert len(runs) == 2
    assert runs[0]["summary"]["kind"] == "completeness"
    run_id = run["run"]["id"]
    one = client.get(f"{BASE}/projects/{pid}/completeness/runs/{run_id}",
                     headers=_auth(token))
    assert one.status_code == 200


def test_completeness_consistency_conflict(client):
    token, pid, plan_id, item, ver_id, unit = _plan_with_one_item(client)
    other_unit = _node(client, token, pid, "2#楼", "unit")
    # 由计划项生成资料后把资料移动到另一个部位 → 与计划项部位不一致
    doc = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                      json={"template_version_id": ver_id}, headers=_auth(token)).json()
    r = client.patch(f"{BASE}/documents/{doc['document_id']}",
                     json={"structure_node_id": other_unit}, headers=_auth(token))
    assert r.status_code == 200, r.text
    run = client.post(f"{BASE}/projects/{pid}/completeness/check",
                      params={"plan_id": plan_id}, headers=_auth(token)).json()
    conflicts = [i for i in run["issues"] if i["rule_code"] == "consistency_conflict"]
    assert conflicts, run
    assert conflicts[0]["document_id"] == doc["document_id"]


def test_completeness_broken_link(client):
    token, pid, plan_id, item, ver_id, unit = _plan_with_one_item(client)
    a = _doc(client, token, pid, ver_id, "前置资料")
    b = _doc(client, token, pid, ver_id, "目标资料")
    rel = client.post(f"{BASE}/documents/{a['id']}/relations", json={
        "target_id": b["id"], "relation_code": "supports", "required": True},
        headers=_auth(token)).json()
    # 直接删库模拟"目标资料被删"：改用解除后置为 broken 不可行，改为把目标资料状态改为 draft（不满足）
    client.patch(f"{BASE}/documents/{b['id']}", json={"status": "draft"}, headers=_auth(token))
    run = client.post(f"{BASE}/projects/{pid}/completeness/check",
                      params={"plan_id": plan_id}, headers=_auth(token)).json()
    assert any(i["rule_code"] == "broken_link" for i in run["issues"]), run
    assert rel["id"]


def test_completeness_requires_member(client):
    token, pid, plan_id, *_ = _plan_with_one_item(client)
    _register(client, "p3_stranger")
    stranger = _login(client, "p3_stranger")
    r = client.post(f"{BASE}/projects/{pid}/completeness/check", headers=_auth(stranger))
    assert r.status_code == 403
    r = client.get(f"{BASE}/documents/x/relations", headers=_auth(stranger))
    assert r.status_code == 404
