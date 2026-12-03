"""v2.0 P7 归档目录：逐行报告、dry-run、冲突、符号归一与 CSV 读取。"""
import csv
import os
import sys

BASE = "/api/v1"
SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "scripts")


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
    _register(c, "catalog_admin")
    return _login(c, "catalog_admin")


def _row(**kw):
    body = {
        "catalog_code": "JGJ/T 185-2009",
        "catalog_version": "2009",
        "item_no": 1,
        "page_no": 22,
        "category_code": "B5",
        "category_name": "合同管理资料",
        "group_title": "",
        "name": "工程延期审批表（表B.5.1）",
        "source": "监理单位",
        "construction_state": "archive",
        "supervision_state": "archive",
        "owner_state": "archive",
        "archive_state": "archive",
        "note": "",
    }
    body.update(kw)
    return body


def _import(c, token, items, **fl):
    body = {"items": items}
    body.update(fl)
    return c.post(f"{BASE}/archive-catalog/import", json=body, headers=_auth(token))


def _items(c, token, **params):
    return c.get(f"{BASE}/archive-catalog/items", params=params, headers=_auth(token))


# ------------------------------------------------------------------ 导入语义
def test_import_report_and_idempotent(client):
    admin = _admin(client)
    rows = [_row(), _row(item_no=2, name="分包单位资质报审表*", construction_state="process")]
    r = _import(client, admin, rows)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 2 and body["rejected"] == 0 and body["dry_run"] is False
    assert [row["action"] for row in body["rows"]] == ["created", "created"]

    again = _import(client, admin, rows).json()
    assert again["skipped"] == 2 and again["created"] == 0

    listed = _items(client, admin, catalog_code="JGJ/T 185-2009")
    assert len(listed.json()) == 2
    assert listed.json()[0]["archive_state"] == "archive"
    assert listed.json()[1]["construction_state"] == "process"


def test_conflict_then_overwrite(client):
    admin = _admin(client)
    assert _import(client, admin, [_row()]).json()["created"] == 1

    changed = _row(name="工程延期审批表（修订名称）")
    conflict = _import(client, admin, [changed], overwrite=False).json()
    assert conflict["conflict"] == 1 and conflict["updated"] == 0
    assert "CATALOG_CONFLICT" in conflict["rows"][0]["reason"]
    assert _items(client, admin).json()[0]["name"] == "工程延期审批表（表B.5.1）"

    updated = _import(client, admin, [changed], overwrite=True).json()
    assert updated["updated"] == 1
    assert _items(client, admin).json()[0]["name"] == "工程延期审批表（修订名称）"


def test_dry_run_writes_nothing(client):
    admin = _admin(client)
    preview = _import(client, admin, [_row()], dry_run=True).json()
    assert preview["dry_run"] is True and preview["created"] == 1
    assert "预演" in preview["note"]
    assert _items(client, admin).json() == []


def test_rejected_rows_do_not_abort_batch(client):
    admin = _admin(client)
    resp = _import(client, admin, [
        _row(item_no=1),
        _row(item_no=2, name=""),
        _row(item_no=0),
        _row(item_no=1, name="重复编号"),
        _row(item_no=3, archive_state="随便写"),
    ])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 1
    assert body["rejected"] == 4
    reasons = [row["reason"] for row in body["rows"] if row["action"] == "rejected"]
    assert any("CATALOG_INCOMPLETE" in r for r in reasons)
    assert any("CATALOG_INVALID_ITEM_NO" in r for r in reasons)
    assert any("DUPLICATE_IN_PAYLOAD" in r for r in reasons)
    assert any("CATALOG_INVALID_STATE" in r for r in reasons)
    assert len(_items(client, admin).json()) == 1


def test_symbol_values_are_normalized(client):
    admin = _admin(client)
    body = _import(client, admin, [
        _row(item_no=10, construction_state="●", supervision_state="○",
             owner_state="", archive_state="?"),
    ]).json()
    assert body["created"] == 1
    item = _items(client, admin).json()[0]
    assert (item["construction_state"], item["supervision_state"],
            item["owner_state"], item["archive_state"]) == (
        "archive", "process", "none", "unknown")


def test_catalog_summary(client):
    admin = _admin(client)
    _import(client, admin, [
        _row(item_no=1, archive_state="archive"),
        _row(item_no=2, archive_state="unknown"),
        _row(item_no=3, archive_state="process"),
    ])
    summary = client.get(f"{BASE}/archive-catalog", headers=_auth(admin)).json()
    assert len(summary) == 1
    assert summary[0]["total"] == 3
    assert summary[0]["archived"] == 1
    assert summary[0]["unknown"] == 1


def test_non_admin_forbidden(client):
    _admin(client)
    _register(client, "catalog_normal")
    normal = _login(client, "catalog_normal")
    r = _import(client, normal, [_row()])
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ADMIN_REQUIRED"
    # 读取不受限
    assert _items(client, normal).status_code == 200


# ------------------------------------------------------------------ CSV 读取
def test_csv_reader_maps_symbols_and_sections(tmp_path):
    sys.path.insert(0, SCRIPTS)
    try:
        import import_archive_catalog as pipe
    finally:
        sys.path.remove(SCRIPTS)

    good = tmp_path / "catalog.csv"
    with open(good, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["序号", "页码", "类别代码", "类别名称", "工程资料名称",
                         "资料来源", "施工单位", "监理单位", "建设单位", "城建档案馆", "备注"])
        writer.writerow([1, 22, "B5", "合同管理资料", "工程延期审批表（表B.5.1）",
                         "监理单位", "●", "●", "●", "●", ""])
        writer.writerow([2, 30, "C6", "施工试验记录及检测报告", "灌水试验记录*",
                         "施工单位", "○", "○", "●", "",
                         "SECTION 给排水及采暖工程 在第4行前"])
        writer.writerow([3, 30, "C6", "施工试验记录及检测报告", "电气接地装置平面示意图表",
                         "施工单位", "●", "○", "●", "●", ""])
        writer.writerow([4, 30, "C6", "施工试验记录及检测报告", "", "", "", "", "", "", ""])

    rows, errors = pipe.read_csv(str(good))
    assert errors == []
    assert len(rows) == 3
    assert rows[0]["_line"] == 2 and rows[0]["archive_state"] == "●"
    assert rows[1]["group_title"] == "给排水及采暖工程"
    # SECTION 作用于后续行
    assert rows[2]["group_title"] == "给排水及采暖工程"

    bad = tmp_path / "bad.csv"
    bad.write_text("序号,错误列\n1,x\n", encoding="utf-8")
    rows, errors = pipe.read_csv(str(bad))
    assert rows == []
    assert any("缺少必需列" in e for e in errors)

    missing, errors = pipe.read_csv(str(tmp_path / "nope.csv"))
    assert missing == [] and errors
