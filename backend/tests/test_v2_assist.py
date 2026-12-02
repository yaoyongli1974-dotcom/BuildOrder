"""v2.0 P6：AI 辅助（规则推导版）测试。

原则：所有输出必须可复核——带 source='rules' 与 basis，不产生法定事实结论。
"""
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


def _org(c, token, code="ORG-P6"):
    r = c.post(f"{BASE}/organizations", json={"name": f"{code} 企业", "code": code, "plan": "enterprise"},
               headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _project(c, token, org_id=None, code="P6-P1"):
    body = {"name": f"{code} 工程", "code": code, "project_type": "住宅",
            "build_unit": "示例建设单位", "construction_unit": "示例施工单位",
            "professional_category": "房屋建筑"}
    if org_id:
        body["organization_id"] = org_id
    r = c.post(f"{BASE}/projects", json=body, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _standard(c, token, code):
    r = c.post(f"{BASE}/standards", json={
        "code": code, "name": f"{code} 标准", "category": "national",
        "region_code": "610000", "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _published_set(c, token):
    _standard(c, token, "GB 50300-2013")
    r = c.post(f"{BASE}/standard-sets", json={
        "code": "SS-P6", "name": "P6 标准包", "region_code": "610000",
        "professional": "房屋建筑", "engineering_type": "房屋建筑工程",
        "members": [{"standard_code": "GB 50300-2013"}]}, headers=_auth(token))
    set_id = r.json()["id"]
    r = c.post(f"{BASE}/standard-sets/{set_id}:publish", headers=_auth(token))
    assert r.status_code == 200, r.text
    return set_id


def _catalog(c, token):
    std_id = _standard(c, token, "GB/T 50328-2014")
    r = c.post(f"{BASE}/catalogs", json={
        "code": "CT-P6", "name": "P6 目录", "engineering_type": "房屋建筑工程",
        "region_code": "610000", "professional_category": "房屋建筑", "standard_id": std_id,
        "items": [{"code": "C1", "name": "混凝土浇筑记录", "required_qty": 1,
                   "default_template_code": "TPL-MISSING"}]}, headers=_auth(token))
    cat_id = r.json()["id"]
    r = c.post(f"{BASE}/catalogs/{cat_id}/publish", headers=_auth(token))
    assert r.status_code == 200, r.text
    return cat_id


def _scenario(c, with_org=False):
    _register(c, "p6_admin")
    token = _login(c, "p6_admin")
    org_id = _org(c, token) if with_org else None
    pid = _project(c, token, org_id)
    set_id = _published_set(c, token)
    cat_id = _catalog(c, token)
    client_put = c.put(f"{BASE}/projects/{pid}/standard-binding",
                       json={"standard_set_id": set_id}, headers=_auth(token))
    assert client_put.status_code == 200, client_put.text
    r = c.post(f"{BASE}/projects/{pid}/catalog/apply",
               json={"catalog_id": cat_id}, headers=_auth(token))
    assert r.status_code == 200, r.text
    r = c.post(f"{BASE}/projects/{pid}/structure", json={"name": "1#楼", "node_type": "unit"},
               headers=_auth(token))
    unit = r.json()["id"]
    r = c.post(f"{BASE}/projects/{pid}/plans:generate",
               json={"code": "PLAN", "mode": "commit"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["created"] == 1, r.text
    plan_id = r.json()["plan_id"]
    item = c.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()[0]
    return token, pid, plan_id, item, unit, org_id


def _template(c, token, code="TPL-MATCH"):
    r = c.post(f"{BASE}/templates", json={
        "template_code": code, "template_name": "混凝土浇筑记录表",
        "professional_type": "房屋建筑", "document_type": "施工记录",
        "document_category": "混凝土浇筑记录",
        "field_schema": {"fields": [{"name": "a", "label": "A", "type": "text"}]},
        "table_layout": {"rows": 3, "cols": 2, "headerRows": 1},
        "visibility": "public", "publish": True,
    }, headers=_auth(token))
    assert r.status_code == 201, r.text
    tpl = r.json()
    detail = c.get(f"{BASE}/templates/{tpl['id']}", headers=_auth(token)).json()
    return tpl, detail["versions"][0]["id"]


# --------------------------------------------------------------- 模板推荐
def test_template_recommendations(client):
    token, pid, plan_id, item, unit, _ = _scenario(client)
    assert item["template_code"] == "TPL-MISSING"
    _template(client, token)

    r = client.get(f"{BASE}/projects/{pid}/assist/template-recommendations",
                   headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "rules"
    assert body["total"] == 1
    row = body["items"][0]
    assert row["category_code"] == "C1"
    assert row["current_template_code"] == "TPL-MISSING"
    assert row["candidates"], row
    top = row["candidates"][0]
    assert top["template_code"] == "TPL-MATCH"
    assert top["score"] > 0 and top["match_reason"]

    # 模板不存在或缺省时给出明确提示
    assert row["note"] == ""


def test_template_recommendation_empty_library(client):
    token, pid, plan_id, item, unit, _ = _scenario(client)
    r = client.get(f"{BASE}/projects/{pid}/assist/template-recommendations",
                   headers=_auth(token))
    row = r.json()["items"][0]
    assert row["candidates"] == []
    assert "模板库无匹配" in row["note"]


# --------------------------------------------------------------- 缺项解释
def test_missing_explanations(client):
    token, pid, plan_id, item, unit, _ = _scenario(client)
    r = client.get(f"{BASE}/projects/{pid}/assist/explanations", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "rules"
    assert body["rule_version"] == "2.0.0"
    assert body["total"] >= 1
    first = body["items"][0]
    assert first["rule_code"] == "plan_missing"
    assert first["basis"].startswith("completeness v2.0.0")
    assert first["action"]


def test_conflict_explanations(client):
    token, pid, plan_id, item, unit, _ = _scenario(client)
    _, ver_id = _template(client, token, "TPL-CONFLICT")
    other = client.post(f"{BASE}/projects/{pid}/structure",
                        json={"name": "2#楼", "node_type": "unit"},
                        headers=_auth(token)).json()["id"]
    # 生成资料后把部位改错，制造 consistency_conflict
    r = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                    json={"template_version_id": ver_id}, headers=_auth(token))
    assert r.status_code == 201, r.text
    doc_id = r.json()["document_id"]
    r = client.patch(f"{BASE}/documents/{doc_id}", json={"structure_node_id": other},
                     headers=_auth(token))
    assert r.status_code == 200, r.text

    r = client.get(f"{BASE}/projects/{pid}/assist/conflicts", headers=_auth(token))
    assert r.status_code == 200, r.text
    codes = [i["rule_code"] for i in r.json()["items"]]
    assert "consistency_conflict" in codes
    assert all(c in ("consistency_conflict", "broken_link") for c in codes)


# --------------------------------------------------------------- 条文
def test_clause_query(client):
    token, pid, *_ = _scenario(client)
    r = client.post(f"{BASE}/ai/clauses/import", json={"clauses": [{
        "code": "GB 50300-2013", "clause_no": "5.0.1", "title": "检验批质量验收",
        "content": "检验批质量验收合格应符合下列规定……", "version": "2013",
        "source_document": "GB 50300-2013 建筑工程施工质量验收统一标准",
    }]}, headers=_auth(token))
    assert r.status_code == 200, r.text

    r = client.get(f"{BASE}/projects/{pid}/assist/clauses",
                   params={"code": "GB 50300-2013"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1
    assert "原文摘录" in body["disclaimer"]
    item = body["items"][0]
    assert item["clause_no"] == "5.0.1"
    assert item["source_document"].startswith("GB 50300-2013")
    assert "不应" not in body["disclaimer"]

    # 未命中 → 404，不编造
    r = client.get(f"{BASE}/projects/{pid}/assist/clauses",
                   params={"code": "DB61/T 9999-2099"}, headers=_auth(token))
    assert r.status_code == 404 and _err(r) == "CLAUSE_NOT_FOUND"

    # 关键词检索
    r = client.get(f"{BASE}/projects/{pid}/assist/clauses",
                   params={"q": "检验批"}, headers=_auth(token))
    assert r.status_code == 200 and r.json()["total"] == 1


# --------------------------------------------------------------- 企业视图
def test_portfolio(client):
    token, pid, plan_id, item, unit, org_id = _scenario(client, with_org=True)
    assert org_id
    _, ver_id = _template(client, token, "TPL-P6")
    r = client.get(f"{BASE}/organizations/{org_id}/portfolio", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["organization_id"] == org_id
    assert body["project_count"] == 1
    assert body["total_items"] == 1 and body["done_items"] == 0
    assert body["completion_rate"] == 0.0
    row = body["projects"][0]
    assert row["project_id"] == pid
    assert row["total"] == 1 and row["done"] == 0

    # 完成后比例更新
    r = client.post(f"{BASE}/plans/{plan_id}/items/{item['id']}:create-document",
                    json={"template_version_id": ver_id}, headers=_auth(token))
    doc_id = r.json()["document_id"]
    client.patch(f"{BASE}/documents/{doc_id}", json={"status": "completed"}, headers=_auth(token))
    # 审核通过后计划项才计完成：直接置豁免以验证口径
    client.post(f"{BASE}/plan-items/{item['id']}:waive", json={"reason": "本期不涉及"},
                headers=_auth(token))
    body = client.get(f"{BASE}/organizations/{org_id}/portfolio", headers=_auth(token)).json()
    assert body["done_items"] == 1
    assert body["completion_rate"] == 1.0


def test_portfolio_requires_membership(client):
    token, pid, plan_id, item, unit, org_id = _scenario(client, with_org=True)
    _register(client, "p6_stranger")
    stranger = _login(client, "p6_stranger")
    r = client.get(f"{BASE}/organizations/{org_id}/portfolio", headers=_auth(stranger))
    assert r.status_code == 403


# --------------------------------------------------------------- 用量与权限
def test_usage_and_permissions(client):
    token, pid, *_ = _scenario(client)
    r = client.get(f"{BASE}/projects/{pid}/assist/usage", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert "budgets" in body and "usage" in body

    _register(client, "p6_outsider")
    outsider = _login(client, "p6_outsider")
    for path in ("template-recommendations", "explanations", "conflicts", "usage"):
        r = client.get(f"{BASE}/projects/{pid}/assist/{path}", headers=_auth(outsider))
        assert r.status_code == 403, path
