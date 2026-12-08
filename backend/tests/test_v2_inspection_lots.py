"""v2.0 P8：检验批参考数据入库与查询测试。"""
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


def _item(**over):
    row = {
        "standard_code": "GB50204-2015", "standard_version": "2015",
        "division": "主体结构", "subdivision": "混凝土结构", "item_work": "钢筋",
        "lot_id": "GB50204-2015/主体结构/混凝土结构/钢筋/钢筋进场",
        "lot_name": "钢筋进场", "category": "主控项目", "seq": 1,
        "clause_no": "5.2.1", "item_name": "钢筋进场检验",
        "quality_standard": "钢筋进场时应抽取试件作屈服强度等检验。",
        "inspection_method": "检查质量证明文件和抽样检验报告。",
        "inspection_quantity": "按进场批次和产品抽样检验方案确定。",
        "sub_item": "", "allowed_deviation": "", "source_page": "11/PDF21",
        "verification": "visual_verified_300dpi", "note": "",
    }
    row.update(over)
    return row


def _scenario(c):
    _register(c, "lot_admin")
    admin = _login(c, "lot_admin")
    return admin


def test_import_is_idempotent_and_replaces_lot(client):
    admin = _scenario(client)
    items = [
        _item(),
        _item(lot_id="GB50204-2015/主体结构/混凝土结构/钢筋/钢筋加工",
              lot_name="钢筋加工", category="一般项目", seq=1,
              clause_no="5.3.1", item_name="钢筋加工形状",
              sub_item="（表5.3.1 分组行）"),
        _item(lot_id="GB50204-2015/主体结构/混凝土结构/钢筋/钢筋加工",
              lot_name="钢筋加工", category="一般项目", seq=1,
              clause_no="5.3.1", item_name="受力钢筋长度",
              quality_standard="", sub_item="项次1", allowed_deviation="±10"),
    ]
    r = client.post(f"{BASE}/inspection-lots/import",
                    json={"items": items}, headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 3, r.text

    r = client.post(f"{BASE}/inspection-lots/import",
                    json={"items": items}, headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["skipped"] == 3, r.text

    # 同一 lot 只保留本次 payload 的行：删掉子行后旧子行应被清掉
    r = client.post(f"{BASE}/inspection-lots/import",
                    json={"items": items[:2], "replace_lots": True},
                    headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == 1, r.text

    rows = client.get(f"{BASE}/inspection-lots", headers=_auth(admin)).json()
    assert rows["total"] == 2 and len(rows["items"]) == 2


def test_query_filters_and_lot_summaries(client):
    admin = _scenario(client)
    items = [
        _item(),
        _item(lot_id="GB50204-2015/主体结构/混凝土结构/钢筋/钢筋加工",
              lot_name="钢筋加工", category="一般项目", seq=1,
              clause_no="5.3.1", item_name="受力钢筋长度",
              quality_standard="", sub_item="项次1", allowed_deviation="±10"),
    ]
    assert client.post(f"{BASE}/inspection-lots/import", json={"items": items},
                       headers=_auth(admin)).status_code == 200

    standards = client.get(f"{BASE}/inspection-lots/standards",
                           headers=_auth(admin)).json()
    assert standards == [{"standard_code": "GB50204-2015", "standard_version": "2015",
                          "total": 2, "lots": 2}]

    lots = client.get(f"{BASE}/inspection-lots/lots",
                      params={"standard_code": "GB50204-2015", "standard_version": "2015"},
                      headers=_auth(admin)).json()
    assert {row["lot_name"] for row in lots} == {"钢筋进场", "钢筋加工"}

    rows = client.get(f"{BASE}/inspection-lots",
                      params={"lot_name": "钢筋加工"},
                      headers=_auth(admin)).json()
    assert rows["total"] == 1 and rows["items"][0]["sub_item"] == "项次1"

    searched = client.get(f"{BASE}/inspection-lots", params={"q": "屈服强度"},
                          headers=_auth(admin)).json()
    assert searched["total"] == 1 and searched["items"][0]["clause_no"] == "5.2.1"


def test_import_rejects_invalid_category_and_requires_admin(client):
    admin = _scenario(client)
    bad = _item(category="其他")
    r = client.post(f"{BASE}/inspection-lots/import", json={"items": [bad]},
                    headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["rejected"] == 1, r.text

    _register(client, "lot_viewer")
    viewer = _login(client, "lot_viewer")
    r = client.post(f"{BASE}/inspection-lots/import", json={"items": [_item()]},
                    headers=_auth(viewer))
    assert r.status_code == 403, r.text
