"""v2.0 P2：施工工序、工序依赖、工序资料规则与资料计划测试。"""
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


def _project(c, token, code="P2-P1"):
    r = c.post(f"{BASE}/projects", json={
        "name": f"{code} 工程", "code": code, "project_type": "住宅",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _standard(c, token, code):
    r = c.post(f"{BASE}/standards", json={
        "code": code, "name": f"{code} 标准", "category": "national",
        "region_code": "610000", "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _published_set(c, token, standard_code="GB 50300-2013"):
    _standard(c, token, standard_code)
    r = c.post(f"{BASE}/standard-sets", json={
        "code": "SS-P2", "name": "P2 标准包", "region_code": "610000",
        "professional": "房屋建筑", "engineering_type": "房屋建筑工程",
        "members": [{"standard_code": standard_code}]}, headers=_auth(token))
    assert r.status_code == 201, r.text
    set_id = r.json()["id"]
    r = c.post(f"{BASE}/standard-sets/{set_id}:publish", headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published"
    return set_id


def _catalog(c, token, standard_id=None):
    if standard_id is None:
        standard_id = _standard(c, token, "GB/T 50328-2014")["id"]
    items = [
        {"code": "C1", "name": "混凝土浇筑记录", "required_qty": 1,
         "default_template_code": "TPL-C1"},
        {"code": "C2", "name": "钢筋隐蔽验收记录", "required_qty": 1,
         "default_template_code": "TPL-C2"},
        {"code": "C0", "name": "分部说明（不参与计划）", "required_qty": None},
    ]
    r = c.post(f"{BASE}/catalogs", json={
        "code": "CT-P2", "name": "P2 目录", "engineering_type": "房屋建筑工程",
        "region_code": "610000", "professional_category": "房屋建筑",
        "standard_id": standard_id, "items": items}, headers=_auth(token))
    assert r.status_code == 201, r.text
    cat = r.json()
    r = c.post(f"{BASE}/catalogs/{cat['id']}/publish", headers=_auth(token))
    assert r.status_code == 200, r.text
    return cat["id"]


def _node(c, token, pid, name, node_type="unit", parent_id=None):
    r = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": name, "node_type": node_type, "parent_id": parent_id},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _scenario(c):
    """一个挂好标准包与目录、含 2 个部位的项目（2 目录 × 2 部位 = 4 个计划项）。"""
    _register(c, "p2_admin")
    token = _login(c, "p2_admin")
    pid = _project(c, token)
    set_id = _published_set(c, token)
    cat_id = _catalog(c, token)
    r = c.put(f"{BASE}/projects/{pid}/standard-binding",
              json={"standard_set_id": set_id}, headers=_auth(token))
    assert r.status_code == 200, r.text
    r = c.post(f"{BASE}/projects/{pid}/catalog/apply",
               json={"catalog_id": cat_id, "mode": "merge"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    unit = _node(c, token, pid, "1#楼", "unit")
    floor = _node(c, token, pid, "一层", "floor", parent_id=unit)
    return token, pid, set_id, cat_id, unit, floor


def _gen(c, token, pid, **payload):
    body = {"code": "PLAN", "mode": "preview", "scope": {}}
    body.update(payload)
    return c.post(f"{BASE}/projects/{pid}/plans:generate", json=body, headers=_auth(token))


def _process(c, token, pid, name, **kw):
    body = {"name": name, "process_type": "结构"}
    body.update(kw)
    r = c.post(f"{BASE}/projects/{pid}/processes", json=body, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


# --------------------------------------------------------------- 工序
def test_process_crud_and_autocode(client):
    token, pid, *_ = _scenario(client)
    p1 = _process(client, token, pid, "钢筋绑扎")
    p2 = _process(client, token, pid, "混凝土浇筑")
    assert p1["code"] == "PRC-001"
    assert p2["code"] == "PRC-002"
    assert p1["status"] == "pending"

    # 重复编码
    r = client.post(f"{BASE}/projects/{pid}/processes", json={
        "code": p1["code"], "name": "重复"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "PROCESS_CODE_EXISTS", r.text

    # 更新与列表过滤
    r = client.patch(f"{BASE}/processes/{p1['id']}", json={"stage": "主体结构"},
                     headers=_auth(token))
    assert r.status_code == 200 and r.json()["stage"] == "主体结构"
    r = client.get(f"{BASE}/projects/{pid}/processes", params={"status": "pending"},
                   headers=_auth(token))
    assert r.status_code == 200 and len(r.json()) == 2

    # 删除
    r = client.delete(f"{BASE}/processes/{p2['id']}", headers=_auth(token))
    assert r.status_code == 200, r.text


def test_dependency_cycle_and_predecessor_guard(client):
    token, pid, _, _, unit, _ = _scenario(client)
    a = _process(client, token, pid, "工序A", structure_node_id=unit)
    b = _process(client, token, pid, "工序B", structure_node_id=unit)

    r = client.post(f"{BASE}/processes/{b['id']}/dependencies", json={
        "depends_on_process_id": a["id"], "dependency_type": "finish_to_start"},
        headers=_auth(token))
    assert r.status_code == 201, r.text

    # 自身依赖
    r = client.post(f"{BASE}/processes/{a['id']}/dependencies", json={
        "depends_on_process_id": a["id"]}, headers=_auth(token))
    assert r.status_code == 400 and _err(r) == "SELF_DEPENDENCY"

    # 环路
    r = client.post(f"{BASE}/processes/{a['id']}/dependencies", json={
        "depends_on_process_id": b["id"]}, headers=_auth(token))
    assert r.status_code == 400 and _err(r) == "DEPENDENCY_CYCLE", r.text

    # 前置未完成 → 阻断
    r = client.post(f"{BASE}/processes/{b['id']}:start", json={}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "PREDECESSOR_NOT_COMPLETED", r.text
    assert r.json()["error"]["details"]["process_ids"] == [a["id"]]

    # 强行开始需原因
    r = client.post(f"{BASE}/processes/{b['id']}:start",
                    json={"force": True, "reason": "抢工期经监理同意"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["status"] == "in_progress"

    # 完成 A 后可正常开始
    r = client.post(f"{BASE}/processes/{a['id']}:complete", json={"force": True, "reason": "补录"},
                    headers=_auth(token))
    assert r.status_code == 200 and r.json()["progress"] == 100


def test_complete_requires_start_unless_forced(client):
    token, pid, *_ = _scenario(client)
    p = _process(client, token, pid, "工序C")
    r = client.post(f"{BASE}/processes/{p['id']}:complete", json={}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "PROCESS_NOT_STARTED"
    r = client.post(f"{BASE}/processes/{p['id']}:complete",
                    json={"force": True, "reason": "历史数据补录"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["status"] == "completed"


def test_rule_crud(client):
    token, pid, *_ = _scenario(client)
    r = client.post(f"{BASE}/projects/{pid}/process-rules", json={
        "trigger": "on_finish", "category_code": "C1", "template_code": "TPL-C1",
        "required_qty": 1, "offset_days": 2, "description": "浇筑后 2 天出记录"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    rule = r.json()
    assert rule["trigger"] == "on_finish"

    r = client.patch(f"{BASE}/process-rules/{rule['id']}", json={"active": False},
                     headers=_auth(token))
    assert r.status_code == 200 and r.json()["active"] is False
    r = client.get(f"{BASE}/projects/{pid}/process-rules", headers=_auth(token))
    assert r.status_code == 200 and len(r.json()) == 1
    r = client.delete(f"{BASE}/process-rules/{rule['id']}", headers=_auth(token))
    assert r.status_code == 200


# --------------------------------------------------------------- 资料计划
def test_plan_preview_then_commit_idempotent(client):
    token, pid, set_id, cat_id, unit, floor = _scenario(client)

    r = _gen(client, token, pid)
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["mode"] == "preview"
    assert preview["total"] == 4  # 2 个必做目录 × 2 个部位
    assert preview["created"] == 0 and preview["plan_id"] is None
    assert preview["by_source"] == {"catalog": 4}
    assert {i["category_code"] for i in preview["items"]} == {"C1", "C2"}
    assert preview["standard_set_id"] == set_id

    # 提交
    r = _gen(client, token, pid, mode="commit")
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["created"] == 4 and first["skipped"] == 0
    assert first["plan_id"] and first["version"] == 1

    # 重复提交：全部跳过，不产生重复计划项
    r = _gen(client, token, pid, mode="commit")
    second = r.json()
    assert second["created"] == 0 and second["skipped"] == 4
    assert second["plan_id"] == first["plan_id"]

    items = client.get(f"{BASE}/plans/{first['plan_id']}/items", headers=_auth(token)).json()
    assert len(items) == 4
    assert len({(i["category_code"], i["location_key"]) for i in items}) == 4

    # 计划列表
    r = client.get(f"{BASE}/projects/{pid}/plans", headers=_auth(token))
    assert r.status_code == 200 and len(r.json()) == 1
    assert r.json()[0]["status"] == "active"


def test_plan_scope_and_location_filter(client):
    token, pid, _, _, unit, floor = _scenario(client)

    # 只对 1 个部位生成
    r = _gen(client, token, pid, mode="commit", scope={"node_ids": [floor]})
    assert r.json()["created"] == 2
    items = client.get(f"{BASE}/plans/{r.json()['plan_id']}/items", headers=_auth(token)).json()
    assert {i["structure_node_id"] for i in items} == {floor}

    # 非法部位（不属于项目）
    other_pid = _project(client, token, "P2-OTHER")
    outsider = _node(client, token, other_pid, "外来节点", "unit")
    r = _gen(client, token, pid, scope={"node_ids": [outsider]})
    assert r.status_code == 400 and _err(r) == "INVALID_STRUCTURE_NODE"

    # 限定目录编码
    r = _gen(client, token, pid, scope={"category_codes": ["C2"]})
    assert r.json()["total"] == 2


def test_plan_generate_requires_published_set(client):
    _register(client, "p2_admin2")
    token = _login(client, "p2_admin2")
    pid = _project(client, token, "P2-NOSET")
    cat_id = _catalog(client, token)
    client.post(f"{BASE}/projects/{pid}/catalog/apply",
                json={"catalog_id": cat_id}, headers=_auth(token))
    _node(client, token, pid, "1#楼", "unit")

    # 无标准包也能生成（标准包可选），但无目录必做项时报空
    r = _gen(client, token, pid)
    assert r.status_code == 200 and r.json()["total"] == 2

    # 绑定未发布标准包 → 阻断
    std = _standard(client, token, "DB61/T 9000-2024")
    r = client.post(f"{BASE}/standard-sets", json={
        "code": "SS-DRAFT", "name": "未发布包",
        "members": [{"standard_code": std["code"]}]}, headers=_auth(token))
    draft_id = r.json()["id"]
    r = _gen(client, token, pid, standard_set_id=draft_id)
    assert r.status_code == 409 and _err(r) == "STANDARD_SET_NOT_PUBLISHED"


def test_plan_empty_when_no_required_categories(client):
    _register(client, "p2_admin3")
    token = _login(client, "p2_admin3")
    pid = _project(client, token, "P2-EMPTY")
    r = client.post(f"{BASE}/catalogs", json={
        "code": "CT-EMPTY", "name": "无必做项目录",
        "items": [{"code": "C9", "name": "仅说明", "required_qty": None}]},
        headers=_auth(token))
    cat_id = r.json()["id"]
    client.post(f"{BASE}/projects/{pid}/catalog/apply",
                json={"catalog_id": cat_id}, headers=_auth(token))
    _node(client, token, pid, "1#楼", "unit")
    r = _gen(client, token, pid)
    assert r.status_code == 422 and _err(r) == "PLAN_EMPTY"


def test_process_rule_contributes_plan_items(client):
    token, pid, _, _, unit, floor = _scenario(client)
    p = _process(client, token, pid, "混凝土浇筑", structure_node_id=unit)
    r = client.post(f"{BASE}/projects/{pid}/process-rules", json={
        "process_id": p["id"], "trigger": "on_start", "category_code": "C3",
        "template_code": "TPL-C3", "required_qty": 1}, headers=_auth(token))
    assert r.status_code == 201, r.text

    r = _gen(client, token, pid)
    data = r.json()
    assert data["total"] == 5
    assert data["by_source"] == {"catalog": 4, "process": 1}
    proc_item = [i for i in data["items"] if i["source"] == "process"][0]
    assert proc_item["category_code"] == "C3"
    assert proc_item["process_id"] == p["id"]
    assert proc_item["template_code"] == "TPL-C3"

    # 规则覆盖同键目录项：C1 × unit 被规则替换为 process 来源
    r = client.post(f"{BASE}/projects/{pid}/process-rules", json={
        "process_id": p["id"], "trigger": "on_finish", "category_code": "C1",
        "template_code": "TPL-C1-R", "required_qty": 2}, headers=_auth(token))
    data = _gen(client, token, pid).json()
    assert data["total"] == 5  # 覆盖，不新增
    override = [i for i in data["items"]
                if i["category_code"] == "C1" and i["structure_node_id"] == unit][0]
    assert override["source"] == "process" and override["required_qty"] == 2


def test_plan_item_update_waive_and_changelog(client):
    token, pid, *_ = _scenario(client)
    plan_id = _gen(client, token, pid, mode="commit").json()["plan_id"]
    item = client.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()[0]

    # 缺少原因 → 422
    r = client.patch(f"{BASE}/plan-items/{item['id']}", json={"status": "in_progress"},
                     headers=_auth(token))
    assert r.status_code == 422, r.text

    r = client.patch(f"{BASE}/plan-items/{item['id']}", json={
        "status": "in_progress", "reason": "开始编制"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["status"] == "in_progress"

    r = client.patch(f"{BASE}/plan-items/{item['id']}", json={
        "required_qty": 2, "reason": "监理要求补做一份"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["required_qty"] == 2

    # 豁免
    r = client.post(f"{BASE}/plan-items/{item['id']}:waive",
                    json={"reason": "该部位取消"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["status"] == "waived"

    logs = client.get(f"{BASE}/plans/{plan_id}/change-logs", headers=_auth(token)).json()
    actions = [log["action"] for log in logs]
    creates = [log for log in logs if log["action"] == "create"]
    assert len(creates) == 1 and creates[0]["after"]["created"] == 4
    assert "update" in actions and "waive" in actions
    waived = [log for log in logs if log["action"] == "waive"][0]
    assert waived["reason"] == "该部位取消"


def test_plan_summary_and_my_tasks(client):
    token, pid, *_ = _scenario(client)
    plan_id = _gen(client, token, pid, mode="commit").json()["plan_id"]
    items = client.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()

    # 把第一项分配给自己（当前用户）
    me = client.get(f"{BASE}/auth/me", headers=_auth(token)).json()
    client.patch(f"{BASE}/plan-items/{items[0]['id']}", json={
        "owner_id": me["id"], "due_date": "2020-01-01", "reason": "分派"}, headers=_auth(token))

    summary = client.get(f"{BASE}/plans/{plan_id}/summary", headers=_auth(token)).json()
    assert summary["total"] == 4
    assert summary["by_status"]["pending"] == 4
    assert summary["by_source"]["catalog"] == 4
    assert summary["completion_rate"] == 0
    assert summary["overdue"] == 1

    tasks = client.get(f"{BASE}/me/tasks", headers=_auth(token)).json()
    assert len(tasks) == 1
    assert tasks[0]["plan_id"] == plan_id
    assert tasks[0]["overdue"] is True

    # 非成员看不到项目任务
    _register(client, "p2_stranger")
    stranger = _login(client, "p2_stranger")
    assert client.get(f"{BASE}/me/tasks", headers=_auth(stranger)).json() == []


def test_non_member_forbidden_and_readonly_archived(client):
    token, pid, *_ = _scenario(client)
    _register(client, "p2_stranger2")
    stranger = _login(client, "p2_stranger2")

    r = client.post(f"{BASE}/projects/{pid}/processes", json={"name": "越权"},
                    headers=_auth(stranger))
    assert r.status_code == 403
    r = _gen(client, stranger, pid)
    assert r.status_code == 403

    # 编辑者（非系统管理员）在归档后不可写
    _register(client, "p2_editor")
    editor = _login(client, "p2_editor")
    editor_id = client.get(f"{BASE}/auth/me", headers=_auth(editor)).json()["id"]
    r = client.post(f"{BASE}/projects/{pid}/members",
                    json={"user_id": editor_id, "role": "editor"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    r = client.post(f"{BASE}/projects/{pid}/processes", json={"name": "编辑者新增"},
                    headers=_auth(editor))
    assert r.status_code == 201, r.text

    r = client.post(f"{BASE}/projects/{pid}/archive", headers=_auth(token))
    assert r.status_code == 200 and r.json()["status"] == "archived", r.text
    r = client.post(f"{BASE}/projects/{pid}/processes", json={"name": "归档后新增"},
                    headers=_auth(editor))
    assert r.status_code == 409 and _err(r) == "PROJECT_ARCHIVED", r.text
