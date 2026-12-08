"""v2.1 资料员模式：五张表保存与派生。"""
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


def _scenario(c):
    _register(c, "form_admin")
    token = _login(c, "form_admin")
    r = c.post(f"{BASE}/projects", json={
        "name": "五表测试工程", "code": "FORM-P1", "project_type": "住宅",
        "build_unit": "建设单位", "construction_unit": "施工单位"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    r = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": "1号楼", "node_type": "unit"}, headers=_auth(token))
    unit = r.json()["id"]
    r = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": "3层顶板", "node_type": "floor", "parent_id": unit},
        headers=_auth(token))
    node = r.json()["id"]
    return token, pid, node


def test_form_workbench_saves_and_derives_with_two_manual_fields(client):
    token, pid, node = _scenario(client)

    r = client.get(f"{BASE}/projects/{pid}/form-workbench",
                   params={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["forms"]) == 5
    assert body["dictionary"]["header.project"] == "五表测试工程"
    assert body["dictionary"]["header.part"] == "1号楼 / 3层顶板"

    f02 = {
        "header.doc_no": "F-CON-02-001",
        "rebar.grade": "HRB400",
        "rebar.spec": "C16@200",
        "rebar.quantity": "128根",
        "rebar.spacing": "200mm",
        "rebar.cover": "25mm",
        "rebar.connection": "绑扎搭接",
        "rebar.joint_percent": "25%",
        "rebar.anchorage": "40d",
        "inspection.result": "合格",
    }
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-02:save",
                    json={"structure_node_id": node, "data": f02}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["instance"]["values"]["rebar.grade"] == "HRB400"

    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-03:generate",
                    json={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 200, r.text
    generated = r.json()
    values = generated["instance"]["values"]
    assert values["hidden.rebar_grade"] == "HRB400"
    assert values["hidden.rebar_spec"] == "C16@200"
    assert values["hidden.quantity"] == "128根"
    assert values["hidden.spacing"] == "200mm"
    assert values["hidden.cover"] == "25mm"
    assert values["hidden.connection"] == "绑扎搭接"
    assert values["hidden.joint_percent"] == "25%"
    assert values["hidden.inspection_no"] == "F-CON-02-001"
    # 生成后仍允许补录的字段：资料编号 + 附件说明，共 2 个；签字不计入“填数”
    assert "hidden.attachment" in generated["manual_fields"]
    assert len(generated["manual_fields"]) <= 2, generated["manual_fields"]

    r = client.get(f"{BASE}/projects/{pid}/form-workbench",
                   params={"structure_node_id": node}, headers=_auth(token))
    forms = {f["code"]: f for f in r.json()["forms"]}
    assert forms["F-CON-02"]["instance"]["values"]["header.project"] == "五表测试工程"
    assert forms["F-CON-03"]["instance"]["values"]["hidden.rebar_grade"] == "HRB400"
    assert forms["F-CON-03"]["can_generate"] is False


def test_form_generate_requires_upstream(client):
    token, pid, node = _scenario(client)
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-03:generate",
                    json={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "FORM_SOURCE_MISSING"


def test_form_chain_can_build_pour_and_lot(client):
    token, pid, node = _scenario(client)
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-01:save",
                    json={"structure_node_id": node, "data": {
                        "header.doc_no": "F-CON-01-001", "template.type": "木模板",
                        "inspection.result": "合格"}}, headers=_auth(token))
    assert r.status_code == 200, r.text
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-02:save",
                    json={"structure_node_id": node, "data": {
                        "header.doc_no": "F-CON-02-001", "rebar.grade": "HRB400",
                        "inspection.result": "合格"}}, headers=_auth(token))
    assert r.status_code == 200, r.text

    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-04:generate",
                    json={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 200, r.text
    v4 = r.json()["instance"]["values"]
    assert v4["pour.formwork_check"] == "F-CON-01-001"
    assert v4["pour.rebar_check"] == "F-CON-02-001"

    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-04:save",
                    json={"structure_node_id": node, "data": v4 | {
                        "header.doc_no": "F-CON-04-001", "pour.grade": "C30",
                        "pour.volume": "120m³", "pour.slump": "180mm",
                        "pour.specimen_no": "SY-001"}}, headers=_auth(token))
    assert r.status_code == 200, r.text
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-05:generate",
                    json={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 200, r.text
    v5 = r.json()["instance"]["values"]
    assert v5["lot.grade"] == "C30"
    assert v5["lot.volume"] == "120m³"
    assert v5["lot.slump"] == "180mm"
    assert v5["lot.specimen_no"] == "SY-001"


def test_derived_field_override_is_sticky(client):
    token, pid, node = _scenario(client)
    f02 = {
        "header.doc_no": "F-CON-02-001", "rebar.grade": "HRB400",
        "rebar.cover": "25mm", "inspection.result": "合格",
    }
    assert client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-02:save",
                       json={"structure_node_id": node, "data": f02},
                       headers=_auth(token)).status_code == 200
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-03:generate",
                    json={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 200, r.text
    origins = r.json()["instance"]["origins"]
    assert origins["hidden.rebar_grade"]["source_form_code"] == "F-CON-02"
    assert origins["hidden.rebar_grade"]["overridden"] is False

    # 人工把派生字段改成 HRB500，标记为已修改
    f03_values = r.json()["instance"]["values"] | {"hidden.rebar_grade": "HRB500"}
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-03:save",
                    json={"structure_node_id": node, "data": f03_values},
                    headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["instance"]["origins"]["hidden.rebar_grade"]["overridden"] is True

    # 上游改牌号并重新生成：已覆盖字段保留 HRB500，未覆盖字段跟着更新
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-02:save",
                    json={"structure_node_id": node, "data": f02 | {
                        "rebar.grade": "HRB500E", "rebar.cover": "30mm"}},
                    headers=_auth(token))
    assert r.status_code == 200, r.text
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-03:generate",
                    json={"structure_node_id": node}, headers=_auth(token))
    assert r.status_code == 200, r.text
    v = r.json()["instance"]["values"]
    assert v["hidden.rebar_grade"] == "HRB500"
    assert v["hidden.cover"] == "30mm"


def test_dictionary_header_is_read_only(client):
    token, pid, node = _scenario(client)
    r = client.post(f"{BASE}/projects/{pid}/form-workbench/F-CON-02:save",
                    json={"structure_node_id": node, "data": {
                        "header.project": "被篡改的工程名", "rebar.grade": "HRB400"}},
                    headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["instance"]["values"]["header.project"] == "五表测试工程"
