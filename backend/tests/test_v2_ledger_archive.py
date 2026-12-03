"""v2.0 P5：资料台账、组卷与竣工交付测试。"""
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


def _project(c, token, code="P5-P1"):
    r = c.post(f"{BASE}/projects", json={
        "name": f"{code} 工程", "code": code, "project_type": "住宅",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位"},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _node(c, token, pid, name, node_type="unit", parent_id=None):
    r = c.post(f"{BASE}/projects/{pid}/structure", json={
        "name": name, "node_type": node_type, "parent_id": parent_id},
        headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _template(c, token, code):
    r = c.post(f"{BASE}/templates", json={
        "template_code": code, "template_name": f"{code} 模板",
        "field_schema": {"fields": [
            {"name": "plan_category_code", "label": "目录", "type": "text",
             "autoFill": "plan.category_code"},
            {"name": "note", "label": "说明", "type": "text"}]},
        "table_layout": {"rows": 3, "cols": 2},
        "visibility": "public", "publish": True,
        "project_type": "住宅", "document_type": "施工记录"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    detail = c.get(f"{BASE}/templates/{r.json()['id']}", headers=_auth(token)).json()
    return r.json()["id"], detail["versions"][0]["id"]


def _scenario(c, suffix=""):
    """两个必做目录 × 两个部位 = 4 个计划项；返回核心上下文。"""
    _register(c, f"p5_admin{suffix}")
    token = _login(c, f"p5_admin{suffix}")
    pid = _project(c, token, f"P5-P{suffix or 1}")

    r = c.post(f"{BASE}/standards", json={
        "code": f"GB 50300-2013{suffix}", "name": "验收标准",
        "category": "national", "region_code": "610000",
        "professional": "房屋建筑"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    std_id = r.json()["id"]
    r = c.post(f"{BASE}/standard-sets", json={
        "code": f"SS-P5{suffix}", "name": "P5 标准包", "region_code": "610000",
        "members": [{"standard_code": f"GB 50300-2013{suffix}"}]}, headers=_auth(token))
    set_id = r.json()["id"]
    client_post = c.post(f"{BASE}/standard-sets/{set_id}:publish", headers=_auth(token))
    assert client_post.status_code == 200, client_post.text

    r = c.post(f"{BASE}/catalogs", json={
        "code": f"CT-P5{suffix}", "name": "P5 目录", "region_code": "610000",
        "professional_category": "房屋建筑", "standard_id": std_id,
        "items": [
            {"code": "C1", "name": "混凝土浇筑记录", "required_qty": 1,
             "default_template_code": f"TPL-P5{suffix}"},
            {"code": "C2", "name": "钢筋隐蔽验收记录", "required_qty": 1,
             "default_template_code": f"TPL-P5{suffix}"}]}, headers=_auth(token))
    assert r.status_code == 201, r.text
    cat_id = r.json()["id"]
    assert c.post(f"{BASE}/catalogs/{cat_id}/publish", headers=_auth(token)).status_code == 200

    assert c.put(f"{BASE}/projects/{pid}/standard-binding",
                 json={"standard_set_id": set_id}, headers=_auth(token)).status_code == 200
    assert c.post(f"{BASE}/projects/{pid}/catalog/apply",
                  json={"catalog_id": cat_id}, headers=_auth(token)).status_code == 200

    unit = _node(c, token, pid, "1#楼", "unit")
    floor = _node(c, token, pid, "一层", "floor", parent_id=unit)

    r = c.post(f"{BASE}/projects/{pid}/plans:generate",
               json={"code": "PLAN", "mode": "commit", "scope": {}}, headers=_auth(token))
    assert r.status_code == 200, r.text
    plan_id = r.json()["plan_id"]
    items = c.get(f"{BASE}/plans/{plan_id}/items", headers=_auth(token)).json()
    assert len(items) == 4, items

    tpl_id, ver_id = _template(c, token, f"TPL-P5{suffix}")
    return {"token": token, "pid": pid, "plan_id": plan_id, "items": items,
            "ver_id": ver_id, "unit": unit, "floor": floor, "tpl_id": tpl_id}


def _approved_doc(c, ctx, item_id):
    """由计划项生成资料 → 完成 → 单步自检审核通过 → 返回资料 id。"""
    r = c.post(f"{BASE}/plans/{ctx['plan_id']}/items/{item_id}:create-document",
               json={"template_version_id": ctx["ver_id"]},
               headers=_auth(ctx["token"]))
    assert r.status_code == 201, r.text
    doc_id = r.json()["document_id"]
    assert c.patch(f"{BASE}/documents/{doc_id}", json={"status": "completed"},
                   headers=_auth(ctx["token"])).status_code == 200
    r = c.post(f"{BASE}/documents/{doc_id}:submit",
               json={"steps": [{"role": "self_check"}]}, headers=_auth(ctx["token"]))
    assert r.status_code == 200, r.text
    task = r.json()["tasks"][0]
    r = c.post(f"{BASE}/approval-tasks/{task['id']}:decide",
               json={"decision": "approved", "comment": "自检通过"},
               headers=_auth(ctx["token"]))
    assert r.status_code == 200, r.text
    detail = c.get(f"{BASE}/documents/{doc_id}", headers=_auth(ctx["token"])).json()
    assert detail["document"]["status"] == "approved"
    return doc_id


# ------------------------------------------------------------------ 台账
def test_ledger_summary_matrix_and_filters(client):
    ctx = _scenario(client)
    r = client.get(f"{BASE}/projects/{ctx['pid']}/ledger", headers=_auth(ctx["token"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["total"] == 4
    assert body["summary"]["done"] == 0
    assert body["summary"]["completion_rate"] == 0
    assert body["summary"]["plan_id"] == ctx["plan_id"]
    assert len(body["rows"]) == 4
    matrix = body["matrix"]
    assert len(matrix["locations"]) == 2
    assert {c["code"] for c in matrix["categories"]} == {"C1", "C2"}
    assert matrix["categories"][0]["total"] == 2

    # 审核通过一份 → 完成率 25%
    _approved_doc(client, ctx, ctx["items"][0]["id"])
    body = client.get(f"{BASE}/projects/{ctx['pid']}/ledger",
                      headers=_auth(ctx["token"])).json()
    assert body["summary"]["done"] == 1
    assert body["summary"]["completion_rate"] == 0.25
    assert body["summary"]["by_status"]["approved"] == 1

    # 过滤
    r = client.get(f"{BASE}/projects/{ctx['pid']}/ledger",
                   params={"category_code": "C2", "status": "pending"},
                   headers=_auth(ctx["token"]))
    assert len(r.json()["rows"]) == 2


def test_ledger_missing_list_and_csv(client):
    ctx = _scenario(client, "b")
    missing = client.get(f"{BASE}/projects/{ctx['pid']}/ledger/missing",
                         headers=_auth(ctx["token"])).json()
    assert missing["total"] == 4

    r = client.get(f"{BASE}/projects/{ctx['pid']}/ledger/missing.csv",
                   headers=_auth(ctx["token"]))
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    assert "attachment" in r.headers["content-disposition"]
    text = r.text
    assert text.startswith("\ufeff")
    assert "目录编码" in text and "C1" in text

    _approved_doc(client, ctx, ctx["items"][0]["id"])
    missing = client.get(f"{BASE}/projects/{ctx['pid']}/ledger/missing",
                         headers=_auth(ctx["token"])).json()
    assert missing["total"] == 3


# ------------------------------------------------------------------ 组卷
def test_volume_crud_and_approval_guard(client):
    ctx = _scenario(client, "c")
    token, pid = ctx["token"], ctx["pid"]

    r = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                    json={"title": "施工资料卷一", "category": "construction"},
                    headers=_auth(token))
    assert r.status_code == 201, r.text
    vol = r.json()
    assert vol["volume_no"] == "VOL-001" and vol["status"] == "draft"

    r = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                    json={"volume_no": "VOL-001", "title": "重复"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "ARCHIVE_VOLUME_EXISTS"

    r = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                    json={"title": "非法类别", "category": "unknown"}, headers=_auth(token))
    assert r.status_code == 422 and _err(r) == "VALIDATION_ERROR"

    # 未通过审核的资料不能进卷
    r = client.post(f"{BASE}/plans/{ctx['plan_id']}/items/{ctx['items'][0]['id']}:create-document",
                    json={"template_version_id": ctx["ver_id"]}, headers=_auth(token))
    draft_doc = r.json()["document_id"]
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                    json={"document_id": draft_doc, "archive_code": "JZ-001"},
                    headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "DOCUMENT_NOT_APPROVED_FOR_ARCHIVE"

    # 通过后进卷，版本被固化
    approved = _approved_doc(client, ctx, ctx["items"][1]["id"])
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                    json={"document_id": approved, "archive_code": "JZ-001"},
                    headers=_auth(token))
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["order_no"] == 1
    assert item["archive_code"] == "JZ-001"
    assert item["version_snapshot"] == 2
    assert item["document_version_id"]

    # 档号项目内唯一
    other = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                        json={"title": "卷二"}, headers=_auth(token)).json()
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{other['id']}/items",
                    json={"document_id": approved, "archive_code": "JZ-001"},
                    headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "ARCHIVE_CODE_EXISTS"

    # 卷内顺序
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}:reorder",
                    json={"item_ids": []}, headers=_auth(token))
    assert r.status_code == 400 and _err(r) == "INVALID_ITEM_ORDER"


def test_lock_handover_and_readonly(client):
    ctx = _scenario(client, "d")
    token, pid = ctx["token"], ctx["pid"]
    vol = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                      json={"title": "竣工卷"}, headers=_auth(token)).json()

    # 空卷不能锁定
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}:lock",
                    headers=_auth(token))
    assert r.status_code == 422 and _err(r) == "EMPTY_VOLUME"

    doc = _approved_doc(client, ctx, ctx["items"][0]["id"])
    assert client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                       json={"document_id": doc}, headers=_auth(token)).status_code == 201

    # 未锁定不能移交
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}:handover",
                    json={"handover_to": "城建档案馆"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "VOLUME_NOT_LOCKED"

    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}:lock",
                    headers=_auth(token))
    assert r.status_code == 200 and r.json()["status"] == "locked"

    # 锁定后不能加卷内资料
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                    json={"document_id": doc}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "VOLUME_LOCKED"

    r = client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}:handover",
                    json={"handover_to": "城建档案馆", "handover_evidence": {"receipt": "R-1"}},
                    headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "handed_over"
    assert r.json()["handover_to"] == "城建档案馆"

    # 移交后只读
    r = client.patch(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}",
                     json={"title": "改名"}, headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "VOLUME_HANDED_OVER"
    r = client.delete(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}",
                      headers=_auth(token))
    assert r.status_code == 409 and _err(r) == "VOLUME_HANDED_OVER"


