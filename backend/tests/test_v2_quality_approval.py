"""v2.0 P4：质量验收台账与审核签认测试。"""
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


def _project(c, token, code="P4-P1"):
    r = c.post(f"{BASE}/projects", json={
        "name": f"{code} 工程", "code": code, "project_type": "住宅",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _template(c, token, code="TPL-P4"):
    r = c.post(f"{BASE}/templates", json={
        "template_code": code, "template_name": f"{code} 模板",
        "field_schema": {"fields": [{"name": "a", "label": "A", "type": "text"}]},
        "table_layout": {"rows": 3, "cols": 2, "headerRows": 1},
        "visibility": "public", "publish": True}, headers=_auth(token))
    assert r.status_code == 201, r.text
    tpl = r.json()
    detail = c.get(f"{BASE}/templates/{tpl['id']}", headers=_auth(token)).json()
    return tpl, detail["versions"][0]


def _node(c, token, pid, name="1#楼", node_type="unit"):
    r = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": name, "node_type": node_type}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _completed_doc(c, token, pid, ver_id, title="检验批质量验收记录"):
    r = c.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver_id, "title": title}, headers=_auth(token))
    assert r.status_code == 201, r.text
    doc = r.json()
    r = c.patch(f"{BASE}/documents/{doc['id']}", json={"status": "completed"},
                headers=_auth(token))
    assert r.status_code == 200, r.text
    return doc


def _scenario(c, suffix=""):
    _register(c, f"p4_admin{suffix}")
    token = _login(c, f"p4_admin{suffix}")
    pid = _project(c, token, f"P4-P1{suffix}")
    tpl, ver = _template(c, token, f"TPL-P4{suffix}")
    node = _node(c, token, pid)
    creator = c.get(f"{BASE}/auth/me", headers=_auth(token)).json()
    return token, pid, ver["id"], node, creator


