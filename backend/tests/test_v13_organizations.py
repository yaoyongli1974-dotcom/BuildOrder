"""v1.3 组织/工程隔离、细粒度权限与配额基础测试。"""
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


def _uid(c, token):
    return c.get(f"{BASE}/auth/me", headers=_auth(token)).json()["id"]


def _org(c, admin, code):
    r = c.post(f"{BASE}/organizations", json={"name": f"{code} 企业", "code": code},
               headers=_auth(admin))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _add(c, admin, org_id, user_id, role="member", direct=True):
    r = c.post(f"{BASE}/organizations/{org_id}/members", json={
        "user_id": user_id, "role": role, "direct": direct}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    return r.json()


def test_org_membership_cross_org_isolation_and_idor():
    with TestClient(app) as c:
        _register(c, "org_admin")
        admin = _login(c, "org_admin")
        for name in ("org_u1", "org_u2", "org_outsider"):
            _register(c, name)
        u1, u2, outsider = (_login(c, n) for n in ("org_u1", "org_u2", "org_outsider"))
        org1, org2 = _org(c, admin, "ORG1"), _org(c, admin, "ORG2")
        _add(c, admin, org1, _uid(c, u1), "admin")
        _add(c, admin, org1, _uid(c, u2), "member")
        _add(c, admin, org2, _uid(c, outsider), "admin")

        # 组织成员列表只对本组织可见。
        assert c.get(f"{BASE}/organizations/{org1}/members", headers=_auth(u2)).status_code == 200
        assert c.get(f"{BASE}/organizations/{org1}/members", headers=_auth(outsider)).status_code == 403
        # 伪造组织 ID。
        assert c.get(f"{BASE}/organizations/not-exist/members", headers=_auth(u1)).status_code == 404

        # 组织管理员可创建组织工程；普通成员不可。
        r = c.post(f"{BASE}/projects", json={
            "name": "组织工程", "code": "ORG-P1", "organization_id": org1},
            headers=_auth(u1))
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        assert r.json()["organization_id"] == org1
        r = c.post(f"{BASE}/projects", json={
            "name": "越权工程", "code": "ORG-P2", "organization_id": org1},
            headers=_auth(u2))
        assert r.status_code == 403

        # 把组织外用户直接加为项目成员，也不能突破组织隔离。
        r = c.post(f"{BASE}/projects/{pid}/members", json={
            "user_id": _uid(c, outsider), "role": "owner"}, headers=_auth(u1))
        assert r.status_code == 201, r.text
        assert c.get(f"{BASE}/projects/{pid}", headers=_auth(outsider)).status_code == 403
        assert c.get(f"{BASE}/projects/{pid}/documents", headers=_auth(outsider)).status_code == 403

        # 本组织成员加入项目后可以访问。
        r = c.post(f"{BASE}/projects/{pid}/members", json={
            "user_id": _uid(c, u2), "role": "viewer"}, headers=_auth(u1))
        assert r.status_code == 201 and r.json()["role"] == "viewer"
        assert c.get(f"{BASE}/projects/{pid}", headers=_auth(u2)).status_code == 200

        # 非成员仍不能通过伪造工程 ID 读取。
        assert c.get(f"{BASE}/projects/{pid}/documents", headers=_auth(outsider)).status_code == 403


def test_org_invitation_accept_and_quota_enforcement():
    with TestClient(app) as c:
        _register(c, "quota_admin")
        admin = _login(c, "quota_admin")
        _register(c, "quota_owner")
        _register(c, "quota_invitee")
        owner, invitee = _login(c, "quota_owner"), _login(c, "quota_invitee")
        org = _org(c, admin, "QUOTA")
        _add(c, admin, org, _uid(c, owner), "admin")

        # 邀请 + 接受。
        invited = _add(c, admin, org, _uid(c, invitee), "viewer", direct=False)
        assert invited["status"] == "invited" and invited["invitation_token"]
        r = c.post(f"{BASE}/organizations/invitations/accept",
                   json={"token": invited["invitation_token"]}, headers=_auth(invitee))
        assert r.status_code == 200 and r.json()["status"] == "active"
        members = c.get(f"{BASE}/organizations/{org}/members", headers=_auth(owner)).json()
        assert any(m["user_id"] == _uid(c, invitee) and m["status"] == "active"
                   for m in members)

        # 配额：最多 1 个工程。
        r = c.put(f"{BASE}/organizations/{org}/quota", json={
            "max_projects": 1, "max_documents": 2, "max_users": 10}, headers=_auth(owner))
        assert r.status_code == 200, r.text
        assert c.post(f"{BASE}/projects", json={
            "name": "配额工程一", "code": "QUOTA-P1", "organization_id": org},
            headers=_auth(owner)).status_code == 201
        r = c.post(f"{BASE}/projects", json={
            "name": "配额工程二", "code": "QUOTA-P2", "organization_id": org},
            headers=_auth(owner))
        assert r.status_code == 402 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"

        snap = c.get(f"{BASE}/organizations/{org}/usage/snapshot", headers=_auth(owner)).json()
        assert snap["usage"]["projects"] == 1
        usage = c.get(f"{BASE}/organizations/{org}/usage", headers=_auth(owner)).json()
        assert any(item["metric"] == "project.create" for item in usage)


def test_fine_grained_export_permission_and_reviewer_role():
    with TestClient(app) as c:
        _register(c, "perm_admin")
        admin = _login(c, "perm_admin")
        _register(c, "perm_owner")
        _register(c, "perm_viewer")
        owner, viewer = _login(c, "perm_owner"), _login(c, "perm_viewer")
        org = _org(c, admin, "PERM")
        _add(c, admin, org, _uid(c, owner), "admin")
        _add(c, admin, org, _uid(c, viewer), "member")
        pid = c.post(f"{BASE}/projects", json={
            "name": "权限工程", "code": "PERM-P1", "organization_id": org},
            headers=_auth(owner)).json()["id"]
        member = c.post(f"{BASE}/projects/{pid}/members", json={
            "user_id": _uid(c, viewer), "role": "viewer"}, headers=_auth(owner)).json()
        assert member["permissions"] == {}

        # 准备公开模板与资料。
        r = c.post(f"{BASE}/templates", json={
            "template_code": "PERM-T", "template_name": "权限模板",
            "field_schema": {"fields": [{"name": "a", "type": "text"}]},
            "table_layout": {"rows": 3, "cols": 3}, "publish": True,
            "visibility": "public"}, headers=_auth(admin))
        assert r.status_code == 201, r.text
        ver = c.get(f"{BASE}/templates/{r.json()['id']}",
                    headers=_auth(admin)).json()["versions"][0]
        doc = c.post(f"{BASE}/projects/{pid}/documents", json={
            "template_version_id": ver["id"], "title": "权限资料"},
            headers=_auth(owner)).json()

        # 默认 viewer 可导出。
        assert c.post(f"{BASE}/documents/{doc['id']}/export/pdf",
                      headers=_auth(viewer)).status_code == 201
        # 显式撤销导出权限后，服务端拒绝（不能靠前端隐藏）。
        r = c.patch(f"{BASE}/projects/{pid}/members/{member['id']}", json={
            "role": "viewer", "permissions": {"export": False}}, headers=_auth(owner))
        assert r.status_code == 200 and r.json()["permissions"]["export"] is False
        r = c.post(f"{BASE}/documents/{doc['id']}/export/pdf", headers=_auth(viewer))
        assert r.status_code == 403 and r.json()["error"]["code"] == "INSUFFICIENT_PERMISSION"

        # reviewer 角色具备审核能力但不具备编辑能力。
        r = c.patch(f"{BASE}/projects/{pid}/members/{member['id']}", json={
            "role": "reviewer", "permissions": {}}, headers=_auth(owner))
        assert r.status_code == 200 and r.json()["role"] == "reviewer"
        assert c.post(f"{BASE}/documents/{doc['id']}/save", json={
            "version": 1, "data": {"a": "x"}, "cells": {}},
            headers=_auth(viewer)).status_code == 403
        assert c.get(f"{BASE}/documents/{doc['id']}", headers=_auth(viewer)).status_code == 200


def test_disabled_org_revoked_invitation_and_list_isolation():
    with TestClient(app) as c:
        _register(c, "iso2_admin")
        admin = _login(c, "iso2_admin")
        _register(c, "iso2_owner")
        _register(c, "iso2_invitee")
        _register(c, "iso2_outsider")
        owner = _login(c, "iso2_owner")
        invitee = _login(c, "iso2_invitee")
        outsider = _login(c, "iso2_outsider")
        org1 = _org(c, admin, "ISO2A")
        org2 = _org(c, admin, "ISO2B")
        _add(c, admin, org1, _uid(c, owner), "admin")
        _add(c, admin, org2, _uid(c, outsider), "admin")

        # 邀请被暂停后，旧 token 不能再次接受。
        invited = _add(c, admin, org1, _uid(c, invitee), "viewer", direct=False)
        r = c.patch(f"{BASE}/organizations/{org1}/members/{invited['id']}",
                    json={"role": "viewer", "status": "suspended"}, headers=_auth(owner))
        assert r.status_code == 200 and r.json()["status"] == "suspended"
        r = c.post(f"{BASE}/organizations/invitations/accept",
                   json={"token": invited["invitation_token"]}, headers=_auth(invitee))
        assert r.status_code == 404

        pid = c.post(f"{BASE}/projects", json={
            "name": "隔离工程", "code": "ISO2-P1", "organization_id": org1},
            headers=_auth(owner)).json()["id"]
        # 其他组织成员即使被直接加入项目，项目列表也不得出现该工程。
        assert c.post(f"{BASE}/projects/{pid}/members", json={
            "user_id": _uid(c, outsider), "role": "owner"},
            headers=_auth(owner)).status_code == 201
        listed = c.get(f"{BASE}/projects", headers=_auth(outsider)).json()
        assert all(item["id"] != pid for item in listed["items"])

        # 组织被禁用后，原成员立即失去项目访问与列表可见性（服务端强校验）。
        from app.core.database import SessionLocal
        from app.models.user import Organization
        with SessionLocal() as session:
            org = session.get(Organization, org1)
            org.status = "disabled"
            session.commit()
        assert c.get(f"{BASE}/projects/{pid}", headers=_auth(owner)).status_code == 403
        listed = c.get(f"{BASE}/projects", headers=_auth(owner)).json()
        assert all(item["id"] != pid for item in listed["items"])