def test_export_package_contains_index(client):
    ctx = _scenario(client, "e")
    token, pid = ctx["token"], ctx["pid"]
    vol = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                      json={"title": "交付卷"}, headers=_auth(token)).json()
    doc = _approved_doc(client, ctx, ctx["items"][0]["id"])
    client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                json={"document_id": doc, "archive_code": "JG-001"}, headers=_auth(token))

    r = client.get(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/export",
                   headers=_auth(token))
    assert r.status_code == 200
    assert "zip" in r.headers["content-type"]
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(zf.namelist())
    assert {"manifest.json", "volume-index.csv"} <= names
    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert manifest["volume"]["volume_no"] == vol["volume_no"]
    assert manifest["items"][0]["archive_code"] == "JG-001"
    index = zf.read("volume-index.csv").decode("utf-8-sig")
    assert "JG-001" in index


def test_archive_summary_and_permissions(client):
    ctx = _scenario(client, "f")
    token, pid = ctx["token"], ctx["pid"]
    vol = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                      json={"title": "权限卷"}, headers=_auth(token)).json()
    doc = _approved_doc(client, ctx, ctx["items"][0]["id"])
    client.post(f"{BASE}/projects/{pid}/archive-volumes/{vol['id']}/items",
                json={"document_id": doc}, headers=_auth(token))

    summary = client.get(f"{BASE}/projects/{pid}/archive-summary",
                         headers=_auth(token)).json()
    assert summary["volumes"] == 1 and summary["items"] == 1
    assert summary["by_status"]["draft"] == 1

    _register(client, "p5_stranger")
    stranger = _login(client, "p5_stranger")
    assert client.get(f"{BASE}/projects/{pid}/ledger", headers=_auth(stranger)).status_code == 403
    assert client.get(f"{BASE}/projects/{pid}/archive-volumes",
                      headers=_auth(stranger)).status_code == 403
    r = client.post(f"{BASE}/projects/{pid}/archive-volumes",
                    json={"title": "越权"}, headers=_auth(stranger))
    assert r.status_code == 403


