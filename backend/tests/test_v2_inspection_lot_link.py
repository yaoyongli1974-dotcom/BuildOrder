"""v2.0 P10：检验批库 ↔ 项目质量台账的显式关联与覆盖率。"""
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


def _scenario(c, suffix=""):
    user = _register(c, f"q10_admin{suffix}")
    token = _login(c, f"q10_admin{suffix}")
    r = c.post(f"{BASE}/projects", json={
        "name": f"Q10-{suffix} 工程", "code": f"Q10-{suffix}",
        "project_type": "住宅", "build_unit": "建设单位",
        "construction_unit": "施工单位"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    r = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": "1#楼", "node_type": "unit"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return token, pid, r.json()["id"]


def _lot_row(lot, seq, clause, name):
    return {
        "standard_code": "GB50203-2011", "standard_version": "2011",
        "division": "主体结构", "subdivision": "砌体结构",
        "item_work": lot, "lot_id": f"{lot}/{lot}", "lot_name": lot,
        "category": "主控项目", "seq": seq, "row_no": seq,
        "clause_no": clause, "item_name": name,
        "quality_standard": "符合设计要求",
        "inspection_method": "检查试验报告",
        "inspection_quantity": "每检验批抽查不应少于5处",
        "source_page": "14/PDF24", "verification": "visual_verified_300dpi",
        "note": "",
    }


LOTS = [
    _lot_row("砖砌体", 1, "5.2.1", "砖和砂浆强度"),
    _lot_row("砖砌体", 2, "5.2.2", "灰缝砂浆饱满度"),
    _lot_row("砌筑砂浆", 1, "4.0.12", "砂浆强度"),
]


def _import_lots(c, token):
    r = c.post(f"{BASE}/inspection-lots/import", json={
        "items": LOTS, "dry_run": False, "replace_lots": True}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 3, r.text
    rows = c.get(f"{BASE}/inspection-lots", params={
        "standard_code": "GB50203-2011", "limit": 100},
        headers=_auth(token)).json()["items"]
    return {row["clause_no"]: row["id"] for row in rows}


def _coverage(c, token, pid):
    r = c.get(f"{BASE}/projects/{pid}/inspection-lot-coverage", params={
        "standard_code": "GB50203-2011", "standard_version": "2011"},
        headers=_auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def test_batch_links_lot_item_and_coverage(client):
    token, pid, node = _scenario(client)
    ids = _import_lots(client, token)

    r = client.post(f"{BASE}/projects/{pid}/inspection-batches", json={
        "structure_node_id": node, "subitem_code": "010101",
        "inspection_lot_item_id": ids["5.2.1"]}, headers=_auth(token))
    assert r.status_code == 201, r.text
    assert r.json()["inspection_lot_item_id"] == ids["5.2.1"]

    cov = _coverage(client, token, pid)
    assert cov["total"] == 2, cov
    assert cov["covered"] == 1, cov
    assert cov["missing"] == 1, cov
    by_lot = {row["lot_name"]: row for row in cov["items"]}
    assert by_lot["砖砌体"]["batch_no"] == "IB-001"
    assert by_lot["砌筑砂浆"]["batch_id"] is None


def test_same_lot_multiple_batches_count_once(client):
    token, pid, node = _scenario(client, "b")
    ids = _import_lots(client, token)
    for clause in ("5.2.1", "5.2.2"):
        r = client.post(f"{BASE}/projects/{pid}/inspection-batches", json={
            "structure_node_id": node, "subitem_code": "010101",
            "inspection_lot_item_id": ids[clause]}, headers=_auth(token))
        assert r.status_code == 201, r.text

    cov = _coverage(client, token, pid)
    assert cov["covered"] == 1, cov
    assert cov["missing"] == 1, cov


def test_unknown_lot_item_rejected_and_import_requires_admin(client):
    token, pid, node = _scenario(client, "c")
    r = client.post(f"{BASE}/projects/{pid}/inspection-batches", json={
        "structure_node_id": node, "subitem_code": "010101",
        "inspection_lot_item_id": "no-such-lot-item"}, headers=_auth(token))
    assert r.status_code == 404, r.text
    assert _err(r) == "INSPECTION_LOT_ITEM_NOT_FOUND"

    _register(client, "q10_reader_c")
    other = _login(client, "q10_reader_c")
    r = client.post(f"{BASE}/inspection-lots/import", json={
        "items": LOTS, "dry_run": False}, headers=_auth(other))
    assert r.status_code == 403, r.text
    assert _err(r) == "ADMIN_REQUIRED"
