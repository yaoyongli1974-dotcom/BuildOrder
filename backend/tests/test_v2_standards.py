"""v2.0 P1：地区标准、标准版本、标准包、工程绑定与结构/目录语义测试。"""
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


def _admin(c):
    _register(c, "std_admin")
    return _login(c, "std_admin")


def _project(c, token, code="STD-P1"):
    r = c.post(f"{BASE}/projects", json={
        "name": f"{code} 工程", "code": code, "project_type": "住宅",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _standard(c, token, code, **kw):
    body = {
        "code": code, "name": kw.pop("name", f"{code} 标准"),
        "category": kw.pop("category", "local"),
        "region_code": kw.pop("region_code", "610000"),
        "professional": kw.pop("professional", "房屋建筑"),
        "engineering_type": kw.pop("engineering_type", "房屋建筑工程"),
        "verification_state": kw.pop("verification_state", "unverified"),
    }
    body.update(kw)
    r = c.post(f"{BASE}/standards", json=body, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


# --------------------------------------------------------------- 标准主数据
def test_standard_crud_and_admin_only(client):
    admin = _admin(client)
    std = _standard(client, admin, "DB 61/T 5121-2025")
    assert std["status"] == "draft"
    assert std["verification_state"] == "unverified"

    # 重复编码
    r = client.post(f"{BASE}/standards", json={
        "code": "DB 61/T 5121-2025", "name": "重复"}, headers=_auth(admin))
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "STANDARD_EXISTS"

    # 普通用户无写权限
    _register(client, "std_plain")
    plain = _login(client, "std_plain")
    r = client.post(f"{BASE}/standards", json={
        "code": "X-001", "name": "非法"}, headers=_auth(plain))
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ADMIN_REQUIRED"

    # 列表与筛选
    _standard(client, admin, "GB 50300-2013", category="national",
              region_code="", professional="房屋建筑")
    r = client.get(f"{BASE}/standards?category=local", headers=_auth(plain))
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["total"] == 1 and page["pages"] == 1
    assert page["items"][0]["code"] == "DB 61/T 5121-2025"

    r = client.get(f"{BASE}/standards?search=50300", headers=_auth(plain))
    assert r.json()["total"] == 1

    # 详情 404
    r = client.get(f"{BASE}/standards/not-exist", headers=_auth(plain))
    assert r.status_code == 404


def test_standard_version_publish_supersedes(client):
    admin = _admin(client)
    std = _standard(client, admin, "DB 61/T 5121-2025")

    r = client.post(f"{BASE}/standards/{std['id']}/versions", json={
        "version_label": "2025-01-01", "notes": "首版"}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    v1 = r.json()

    r = client.post(
        f"{BASE}/standards/{std['id']}/versions/{v1['id']}:publish",
        headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published"
    assert r.json()["published_at"]

    detail = client.get(f"{BASE}/standards/{std['id']}", headers=_auth(admin)).json()
    assert detail["status"] == "active"

    r = client.post(f"{BASE}/standards/{std['id']}/versions", json={
        "version_label": "2026-01-01"}, headers=_auth(admin))
    v2 = r.json()
    r = client.post(
        f"{BASE}/standards/{std['id']}/versions/{v2['id']}:publish",
        headers=_auth(admin))
    assert r.status_code == 200, r.text

    versions = client.get(
        f"{BASE}/standards/{std['id']}/versions", headers=_auth(admin)).json()
    by_label = {v["version_label"]: v for v in versions}
    assert by_label["2025-01-01"]["status"] == "superseded"
    assert by_label["2026-01-01"]["status"] == "published"


def test_standard_applicability_unique(client):
    admin = _admin(client)
    std = _standard(client, admin, "GB 50300-2013", category="national")
    body = {"engineering_type": "房屋建筑工程", "professional": "房屋建筑",
            "mandatory": True, "note": "验收统一标准"}
    r = client.post(f"{BASE}/standards/{std['id']}/applicability", json=body,
                    headers=_auth(admin))
    assert r.status_code == 201, r.text
    r = client.post(f"{BASE}/standards/{std['id']}/applicability", json=body,
                    headers=_auth(admin))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "APPLICABILITY_EXISTS"


# --------------------------------------------------------------- 标准包
def test_standard_set_publish_and_project_binding(client):
    admin = _admin(client)
    s1 = _standard(client, admin, "DB 61/T 5121-2025")
    s2 = _standard(client, admin, "GB 50300-2013", category="national")

    # 空成员拒绝
    r = client.post(f"{BASE}/standard-sets", json={
        "code": "SS-SN-FJ-2025", "name": "陕西房建 2025"}, headers=_auth(admin))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "STANDARD_SET_EMPTY"

    r = client.post(f"{BASE}/standard-sets", json={
        "code": "SS-SN-FJ-2025", "name": "陕西房建 2025",
        "region_code": "610000", "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程",
        "members": [
            {"standard_code": "DB 61/T 5121-2025", "standard_id": s1["id"],
             "mandatory": True, "sort_order": 1},
            {"standard_code": "GB 50300-2013", "standard_id": s2["id"],
             "mandatory": True, "sort_order": 2},
        ]}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    st = r.json()
    assert st["version"] == 1 and len(st["members"]) == 2

    r = client.post(f"{BASE}/standard-sets/{st['id']}:publish", headers=_auth(admin))
    assert r.status_code == 200 and r.json()["status"] == "published"

    # 普通用户可见
    _register(client, "std_viewer")
    viewer = _login(client, "std_viewer")
    r = client.get(f"{BASE}/standard-sets?region_code=610000", headers=_auth(viewer))
    assert r.status_code == 200
    assert len(r.json()) == 1 and r.json()[0]["member_count"] == 2

    pid = _project(client, viewer)
    r = client.put(f"{BASE}/projects/{pid}/standard-binding", json={
        "standard_set_id": st["id"]}, headers=_auth(viewer))
    assert r.status_code == 200, r.text
    assert r.json()["standard_set_id"] == st["id"]

    r = client.get(f"{BASE}/projects/{pid}/standard-set", headers=_auth(viewer))
    assert r.status_code == 200
    assert r.json()["id"] == st["id"]


def test_standard_set_resolve_by_region_fallback(client):
    admin = _admin(client)
    _standard(client, admin, "DB 61/T 5121-2025")
    r = client.post(f"{BASE}/standard-sets", json={
        "code": "SS-SN-FJ-2025", "name": "陕西房建 2025",
        "region_code": "610000", "professional": "房屋建筑",
        "members": [{"standard_code": "DB 61/T 5121-2025"}]}, headers=_auth(admin))
    st = r.json()
    client.post(f"{BASE}/standard-sets/{st['id']}:publish", headers=_auth(admin))

    pid = _project(client, admin, "STD-P2")
    # 未显式绑定，仅设置地区/专业 → 自动匹配已发布标准包
    r = client.put(f"{BASE}/projects/{pid}/standard-binding", json={
        "region_code": "610000", "professional_category": "房屋建筑"},
        headers=_auth(admin))
    assert r.status_code == 200, r.text
    r = client.get(f"{BASE}/projects/{pid}/standard-set", headers=_auth(admin))
    assert r.status_code == 200
    assert r.json()["code"] == "SS-SN-FJ-2025"

    # 不匹配的专业 → 无标准包
    pid2 = _project(client, admin, "STD-P3")
    client.put(f"{BASE}/projects/{pid2}/standard-binding", json={
        "region_code": "610000", "professional_category": "市政工程"},
        headers=_auth(admin))
    r = client.get(f"{BASE}/projects/{pid2}/standard-set", headers=_auth(admin))
    assert r.status_code == 200 and r.json() is None


def test_project_binding_requires_published_and_permission(client):
    admin = _admin(client)
    _register(client, "std_outsider")
    outsider = _login(client, "std_outsider")
    pid = _project(client, admin, "STD-P4")

    # 非成员不能绑定
    r = client.put(f"{BASE}/projects/{pid}/standard-binding", json={
        "region_code": "610000"}, headers=_auth(outsider))
    assert r.status_code in (403, 404), r.text

    # 草稿标准包不可绑定
    _standard(client, admin, "DB 61/T 5121-2025")
    r = client.post(f"{BASE}/standard-sets", json={
        "code": "SS-DRAFT", "name": "草稿包", "region_code": "610000",
        "members": [{"standard_code": "DB 61/T 5121-2025"}]}, headers=_auth(admin))
    draft = r.json()
    r = client.put(f"{BASE}/projects/{pid}/standard-binding", json={
        "standard_set_id": draft["id"]}, headers=_auth(admin))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "STANDARD_SET_NOT_PUBLISHED"


# --------------------------------------------------------------- 结构与目录语义
def test_structure_node_attributes_roundtrip(client):
    admin = _admin(client)
    pid = _project(client, admin, "STD-P5")
    r = client.post(f"{BASE}/projects/{pid}/structure", json={
        "name": "1#楼", "node_type": "building",
        "attributes": {"floors": 18, "height_m": 54.6}}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    assert r.json()["attributes"] == {"floors": 18, "height_m": 54.6}

    r = client.post(f"{BASE}/projects/{pid}/structure", json={
        "name": "1#楼 3 层", "node_type": "floor",
        "parent_id": r.json()["id"], "attributes": {"floor": 3}},
        headers=_auth(admin))
    assert r.status_code == 201, r.text

    tree = client.get(f"{BASE}/projects/{pid}/structure", headers=_auth(admin)).json()
    root = tree[0]
    assert root["node_type"] == "building"
    assert root["attributes"]["floors"] == 18
    assert root["children"][0]["attributes"]["floor"] == 3


def test_category_semantic_fields_and_catalog_carry_through(client):
    admin = _admin(client)
    pid = _project(client, admin, "STD-P6")

    # 手工目录可写语义字段
    r = client.post(f"{BASE}/projects/{pid}/categories", json={
        "name": "检验批质量验收记录", "code": "C-01", "required_qty": 12,
        "default_template_code": "tpl-qua-005",
        "standard_clause_refs": ["GB 50300-2013 5.0.1"]}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    cat = r.json()
    assert cat["required_qty"] == 12
    assert cat["default_template_code"] == "tpl-qua-005"
    assert cat["standard_clause_refs"] == ["GB 50300-2013 5.0.1"]
    assert cat["catalog_node_code"] == ""

    # 目录模板携带语义 → 应用到项目
    r = client.post(f"{BASE}/catalogs", json={
        "code": "CAT-SN-FJ", "name": "陕西房建目录", "engineering_type": "房屋建筑工程",
        "items": [{"code": "A", "name": "施工管理资料", "children": [
            {"code": "A.1", "name": "开工报告", "required_qty": 1,
             "default_template_code": "tpl-doc-001",
             "standard_clause_refs": ["DB 61/T 5121-2025 4.1"]}]}]},
        headers=_auth(admin))
    assert r.status_code == 201, r.text
    catalog = r.json()
    client.post(f"{BASE}/catalogs/{catalog['id']}/publish", headers=_auth(admin))

    r = client.post(f"{BASE}/projects/{pid}/catalog/apply", json={
        "catalog_id": catalog["id"]}, headers=_auth(admin))
    assert r.status_code == 200, r.text

    tree = client.get(f"{BASE}/projects/{pid}/categories", headers=_auth(admin)).json()
    by_code = {}
    stack = list(tree)
    while stack:
        n = stack.pop()
        by_code[n["code"]] = n
        stack.extend(n.get("children") or [])
    assert by_code["A.1"]["required_qty"] == 1
    assert by_code["A.1"]["default_template_code"] == "tpl-doc-001"
    assert by_code["A.1"]["standard_clause_refs"] == ["DB 61/T 5121-2025 4.1"]
    # 旧目录模板（无语义字段）→ required_qty 为 None，不产生计划语义
    assert by_code["A"]["required_qty"] is None