# ------------------------------------------------------------------ 归档目录对照

CATALOG_ITEMS = [
    {"catalog_code": "JGJT185-2009", "catalog_version": "2009", "item_no": 1,
     "category_code": "C1", "name": "混凝土浇筑记录", "source": "施工单位",
     "construction_state": "archive", "supervision_state": "archive",
     "owner_state": "archive", "archive_state": "archive"},
    {"catalog_code": "JGJT185-2009", "catalog_version": "2009", "item_no": 2,
     "category_code": "C2", "name": "钢筋隐蔽验收记录", "source": "施工单位",
     "construction_state": "archive", "supervision_state": "archive",
     "owner_state": "archive", "archive_state": "archive"},
    {"catalog_code": "JGJT185-2009", "catalog_version": "2009", "item_no": 3,
     "category_code": "C3", "name": "施工日志", "source": "施工单位",
     "construction_state": "process", "supervision_state": "none",
     "owner_state": "none", "archive_state": "process"},
]


def _catalog_link_scenario(c):
    # _scenario 注册的第一个用户即 system_admin，直接用它导入目录参考数据
    ctx = _scenario(c, "L")
    admin = ctx["token"]
    r = c.post(f"{BASE}/archive-catalog/import",
               json={"items": CATALOG_ITEMS, "dry_run": False, "overwrite": True},
               headers=_auth(admin))
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 3, r.text
    rows = c.get(f"{BASE}/archive-catalog/items",
                 params={"catalog_code": "JGJT185-2009",
                         "catalog_version": "2009"},
                 headers=_auth(admin)).json()
    by_no = {row["item_no"]: row for row in rows}
    ctx["admin"] = admin
    ctx["catalog"] = by_no
    return ctx


