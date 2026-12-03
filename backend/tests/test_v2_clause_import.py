"""v2.0 条文库导入管道：逐行报告、dry-run、strict、conflict/overwrite 与 CSV 读取。"""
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
    _register(c, "clause_admin")
    return _login(c, "clause_admin")


def _row(**kw):
    body = {
        "code": "GB 50300-2013",
        "clause_no": "5.0.1",
        "title": "检验批质量验收",
        "content": "检验批质量验收合格应符合下列规定：主控项目应全部合格。",
        "source_document": "GB 50300-2013 建筑工程施工质量验收统一标准",
        "source_url": "",
        "version": "2013",
    }
    body.update(kw)
    return body


def _import(c, token, rows, **fl):
    body = {"clauses": rows}
    body.update(fl)
    return c.post(f"{BASE}/ai/clauses/import", json=body, headers=_auth(token))


# ------------------------------------------------------------------ 导入语义
def test_import_report_and_idempotent(client):
    admin = _admin(client)
    r = _import(client, admin, [_row(), _row(clause_no="5.0.2", content="第二条示例内容。")])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 2 and body["rejected"] == 0
    assert body["dry_run"] is False
    assert [row["action"] for row in body["rows"]] == ["created", "created"]
    assert body["rows"][0]["index"] == 1 and body["rows"][1]["clause_no"] == "5.0.2"

    again = _import(client, admin, [_row(), _row(clause_no="5.0.2", content="第二条示例内容。")])
    assert again.json()["skipped"] == 2
    assert again.json()["created"] == 0

    listed = client.get(f"{BASE}/ai/clauses", params={"code": "GB 50300-2013"},
                        headers=_auth(admin))
    assert len(listed.json()) == 2


def test_conflict_then_overwrite(client):
    admin = _admin(client)
    assert _import(client, admin, [_row()]).json()["created"] == 1

    changed = _row(content="检验批质量验收合格应符合下列规定：主控项目应全部合格（修订表述）。")
    conflict = _import(client, admin, [changed], overwrite=False).json()
    assert conflict["conflict"] == 1 and conflict["updated"] == 0
    assert "CLAUSE_VERSION_CONFLICT" in conflict["rows"][0]["reason"]

    listed = client.get(f"{BASE}/ai/clauses", headers=_auth(admin)).json()
    assert "修订表述" not in listed[0]["content"]

    updated = _import(client, admin, [changed], overwrite=True).json()
    assert updated["updated"] == 1
    listed = client.get(f"{BASE}/ai/clauses", headers=_auth(admin)).json()
    assert "修订表述" in listed[0]["content"]


def test_dry_run_writes_nothing(client):
    admin = _admin(client)
    preview = _import(client, admin, [_row()], dry_run=True).json()
    assert preview["dry_run"] is True
    assert preview["created"] == 1
    assert preview["rows"][0]["action"] == "created"
    assert "预演" in preview["note"]
    assert client.get(f"{BASE}/ai/clauses", headers=_auth(admin)).json() == []

    # 预演不写审计：真实导入后才出现一次
    assert _import(client, admin, [_row()]).json()["created"] == 1


def test_rejected_rows_do_not_abort_batch(client):
    admin = _admin(client)
    resp = _import(client, admin, [
        _row(clause_no="6.0.1"),
        _row(clause_no="6.0.2", source_document=""),
        _row(clause_no="6.0.3", content=""),
        _row(clause_no="6.0.1", content="重复键"),
    ])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 1
    assert body["rejected"] == 3
    reasons = [row["reason"] for row in body["rows"] if row["action"] == "rejected"]
    assert any("CLAUSE_INCOMPLETE" in r and "source_document" in r for r in reasons)
    assert any("CLAUSE_INCOMPLETE" in r and "content" in r for r in reasons)
    assert any("DUPLICATE_IN_PAYLOAD" in r for r in reasons)
    listed = client.get(f"{BASE}/ai/clauses", headers=_auth(admin)).json()
    assert len(listed) == 1

    bad_date = _import(client, admin, [_row(clause_no="7.0.1", effective_date="2013/01/01")]).json()
    assert bad_date["rejected"] == 1
    assert "INVALID_EFFECTIVE_DATE" in bad_date["rows"][0]["reason"]


def test_strict_requires_registered_standard(client):
    admin = _admin(client)
    r = _import(client, admin, [_row()], strict=True)
    assert r.status_code == 200
    body = r.json()
    assert body["rejected"] == 1
    assert "STANDARD_NOT_REGISTERED" in body["rows"][0]["reason"]
    assert client.get(f"{BASE}/ai/clauses", headers=_auth(admin)).json() == []

    # 登记标准（未核实）
    std = client.post(f"{BASE}/standards", json={
        "code": "GB 50300-2013", "name": "建筑工程施工质量验收统一标准",
        "category": "national", "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程"}, headers=_auth(admin))
    assert std.status_code == 201, std.text
    assert std.json()["verification_state"] == "unverified"

    body = _import(client, admin, [_row()], strict=True).json()
    assert body["created"] == 1
    assert body["rows"][0]["warnings"] == [
        "STANDARD_UNVERIFIED: 标准尚未核实，条文不得作为合规依据"]


def test_non_admin_forbidden(client):
    _admin(client)
    _register(client, "clause_normal")
    normal = _login(client, "clause_normal")
    r = _import(client, normal, [_row()])
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ADMIN_REQUIRED"


# ------------------------------------------------------------------ CSV 读取
def test_csv_reader_skips_template_rows_and_reports_missing_columns(tmp_path):
    sys.path.insert(0, SCRIPTS)
    try:
        import import_standard_clauses as pipe
    finally:
        sys.path.remove(SCRIPTS)

    good = tmp_path / "clauses.csv"
    with open(good, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["code", "clause_no", "title", "content",
                         "source_document", "source_url", "version", "effective_date"])
        writer.writerow(["GB 50300-2013", "5.0.1", "标题", "正文", "来源文件", "", "2013", ""])
        writer.writerow(["__示例_请删除__", "", "", "占位", "", "", "", ""])
    rows, errors = pipe.read_csv(str(good))
    assert errors == []
    assert len(rows) == 1
    assert rows[0]["code"] == "GB 50300-2013" and rows[0]["_line"] == 2

    bad = tmp_path / "bad.csv"
    bad.write_text("code,content\nGB 50300-2013,正文\n", encoding="utf-8")
    rows, errors = pipe.read_csv(str(bad))
    assert rows == []
    assert any("缺少必需列" in e for e in errors)

    missing, errors = pipe.read_csv(str(tmp_path / "nope.csv"))
    assert missing == [] and errors