def _add_editor(c, token, pid, username):
    user = _register(c, username)
    r = c.post(f"{BASE}/projects/{pid}/members", json={
        "user_id": user["id"], "role": "editor"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return user, _login(c, username)


def _submit(c, token, doc_id, steps=None):
    body = {"steps": steps or [], "comment": "提交审核"}
    return c.post(f"{BASE}/documents/{doc_id}:submit", json=body, headers=_auth(token))


def _decide(c, token, task_id, decision="approved", comment=""):
    return c.post(f"{BASE}/approval-tasks/{task_id}:decide",
                  json={"decision": decision, "comment": comment}, headers=_auth(token))


def _tasks(c, token, doc_id):
    return c.get(f"{BASE}/documents/{doc_id}/approvals", headers=_auth(token)).json()["tasks"]


# --------------------------------------------------------------- 质量台账
def test_inspection_batch_crud_and_conclude(client):
    token, pid, ver, node, creator = _scenario(client)
    doc = _completed_doc(client, token, pid, ver)

    r = client.post(f"{BASE}/projects/{pid}/inspection-batches", json={
        "structure_node_id": node, "subitem_code": "010101",
        "quantity": 12.5, "unit": "m3", "source_document_id": doc["id"]},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    batch = r.json()
    assert batch["batch_no"] == "IB-001"
    assert batch["conclusion"] == "pending"

    r = client.get(f"{BASE}/projects/{pid}/inspection-batches",
                   params={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 200 and len(r.json()) == 1

    r = client.patch(f"{BASE}/projects/{pid}/inspection-batches/{batch['id']}",
                     json={"quantity": 13.0, "remark": "补录"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["quantity"] == 13.0

    # 结论
    r = client.post(f"{BASE}/projects/{pid}/inspection-batches/{batch['id']}:conclude",
                    json={"conclusion": "pass", "remark": "符合要求"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["conclusion"] == "pass"
    assert r.json()["conclusion_by"] == creator["id"]
    assert r.json()["concluded_at"] is not None

    r = client.post(f"{BASE}/projects/{pid}/inspection-batches/{batch['id']}:conclude",
                    json={"conclusion": "unknown"}, headers=_auth(token))
    assert r.status_code == 422, r.text

    # 非法部位
    r = client.post(f"{BASE}/projects/{pid}/inspection-batches", json={
        "structure_node_id": "no-such-node"}, headers=_auth(token))
    assert r.status_code == 400 and _err(r) == "INVALID_STRUCTURE_NODE"
    assert r.status_code == 400 and _err(r) == "INVALID_STRUCTURE_NODE"

    r = client.delete(f"{BASE}/projects/{pid}/inspection-batches/{batch['id']}", headers=_auth(token))
    assert r.status_code == 200
    r = client.get(f"{BASE}/projects/{pid}/inspection-batches", headers=_auth(token))
    assert r.json() == []


def test_material_test_and_acceptance_chain(client):
    token, pid, ver, node, creator = _scenario(client)
    doc = _completed_doc(client, token, pid, ver, "材料进场验收记录")

    r = client.post(f"{BASE}/projects/{pid}/materials", json={
        "material_name": "HRB400 钢筋", "material_code": "GJ-01", "batch_no": "B2024-01",
        "supplier": "示例钢厂", "certificate_no": "CERT-001", "recheck_required": True,
        "structure_node_id": node, "source_document_id": doc["id"]}, headers=_auth(token))
    assert r.status_code == 201, r.text
    mat = r.json()

    r = client.post(f"{BASE}/projects/{pid}/tests", json={
        "test_type": "钢筋复试", "specimen_no": "S-001", "result": "qualified",
        "lab_name": "示例检测中心", "material_record_id": mat["id"],
        "structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 201, r.text
    test = r.json()
    assert test["material_record_id"] == mat["id"]

    r = client.patch(f"{BASE}/projects/{pid}/materials/{mat['id']}", json={"recheck_result": "qualified"},
                     headers=_auth(token))
    assert r.status_code == 200 and r.json()["recheck_result"] == "qualified"
    r = client.patch(f"{BASE}/projects/{pid}/materials/{mat['id']}", json={"recheck_result": "wat"},
                     headers=_auth(token))
    assert r.status_code == 422

    # 检验批 + 验收
    r = client.post(f"{BASE}/projects/{pid}/inspection-batches", json={
        "structure_node_id": node, "subitem_code": "020102"}, headers=_auth(token))
    batch = r.json()
    r = client.post(f"{BASE}/projects/{pid}/acceptance-records", json={
        "inspection_batch_id": batch["id"], "acceptance_type": "supervisor",
        "conclusion": "pass"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    assert r.json()["accepted_by"] == creator["id"]

    r = client.post(f"{BASE}/projects/{pid}/acceptance-records", json={
        "inspection_batch_id": batch["id"], "acceptance_type": "nobody",
        "conclusion": "pass"}, headers=_auth(token))
    assert r.status_code == 422

    summary = client.get(f"{BASE}/projects/{pid}/quality-records/summary",
                         headers=_auth(token)).json()
    assert summary["inspection_batches"]["total"] == 1
    assert summary["materials"]["total"] == 1
    assert summary["tests"]["total"] == 1
    assert summary["acceptances"]["total"] == 1


# --------------------------------------------------------------- 审核链
def test_approval_chain_full_flow_and_sign(client):
    token, pid, ver, node, creator = _scenario(client, "a")
    u2, t2 = _add_editor(client, token, pid, "p4_reviewer_a")
    doc = _completed_doc(client, token, pid, ver)

    steps = [
        {"role": "self_check"},
        {"role": "project_review", "assignee_id": u2["id"]},
        {"role": "supervisor", "assignee_id": u2["id"]},
        {"role": "client", "assignee_id": u2["id"]},
    ]
    r = _submit(client, token, doc["id"], steps)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workflow_state"] == "submitted"
    assert body["document_status"] == "reviewing"
    assert len(body["tasks"]) == 4
    assert body["tasks"][0]["status"] == "in_progress"
    assert body["tasks"][0]["assignee_id"] == creator["id"]
    assert body["round"] == 1

    tid = body["tasks"][0]["id"]
    r = _decide(client, token, tid)
    assert r.status_code == 200, r.text

    # 越序：第 3 步未到
    tasks = _tasks(client, token, doc["id"])
    r = _decide(client, t2, tasks[2]["id"])
    assert r.status_code == 409 and _err(r) == "APPROVAL_OUT_OF_ORDER"

    for task in tasks[1:]:
        r = _decide(client, t2, task["id"])
        assert r.status_code == 200, r.text

    detail = client.get(f"{BASE}/documents/{doc['id']}/approvals", headers=_auth(token)).json()
    assert detail["document_status"] == "approved"
    assert detail["workflow_state"] == "approved"
    assert len(detail["records"]) == 4

    # 编制人不能自签
    r = client.post(f"{BASE}/documents/{doc['id']}:sign",
                    json={"signer_role": "编制人"}, headers=_auth(token))
    assert r.status_code == 403 and _err(r) == "SELF_SIGN_FORBIDDEN"

    r = client.post(f"{BASE}/documents/{doc['id']}:sign",
                    json={"signer_role": "项目技术负责人"}, headers=_auth(t2))
    assert r.status_code == 201, r.text
    sig = r.json()
    assert sig["signature_kind"] == "business_confirm"
    assert sig["revoked_at"] is None

    r = client.post(f"{BASE}/documents/{doc['id']}:sign", json={}, headers=_auth(t2))
    assert r.status_code == 409 and _err(r) == "SIGNATURE_EXISTS"

    r = client.post(f"{BASE}/signatures/{sig['id']}:revoke",
                    json={"reason": "签名有误"}, headers=_auth(t2))
    assert r.status_code == 200, r.text
    assert r.json()["revoked_at"] is not None
    r = client.post(f"{BASE}/signatures/{sig['id']}:revoke", json={}, headers=_auth(t2))
    assert r.status_code == 409 and _err(r) == "SIGNATURE_ALREADY_REVOKED"


def test_self_review_forbidden_and_duplicate_role(client):
    token, pid, ver, node, creator = _scenario(client, "b")
    doc = _completed_doc(client, token, pid, ver)

    r = _submit(client, token, doc["id"], [
        {"role": "project_review", "assignee_id": creator["id"]}])
    assert r.status_code == 403 and _err(r) == "SELF_REVIEW_FORBIDDEN"

    r = _submit(client, token, doc["id"], [
        {"role": "project_review"}, {"role": "project_review"}])
    assert r.status_code == 422 and _err(r) == "DUPLICATE_APPROVAL_STEP"

    # 未完成资料不能提交
    draft = client.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver, "title": "草稿"}, headers=_auth(token)).json()
    r = _submit(client, token, draft["id"])
    assert r.status_code == 409 and _err(r) == "DOCUMENT_NOT_SUBMITTABLE"


def test_return_then_resubmit_round_plus_one(client):
    token, pid, ver, node, creator = _scenario(client, "c")
    u2, t2 = _add_editor(client, token, pid, "p4_reviewer_c")
    doc = _completed_doc(client, token, pid, ver)

    r = _submit(client, token, doc["id"], [
        {"role": "project_review", "assignee_id": u2["id"]},
        {"role": "supervisor", "assignee_id": u2["id"]}])
    assert r.status_code == 200
    tasks = _tasks(client, token, doc["id"])
    r = _decide(client, t2, tasks[0]["id"], "returned", "数据不全")
    assert r.status_code == 200

    detail = client.get(f"{BASE}/documents/{doc['id']}/approvals", headers=_auth(token)).json()
    assert detail["workflow_state"] == "returned"
    assert detail["document_status"] == "editing"
    cancelled = [t for t in detail["tasks"] if t["status"] == "cancelled"]
    assert len(cancelled) == 1

    # 整改完成后重新提交 → 新轮次
    r = client.patch(f"{BASE}/documents/{doc['id']}", json={"status": "completed"},
                     headers=_auth(token))
    assert r.status_code == 200, r.text
    r = _submit(client, token, doc["id"], [
        {"role": "project_review", "assignee_id": u2["id"]}])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["round"] == 2
    second_round = [t for t in body["tasks"] if t["round"] == 2]
    assert len(second_round) == 1
    assert second_round[0]["step_role"] == "project_review"


def test_stale_review_blocks_decision(client):
    token, pid, ver, node, creator = _scenario(client, "d")
    u2, t2 = _add_editor(client, token, pid, "p4_reviewer_d")
    doc = _completed_doc(client, token, pid, ver)

    r = _submit(client, token, doc["id"], [
        {"role": "project_review", "assignee_id": u2["id"]}])
    assert r.status_code == 200

    # 审核期间修改资料 → 版本漂移
    detail = client.get(f"{BASE}/documents/{doc['id']}", headers=_auth(token)).json()
    r = client.post(f"{BASE}/documents/{doc['id']}/save", json={
        "version": detail["document"]["version"], "data": {"a": "changed"}},
        headers=_auth(token))
    assert r.status_code == 200, r.text

    tasks = _tasks(client, token, doc["id"])
    r = _decide(client, t2, tasks[0]["id"])
    assert r.status_code == 409 and _err(r) == "REVIEW_STALE_VERSION"


def test_withdraw_permissions(client):
    token, pid, ver, node, creator = _scenario(client, "e")
    _register(client, "p4_stranger_e")
    t3 = _login(client, "p4_stranger_e")
    doc = _completed_doc(client, token, pid, ver)

    r = _submit(client, token, doc["id"])
    assert r.status_code == 200

    r = client.post(f"{BASE}/documents/{doc['id']}:withdraw",
                    json={"reason": "非本人"}, headers=_auth(t3))
    assert r.status_code == 403

    r = client.post(f"{BASE}/documents/{doc['id']}:withdraw",
                    json={"reason": "资料需补充"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    detail = client.get(f"{BASE}/documents/{doc['id']}/approvals", headers=_auth(token)).json()
    assert detail["workflow_state"] == "withdrawn"
    assert detail["document_status"] == "completed"


def test_me_approvals_and_project_tasks(client):
    token, pid, ver, node, creator = _scenario(client, "f")
    u2, t2 = _add_editor(client, token, pid, "p4_reviewer_f")
    doc = _completed_doc(client, token, pid, ver)
    _submit(client, token, doc["id"], [
        {"role": "project_review", "assignee_id": u2["id"]}])

    mine = client.get(f"{BASE}/me/approvals", headers=_auth(t2)).json()
    assert len(mine) == 1
    assert mine[0]["document_id"] == doc["id"]
    assert mine[0]["project_name"].endswith("工程")

    all_tasks = client.get(f"{BASE}/projects/{pid}/approval-tasks",
                           headers=_auth(token)).json()
    assert len(all_tasks) == 1


def test_non_member_forbidden(client):
    token, pid, ver, node, creator = _scenario(client, "g")
    _register(client, "p4_outsider_g")
    t3 = _login(client, "p4_outsider_g")
    doc = _completed_doc(client, token, pid, ver)

    r = client.post(f"{BASE}/projects/{pid}/materials", json={"material_name": "越权"},
                    headers=_auth(t3))
    assert r.status_code == 403
    r = _submit(client, t3, doc["id"])
    assert r.status_code == 403
