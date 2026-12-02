"""v1.3 模板审核会签状态机、内容冻结与越权测试。"""
from fastapi.testclient import TestClient

from app.main import app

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


def _payload(code, publish=False, visibility="private"):
    return {
        "template_code": code, "template_name": f"{code} 审核模板",
        "field_schema": {"fields": [{"name": "a", "label": "A", "type": "text"}]},
        "table_layout": {"rows": 3, "cols": 3, "headerRows": 1},
        "visibility": visibility, "publish": publish,
    }


def _new_version_payload():
    return {
        "field_schema": {"fields": [{"name": "a", "label": "A", "type": "text"},
                                    {"name": "b", "label": "B", "type": "number"}]},
        "table_layout": {"rows": 4, "cols": 4, "headerRows": 1},
        "publish": False,
    }


def _setup(c):
    _register(c, "rev_admin")
    admin = _login(c, "rev_admin")
    _register(c, "rev_author")
    author = _login(c, "rev_author")
    _register(c, "rev_r1")
    r1 = _login(c, "rev_r1")
    _register(c, "rev_r2")
    r2 = _login(c, "rev_r2")
    ids = {}
    for name, token in (("author", author), ("r1", r1), ("r2", r2)):
        r = c.get(f"{BASE}/auth/me", headers=_auth(token))
        ids[name] = r.json()["id"]
    r = c.post(f"{BASE}/templates", json=_payload("REV-001"), headers=_auth(author))
    assert r.status_code == 201, r.text
    tpl = r.json()
    detail = c.get(f"{BASE}/templates/{tpl['id']}", headers=_auth(author)).json()
    ver = detail["versions"][0]
    return admin, author, r1, r2, ids, tpl, ver


def test_parallel_review_approval_publish_and_content_freeze():
    with TestClient(app) as c:
        admin, author, r1, r2, ids, tpl, ver = _setup(c)
        tid = tpl["id"]

        # 未审批不能发布（普通作者）。
        r = c.post(f"{BASE}/templates/{tid}/publish", params={"version_id": ver["id"]},
                   headers=_auth(author))
        assert r.status_code == 409 and r.json()["error"]["code"] == "REVIEW_REQUIRED"

        # 普通作者不能指定自己为审核人。
        r = c.post(f"{BASE}/templates/{tid}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["author"]],
            "mode": "single"}, headers=_auth(author))
        assert r.status_code == 422 and r.json()["error"]["code"] == "SELF_REVIEW_FORBIDDEN"

        r = c.post(f"{BASE}/templates/{tid}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"], ids["r2"]],
            "mode": "parallel", "required_approvals": 2}, headers=_auth(author))
        assert r.status_code == 201, r.text
        review = r.json()
        assert review["state"] == "submitted" and len(review["steps"]) == 2

        # 重复提交被拒绝。
        r = c.post(f"{BASE}/templates/{tid}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"]]}, headers=_auth(author))
        assert r.status_code == 409

        # 待办可见。
        tasks = c.get(f"{BASE}/reviews/tasks", headers=_auth(r1)).json()
        assert any(t["review_id"] == review["id"] for t in tasks)

        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "内容符合要求"}, headers=_auth(r1))
        assert r.status_code == 200 and r.json()["state"] == "reviewing", r.text
        # 重复审批被拒绝。
        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "重复"}, headers=_auth(r1))
        assert r.status_code == 409 and r.json()["error"]["code"] == "REVIEW_STEP_DECIDED"
        # 非审核人不能操作。
        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve"}, headers=_auth(author))
        assert r.status_code == 403

        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "同意发布"}, headers=_auth(r2))
        assert r.status_code == 200 and r.json()["state"] == "approved", r.text

        # 审批绑定版本/内容快照后允许作者发布。
        r = c.post(f"{BASE}/templates/{tid}/publish", params={"version_id": ver["id"]},
                   headers=_auth(author))
        assert r.status_code == 200 and r.json()["status"] == "published", r.text

        # 审批历史完整，意见可追溯。
        history = c.get(f"{BASE}/templates/{tid}/reviews", headers=_auth(author)).json()
        assert history[0]["state"] == "approved"
        actions = [item["action"] for item in history[0]["comments"]]
        assert "submit" in actions and "approve" in actions


