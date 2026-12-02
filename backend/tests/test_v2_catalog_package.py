"""v2.0 P1：陕西房建目录包骨架、目录-标准约束、语义字段应用测试。"""
import sys
from pathlib import Path

BASE = "/api/v1"
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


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
    _register(c, "cat_admin")
    return _login(c, "cat_admin")


def _project(c, token, code="CAT-P1"):
    r = c.post(f"{BASE}/projects", json={
        "name": f"{code} 工程", "code": code, "project_type": "住宅"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _standard(c, token, code="GB 50300-2013"):
    r = c.post(f"{BASE}/standards", json={
        "code": code, "name": "建筑工程施工质量验收统一标准",
        "category": "national", "region_code": "", "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程", "verification_state": "unverified"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _catalog(c, token, *, code="CT-SN-FJ-2025", region="610000", standard_id=None,
             items=None):
    body = {
        "code": code, "name": "陕西省房屋建筑工程资料目录（骨架）",
        "engineering_type": "房屋建筑工程",
        "region_code": region, "professional_category": "房屋建筑",
        "items": items or [
            {"code": "SN-FJ-01", "name": "地基与基础", "required_qty": None,
             "children": [{"code": "SN-FJ-01-01", "name": "地基", "required_qty": 1}]},
        ],
    }
    if standard_id:
        body["standard_id"] = standard_id
    r = c.post(f"{BASE}/catalogs", json=body, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


# --------------------------------------------------------- 目录包骨架内容
def test_shaanxi_catalog_skeleton_shape():
    sys.path.insert(0, str(SCRIPTS))
    import seed_shaanxi_catalog as seed

    items = seed.build_items()
    assert len(items) == 10  # 10 个分部
    assert items[0]["code"] == "SN-FJ-01"
    assert items[0]["required_qty"] is None  # 分部不参与计划

    flat = []

    def walk(nodes, depth=1):
        for n in nodes:
            flat.append((n["code"], n["name"], depth, n["required_qty"]))
            walk(n.get("children") or [], depth + 1)

    walk(items)
    assert 60 <= len(flat) <= 120, f"节点数 {len(flat)} 超出骨架范围"
    depths = {d for _, _, d, _ in flat}
    assert depths == {1, 2, 3}  # 分部/子分部/分项 三层
    leaves = [n for n in flat if n[2] >= 2]
    assert all(n[3] == 1 for n in leaves)
    # 分项样板只在混凝土结构下
    subitems = [n for n in flat if n[2] == 3]
    assert len(subitems) == 6
    assert all(n[0].startswith("SN-FJ-02-01-") for n in subitems)


# --------------------------------------------------- 目录与标准绑定的约束
def test_catalog_publish_requires_standard_for_region(client):
    admin = _admin(client)
    cat = _catalog(client, admin, code="CT-NO-STD", region="610000")
    r = client.post(f"{BASE}/catalogs/{cat['id']}/publish", headers=_auth(admin))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "CATALOG_STANDARD_REQUIRED"

    # 无地区语义的旧式目录不受该约束（兼容 v1.6.0）
    legacy = _catalog(client, admin, code="CT-LEGACY", region="", standard_id=None)
    r = client.post(f"{BASE}/catalogs/{legacy['id']}/publish", headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published"


def test_catalog_publish_with_standard_and_unknown_standard_404(client):
    admin = _admin(client)
    std = _standard(client, admin)
    cat = _catalog(client, admin, code="CT-WITH-STD", standard_id=std["id"])
    r = client.post(f"{BASE}/catalogs/{cat['id']}/publish", headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published"

    r = client.post(f"{BASE}/catalogs", json={
        "code": "CT-BAD-STD", "name": "错误标准目录",
        "region_code": "610000", "standard_id": "not-exists",
        "items": [{"code": "X", "name": "X"}],
    }, headers=_auth(admin))
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "STANDARD_NOT_FOUND"


def test_catalog_region_and_professional_filters(client):
    admin = _admin(client)
    _catalog(client, admin, code="CT-FILTER-A", region="610000")
    _catalog(client, admin, code="CT-FILTER-B", region="110000")

    r = client.get(f"{BASE}/catalogs", params={"region_code": "610000", "include_drafts": "true"},
                   headers=_auth(admin))
    assert r.status_code == 200
    codes = {row["code"] for row in r.json()}
    assert "CT-FILTER-A" in codes and "CT-FILTER-B" not in codes


# ------------------------------------------------- 语义字段透传到工程目录
def test_catalog_apply_writes_semantic_fields(client):
    admin = _admin(client)
    std = _standard(client, admin, code="GB 50300-2013-X")
    cat = _catalog(client, admin, code="CT-APPLY", standard_id=std["id"], items=[
        {"code": "SN-FJ-01", "name": "地基与基础", "required_qty": None,
         "default_template_code": "", "standard_clause_refs": ["GB 50300-2013 4.0.1"],
         "children": [
             {"code": "SN-FJ-01-01", "name": "地基", "required_qty": 2,
              "default_template_code": "TPL-DEMO", "standard_clause_refs": []},
         ]},
    ])
    client.post(f"{BASE}/catalogs/{cat['id']}/publish", headers=_auth(admin))
    project_id = _project(client, admin, code="CAT-APPLY")
    r = client.post(f"{BASE}/projects/{project_id}/catalog/apply",
                    json={"catalog_id": cat["id"], "mode": "merge"}, headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert len(r.json()["created"]) == 2

    r = client.get(f"{BASE}/projects/{project_id}/categories", headers=_auth(admin))
    assert r.status_code == 200, r.text
    nodes = r.json()

    def walk(items):
        for n in items:
            yield n
            yield from walk(n.get("children") or [])

    by_code = {n["code"]: n for n in walk(nodes)}
    assert by_code["SN-FJ-01"]["required_qty"] is None
    assert by_code["SN-FJ-01"]["catalog_node_code"] == "SN-FJ-01"
    leaf = by_code["SN-FJ-01-01"]
    assert leaf["required_qty"] == 2
    assert leaf["default_template_code"] == "TPL-DEMO"
    assert by_code["SN-FJ-01"]["standard_clause_refs"] == ["GB 50300-2013 4.0.1"]


def test_legacy_category_has_null_required_qty(client):
    admin = _admin(client)
    project_id = _project(client, admin, code="CAT-LEGACY-2")
    r = client.post(f"{BASE}/projects/{project_id}/categories",
                    json={"name": "历史目录", "code": "OLD-1"}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    node = r.json()
    assert node["required_qty"] is None
    assert node["catalog_node_code"] == ""
    assert node["standard_clause_refs"] == []