def _new_volume(c, ctx, no="VOL-1"):
    r = c.post(f"{BASE}/projects/{ctx['pid']}/archive-volumes",
               json={"volume_no": no, "title": "施工资料", "category": "construction"},
               headers=_auth(ctx["token"]))
    assert r.status_code in (200, 201), r.text
    return r.json()


def _add_link(c, ctx, vol_id, doc_id, code, catalog_item_id=""):
    body = {"document_id": doc_id, "archive_code": code}
    if catalog_item_id:
        body["catalog_item_id"] = catalog_item_id
    return c.post(f"{BASE}/projects/{ctx['pid']}/archive-volumes/{vol_id}/items",
                  json=body, headers=_auth(ctx["token"]))


def test_catalog_coverage_counts_archived_items_only(client):
    ctx = _catalog_link_scenario(client)
    doc_id = _approved_doc(client, ctx, ctx["items"][0]["id"])
    vol = _new_volume(client, ctx)

    r = _add_link(client, ctx, vol["id"], doc_id, "A-001", ctx["catalog"][1]["id"])
    assert r.status_code in (200, 201), r.text
    assert r.json()["catalog_item_id"] == ctx["catalog"][1]["id"]

    cov = client.get(f"{BASE}/projects/{ctx['pid']}/archive-catalog-coverage",
                     params={"catalog_code": "JGJT185-2009",
                             "catalog_version": "2009"},
                     headers=_auth(ctx["token"])).json()
    # 第 3 条是 ○ 过程保存，不参与缺项统计
    assert cov["total"] == 2, cov
    assert cov["covered"] == 1, cov
    assert cov["missing"] == 1, cov

    by_no = {item["item_no"]: item for item in cov["items"]}
    assert by_no[1]["volume_id"] == vol["id"]
    assert by_no[1]["archive_code"] == "A-001"
    assert by_no[2]["volume_id"] is None
    assert by_no[2]["archive_code"] is None


def test_catalog_coverage_counts_once_across_volumes(client):
    ctx = _catalog_link_scenario(client)
    doc1 = _approved_doc(client, ctx, ctx["items"][0]["id"])
    doc2 = _approved_doc(client, ctx, ctx["items"][1]["id"])
    vol1 = _new_volume(client, ctx, "VOL-1")
    vol2 = _new_volume(client, ctx, "VOL-2")
    cid = ctx["catalog"][1]["id"]

    # 档号在项目内唯一，所以两卷用不同档号，但挂同一个目录条目
    assert _add_link(client, ctx, vol1["id"], doc1, "A-001", cid).status_code in (200, 201)
    assert _add_link(client, ctx, vol2["id"], doc2, "A-002", cid).status_code in (200, 201)

    cov = client.get(f"{BASE}/projects/{ctx['pid']}/archive-catalog-coverage",
                     params={"catalog_code": "JGJT185-2009",
                             "catalog_version": "2009"},
                     headers=_auth(ctx["token"])).json()
    # 同一目录条目进了两卷，只算覆盖一次，不能虚增
    assert cov["covered"] == 1, cov
    assert cov["missing"] == 1, cov


def test_catalog_link_rejects_unknown_item(client):
    ctx = _catalog_link_scenario(client)
    doc_id = _approved_doc(client, ctx, ctx["items"][0]["id"])
    vol = _new_volume(client, ctx)

    r = _add_link(client, ctx, vol["id"], doc_id, "A-001", "no-such-catalog-item")
    assert r.status_code == 404, r.text
    assert _err(r) == "CATALOG_ITEM_NOT_FOUND"