def test_content_change_invalidates_approval_and_blocks_publish():
    with TestClient(app) as c:
        admin, author, r1, r2, ids, tpl, ver = _setup(c)
        tid = tpl["id"]
        review = c.post(f"{BASE}/templates/{tid}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"]],
            "mode": "single"}, headers=_auth(author)).json()
        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "ok"}, headers=_auth(r1))
        assert r.status_code == 200 and r.json()["state"] == "approved"

        # 新版本使旧审批失效。
        r = c.post(f"{BASE}/templates/{tid}/versions", json=_new_version_payload(),
                   headers=_auth(author))
        assert r.status_code == 201, r.text
        new_ver = r.json()
        history = c.get(f"{BASE}/templates/{tid}/reviews", headers=_auth(author)).json()
        # v1.3：已批准的审核是不可篡改的审计历史，不因新版本创建而被改写为
        # cancelled；旧审批通过模板指针清空而失效（见下方发布断言）。
        assert history[0]["state"] == "approved"

        r = c.post(f"{BASE}/templates/{tid}/publish", params={"version_id": new_ver["id"]},
                   headers=_auth(author))
        assert r.status_code == 409 and r.json()["error"]["code"] == "REVIEW_REQUIRED"

        # 旧版本也不能复用已失效审批。
        r = c.post(f"{BASE}/templates/{tid}/publish", params={"version_id": ver["id"]},
                   headers=_auth(author))
        assert r.status_code == 409


def test_sequential_order_return_reject_and_timeout():
    with TestClient(app) as c:
        admin, author, r1, r2, ids, tpl, ver = _setup(c)
        tid = tpl["id"]
        review = c.post(f"{BASE}/templates/{tid}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"], ids["r2"]],
            "mode": "sequential"}, headers=_auth(author)).json()
        # 顺序审批：第二人不能先于第一人。
        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "越序"}, headers=_auth(r2))
        assert r.status_code == 409 and r.json()["error"]["code"] == "REVIEW_ORDER_VIOLATION"

        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "return", "comment": "请补充标准依据"}, headers=_auth(r1))
        assert r.status_code == 200 and r.json()["state"] == "returned", r.text
        detail = c.get(f"{BASE}/templates/{tid}", headers=_auth(author)).json()
        assert detail["template"]["status"] == "draft"

        # 重新提交后拒绝。
        review2 = c.post(f"{BASE}/templates/{tid}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"]],
            "mode": "single"}, headers=_auth(author)).json()
        r = c.post(f"{BASE}/reviews/{review2['id']}/decision", json={
            "action": "reject", "comment": "不符合标准"}, headers=_auth(r1))
        assert r.status_code == 200 and r.json()["state"] == "rejected"


def test_admin_force_self_approval_is_audited_and_ordinary_author_cannot():
    with TestClient(app) as c:
        admin, author, r1, r2, ids, tpl, ver = _setup(c)
        # 管理员创建公开模板并自审：必须显式 force，且审计记录授权。
        r = c.post(f"{BASE}/templates", json=_payload(
            "REV-ADMIN", publish=False, visibility="public"), headers=_auth(admin))
        assert r.status_code == 201, r.text
        admin_tpl = r.json()
        admin_id = c.get(f"{BASE}/auth/me", headers=_auth(admin)).json()["id"]
        detail = c.get(f"{BASE}/templates/{admin_tpl['id']}", headers=_auth(admin)).json()
        av = detail["versions"][0]
        review = c.post(f"{BASE}/templates/{admin_tpl['id']}/reviews", json={
            "version_id": av["id"], "reviewer_ids": [admin_id],
            "mode": "single"}, headers=_auth(admin)).json()
        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "自审"}, headers=_auth(admin))
        assert r.status_code == 403 and r.json()["error"]["code"] == "SELF_APPROVAL_FORBIDDEN"
        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "管理员强制自审", "force": True},
            headers=_auth(admin))
        assert r.status_code == 200 and r.json()["state"] == "approved"

        from sqlalchemy import select
        from app.core.database import SessionLocal
        from app.models.audit import AuditLog
        with SessionLocal() as session:
            rows = session.execute(select(AuditLog).where(
                AuditLog.action == "template.review_approve")).scalars().all()
        assert any((r.summary or {}).get("forced") for r in rows)


def test_cross_user_cannot_view_or_decide_foreign_review():
    with TestClient(app) as c:
        admin, author, r1, r2, ids, tpl, ver = _setup(c)
        _register(c, "rev_outsider")
        outsider = _login(c, "rev_outsider")
        review = c.post(f"{BASE}/templates/{tpl['id']}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"]],
            "mode": "single"}, headers=_auth(author)).json()
        assert c.get(f"{BASE}/reviews/{review['id']}", headers=_auth(outsider)).status_code == 403
        r = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve"}, headers=_auth(outsider))
        assert r.status_code == 403


def test_approved_hash_stable_across_publish_deprecate_republish():
    """回归 P0-6：发布写入 metadata_snapshot 后，approved_content_hash 不得失效。"""
    with TestClient(app) as c:
        admin, author, r1, r2, ids, tpl, ver = _setup(c)
        tid = tpl["id"]
        review = c.post(f"{BASE}/templates/{tid}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"]],
            "mode": "single"}, headers=_auth(author)).json()
        assert c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "ok"}, headers=_auth(r1)).status_code == 200

        r = c.post(f"{BASE}/templates/{tid}/publish", params={"version_id": ver["id"]},
                   headers=_auth(author))
        assert r.status_code == 200 and r.json()["status"] == "published", r.text

        r = c.patch(f"{BASE}/templates/{tid}/status",
                    json={"status": "deprecated", "reason": "标准更新"},
                    headers=_auth(admin))
        assert r.status_code == 200 and r.json()["status"] == "deprecated", r.text
        # 废止后重新启用同一已审批内容，不得因发布期元数据快照而永久 409。
        r = c.patch(f"{BASE}/templates/{tid}/status",
                    json={"status": "published", "reason": "恢复"}, headers=_auth(admin))
        assert r.status_code == 200 and r.json()["status"] == "published", r.text


def test_parallel_quorum_skips_remaining_steps_and_expire_keeps_approved():
    """P1-10/P0-3：会签达标后剩余步骤 skipped；超时扫描不得覆盖已批准状态。"""
    from datetime import timedelta

    from app.core.base import utcnow
    from app.core.database import SessionLocal
    from app.models.review import TemplateReview

    with TestClient(app) as c:
        admin, author, r1, r2, ids, tpl, ver = _setup(c)
        _register(c, "rev_r3")
        r3 = _login(c, "rev_r3")
        r3_id = c.get(f"{BASE}/auth/me", headers=_auth(r3)).json()["id"]

        review = c.post(f"{BASE}/templates/{tpl['id']}/reviews", json={
            "version_id": ver["id"], "reviewer_ids": [ids["r1"], ids["r2"], r3_id],
            "mode": "parallel", "required_approvals": 2}, headers=_auth(author)).json()
        assert c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "一票"}, headers=_auth(r1)).status_code == 200
        res = c.post(f"{BASE}/reviews/{review['id']}/decision", json={
            "action": "approve", "comment": "二票"}, headers=_auth(r2))
        assert res.status_code == 200 and res.json()["state"] == "approved", res.text
        steps = {s["reviewer_id"]: s["status"] for s in res.json()["steps"]}
        assert steps[r3_id] == "skipped"

        # 已批准后撤回属于非法状态转换，必须拒绝且不改变状态。
        res = c.post(f"{BASE}/reviews/{review['id']}/withdraw", json={"reason": "晚了"},
                     headers=_auth(author))
        assert res.status_code == 409 and res.json()["error"]["code"] in {
            "REVIEW_NOT_ACTIVE", "INVALID_REVIEW_TRANSITION"}

        # 人为把截止时间改到过去，超时扫描必须复查状态并跳过已批准记录。
        with SessionLocal() as session:
            row = session.get(TemplateReview, review["id"])
            row.due_at = utcnow() - timedelta(hours=1)
            session.commit()
        res = c.post(f"{BASE}/reviews/expire-overdue", headers=_auth(admin))
        assert res.status_code == 200 and res.json()["expired"] == 0, res.text
        detail = c.get(f"{BASE}/reviews/{review['id']}", headers=_auth(author))
        assert detail.json()["state"] == "approved"
