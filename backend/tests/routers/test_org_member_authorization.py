"""Membership changes: admin only, owners protected, an owner always remains.

Drives the real org routers with an in-memory organization_members table, as a
caller authenticated via get_current_user / require_admin overrides.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user, require_admin, require_capability
from app.config import get_settings
from app.routers import org as org_router

ORG = "11111111-1111-4111-8111-111111111111"
OTHER_ORG = "99999999-9999-4999-8999-999999999999"
OWNER = "aaaaaaaa-0000-4000-8000-000000000001"
OWNER2 = "aaaaaaaa-0000-4000-8000-000000000002"
ADMIN = "aaaaaaaa-0000-4000-8000-000000000003"
MEMBER = "aaaaaaaa-0000-4000-8000-000000000004"
OUTSIDER = "aaaaaaaa-0000-4000-8000-000000000005"


class _Query:
    def __init__(self, db: "_Db", table: str) -> None:
        self.db, self.table = db, table
        self.filters: list[tuple[str, Any]] = []
        self.tests: list[Any] = []
        self.op = "select"
        self.payload: Any = None

    def select(self, *_a, **_k):
        return self

    def eq(self, key, value):
        self.filters.append((key, str(value)))
        return self

    def limit(self, *_a):
        return self

    def in_(self, key, values):
        self.tests.append(lambda row: row.get(key) in values)
        return self

    def gte(self, key, value):
        self.tests.append(lambda row: bool(row.get(key)) and row[key] >= value)
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def _match(self, row):
        return all(str(row.get(k)) == v for k, v in self.filters) and all(test(row) for test in self.tests)

    def execute(self):
        rows = self.db.tables.setdefault(self.table, [])
        if self.op == "select":
            return SimpleNamespace(data=[dict(r) for r in rows if self._match(r)])
        if self.op == "update":
            hit = [r for r in rows if self._match(r)]
            for r in hit:
                r.update(self.payload)
            return SimpleNamespace(data=[dict(r) for r in hit])
        if self.op == "delete":
            hit = [r for r in rows if self._match(r)]
            self.db.tables[self.table] = [r for r in rows if not self._match(r)]
            return SimpleNamespace(data=hit)
        rows.append(dict(self.payload))
        return SimpleNamespace(data=[self.payload])


class _Db:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {
            "organization_members": [
                {"id": "bbbbbbbb-0000-4000-8000-000000000001", "org_id": ORG, "user_id": OWNER, "role": "owner"},
                {"id": "bbbbbbbb-0000-4000-8000-000000000003", "org_id": ORG, "user_id": ADMIN, "role": "admin"},
                {"id": "bbbbbbbb-0000-4000-8000-000000000004", "org_id": ORG, "user_id": MEMBER, "role": "member"},
                {"id": "bbbbbbbb-0000-4000-8000-000000000005", "org_id": OTHER_ORG, "user_id": OUTSIDER, "role": "member"},
            ],
            "organizations": [{"id": ORG, "name": "A"}],
        }

    def table(self, name):
        return _Query(self, name)

    def rpc(self, name, params):
        assert name == "delete_workspace"
        self.deleted_by = params["p_deleted_by"]
        self.tables["organization_members"] = [m for m in self.tables["organization_members"] if m["org_id"] != params["p_org_id"]]
        return self.table("organizations").delete().eq("id", params["p_org_id"])

    def role(self, user_id, org=ORG):
        for r in self.tables["organization_members"]:
            if r["user_id"] == user_id and r["org_id"] == org:
                return r["role"]
        return None


@pytest.fixture
def env(monkeypatch):
    db = _Db()
    audits: list[dict] = []
    monkeypatch.setattr(org_router, "shared_service_client", lambda *_a, **_k: db)
    monkeypatch.setattr(org_router, "write_audit_event", lambda client, **kw: audits.append(kw))
    monkeypatch.setattr(org_router, "invalidate_org_and_users", lambda *a, **k: None)
    monkeypatch.setattr(org_router, "invalidate_org_state", lambda *a, **k: None)
    state = {"user": ADMIN}
    app = FastAPI()
    app.include_router(org_router.router)
    app.include_router(org_router.organizations_router)
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace()
    app.dependency_overrides[get_current_user] = lambda: {"user_id": state["user"]}

    def _admin():
        role = db.role(state["user"])
        if role not in {"owner", "admin"}:
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="Admin role required")
        return ({"user_id": state["user"]}, ORG)

    app.dependency_overrides[require_admin] = _admin
    app.dependency_overrides[require_capability("team_roles")] = _admin
    return TestClient(app), db, state, audits


def _as(state, user):
    state["user"] = user


# ------------------------------------------------------------ role changes


def test_member_cannot_change_roles(env):
    client, db, state, _ = env
    _as(state, MEMBER)
    assert client.patch(f"/api/organizations/{ORG}/members/{MEMBER}", json={"role": "admin"}).status_code == 403
    assert db.role(MEMBER) == "member"


def test_admin_cannot_demote_an_owner(env):
    client, db, state, _ = env
    _as(state, ADMIN)
    assert client.patch(f"/api/organizations/{ORG}/members/{OWNER}", json={"role": "member"}).status_code == 403
    assert client.patch("/api/org/members/bbbbbbbb-0000-4000-8000-000000000001", json={"role": "member"}).status_code == 403
    assert db.role(OWNER) == "owner"


def test_admin_changes_a_member_role_and_it_is_audited(env):
    client, db, state, audits = env
    _as(state, ADMIN)
    resp = client.patch(f"/api/organizations/{ORG}/members/{MEMBER}", json={"role": "viewer"})
    assert resp.status_code == 200, resp.text
    assert db.role(MEMBER) == "viewer"
    assert audits[-1]["action"] == org_router.AUDIT_ORG_MEMBER_UPDATED
    assert audits[-1]["metadata"] == {"old_role": "member", "new_role": "viewer"}


def test_owner_cannot_demote_the_last_owner(env):
    client, db, state, _ = env
    _as(state, OWNER)
    resp = client.patch(f"/api/organizations/{ORG}/members/{OWNER}", json={"role": "admin"})
    assert resp.status_code == 400
    assert db.role(OWNER) == "owner"


def test_owner_can_demote_another_owner_when_one_remains(env):
    client, db, state, _ = env
    db.tables["organization_members"].append({"id": "bbbbbbbb-0000-4000-8000-000000000012", "org_id": ORG, "user_id": OWNER2, "role": "owner"})
    _as(state, OWNER)
    assert client.patch(f"/api/organizations/{ORG}/members/{OWNER2}", json={"role": "admin"}).status_code == 200
    assert db.role(OWNER2) == "admin"


def test_cross_org_target_is_not_found(env):
    client, db, state, _ = env
    _as(state, ADMIN)
    assert client.patch(f"/api/organizations/{ORG}/members/{OUTSIDER}", json={"role": "admin"}).status_code == 404
    assert client.delete(f"/api/organizations/{ORG}/members/{OUTSIDER}").status_code == 404
    assert client.delete("/api/org/members/bbbbbbbb-0000-4000-8000-000000000005").status_code == 404
    assert db.role(OUTSIDER, OTHER_ORG) == "member"


# ----------------------------------------------------------------- removals


def test_member_cannot_remove_anyone(env):
    client, db, state, _ = env
    _as(state, MEMBER)
    assert client.delete(f"/api/organizations/{ORG}/members/{ADMIN}").status_code == 403
    assert db.role(ADMIN) == "admin"


def test_admin_cannot_remove_an_owner(env):
    client, db, state, _ = env
    _as(state, ADMIN)
    assert client.delete(f"/api/organizations/{ORG}/members/{OWNER}").status_code == 403
    assert client.delete("/api/org/members/bbbbbbbb-0000-4000-8000-000000000001").status_code == 403
    assert db.role(OWNER) == "owner"


def test_admin_removes_a_member_and_it_is_audited(env):
    client, db, state, audits = env
    _as(state, ADMIN)
    assert client.delete(f"/api/organizations/{ORG}/members/{MEMBER}").status_code == 200
    assert db.role(MEMBER) is None
    assert audits[-1]["action"] == org_router.AUDIT_ORG_MEMBER_REMOVED


def test_last_owner_cannot_remove_themselves(env):
    client, db, state, _ = env
    _as(state, OWNER)
    assert client.delete("/api/org/members/bbbbbbbb-0000-4000-8000-000000000001").status_code == 400
    assert db.role(OWNER) == "owner"


# --------------------------------------------------------- transfer / delete


def test_admin_cannot_transfer_ownership(env):
    client, db, state, _ = env
    _as(state, ADMIN)
    assert client.post(f"/api/organizations/{ORG}/transfer", json={"new_owner_id": ADMIN}).status_code == 403
    assert db.role(ADMIN) == "admin" and db.role(OWNER) == "owner"


def test_owner_transfers_ownership(env):
    client, db, state, audits = env
    _as(state, OWNER)
    assert client.post(f"/api/organizations/{ORG}/transfer", json={"new_owner_id": ADMIN}).status_code == 200
    assert db.role(ADMIN) == "owner" and db.role(OWNER) == "admin"
    assert audits[-1]["metadata"]["ownership_transfer"] is True


def test_transfer_to_someone_outside_the_org_is_not_found(env):
    client, db, state, _ = env
    _as(state, OWNER)
    assert client.post(f"/api/organizations/{ORG}/transfer", json={"new_owner_id": OUTSIDER}).status_code == 404


def test_only_an_owner_deletes_the_organization(env):
    client, db, state, _ = env
    _as(state, ADMIN)
    assert client.delete(f"/api/organizations/{ORG}").status_code == 403
    assert db.tables["organizations"]
    _as(state, OWNER)
    assert client.delete(f"/api/organizations/{ORG}").status_code == 200
    assert not db.tables["organizations"] and db.deleted_by == OWNER


# ------------------------------------------------- custom roles and team_roles

SUPPORT = "aaaaaaaa-0000-4000-8000-000000000006"


def _with_roles(db, *, member_caps=None, custom=None):
    roles = [
        {"key": "admin", "name": "Admin", "capabilities": []},
        {"key": "member", "name": "Member", "capabilities": member_caps or []},
        {"key": "viewer", "name": "Viewer", "capabilities": ["view_intelligence"]},
    ]
    roles += custom or []
    db.tables["organizations"][0]["settings"] = {"role_permissions": {"roles": roles}}


def test_admin_puts_a_member_on_a_custom_role(env):
    client, db, state, audits = env
    _with_roles(db, custom=[{"key": "support_lead", "name": "Support lead", "capabilities": ["approve_writes"]}])
    _as(state, ADMIN)
    resp = client.patch(f"/api/organizations/{ORG}/members/{MEMBER}", json={"role": "support_lead"})
    assert resp.status_code == 200, resp.text
    assert db.role(MEMBER) == "support_lead"
    assert audits[-1]["metadata"] == {"old_role": "member", "new_role": "support_lead"}


def test_unknown_role_is_rejected(env):
    client, db, state, _ = env
    _as(state, ADMIN)
    resp = client.patch(f"/api/organizations/{ORG}/members/{MEMBER}", json={"role": "support_lead"})
    assert resp.status_code == 400
    assert db.role(MEMBER) == "member"
    assert client.patch(f"/api/organizations/{ORG}/members/{MEMBER}", json={"role": "owner"}).status_code == 400


def test_team_roles_capability_lets_a_member_manage_non_admins(env):
    client, db, state, _ = env
    _with_roles(db, member_caps=["team_roles"])
    db.tables["organization_members"].append({"id": "bbbbbbbb-0000-4000-8000-000000000006", "org_id": ORG, "user_id": SUPPORT, "role": "viewer"})
    _as(state, MEMBER)
    assert client.patch(f"/api/organizations/{ORG}/members/{SUPPORT}", json={"role": "member"}).status_code == 200
    assert db.role(SUPPORT) == "member"
    # ...but can't make admins or touch them.
    assert client.patch(f"/api/organizations/{ORG}/members/{SUPPORT}", json={"role": "admin"}).status_code == 403
    assert client.patch(f"/api/organizations/{ORG}/members/{ADMIN}", json={"role": "viewer"}).status_code == 403
    assert client.delete(f"/api/organizations/{ORG}/members/{ADMIN}").status_code == 403
    assert db.role(SUPPORT) == "member"
    assert db.role(ADMIN) == "admin"


def test_member_without_team_roles_still_cannot_change_roles(env):
    client, db, state, _ = env
    _with_roles(db, member_caps=["approve_writes"])
    _as(state, MEMBER)
    resp = client.patch(f"/api/organizations/{ORG}/members/{MEMBER}", json={"role": "viewer"})
    assert resp.status_code == 403
    assert "Role permissions" in resp.json()["detail"]


def _started(hours: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


@pytest.mark.parametrize(("table", "row", "words"), [
    ("org_legal_holds", {"released_at": None}, "legal hold"),
    ("workflow_runs", {"status": "running", "created_at": _started(1)}, "still running"),
    ("workflow_runs", {"status": "verifying", "created_at": _started(1)}, "still running"),
    ("workflow_steps", {"status": "running", "started_at": _started(1)}, "still running"),
    ("agent_jobs", {"status": "running", "created_at": _started(99), "updated_at": _started(1)}, "still running"),
    ("subscriptions", {"stripe_subscription_id": "sub_1", "status": "active"}, "active subscription"),
    ("org_billing", {"stripe_subscription_id": "sub_1", "billing_status": "active"}, "active subscription"),
    ("org_billing", {"stripe_subscription_id": "sub_1", "billing_status": "past_due"}, "active subscription"),
])
def test_a_workspace_something_still_depends_on_is_not_deleted(env, table, row, words):
    client, db, state, _ = env
    _as(state, OWNER)
    db.tables[table] = [{"org_id": OTHER_ORG, **row}]  # another workspace's never counts
    db.tables[table].append({"org_id": ORG, **row})
    refused = client.delete(f"/api/organizations/{ORG}")
    assert refused.status_code == 409 and words in refused.json()["detail"]
    assert db.tables["organizations"]
    db.tables[table].pop()
    assert client.delete(f"/api/organizations/{ORG}").status_code == 200
    assert not db.tables["organizations"]


@pytest.mark.parametrize(("table", "row"), [
    ("org_legal_holds", {"released_at": _started(1)}),
    ("workflow_runs", {"status": "pending_approval", "created_at": _started(1)}),
    ("workflow_runs", {"status": "running", "created_at": _started(30)}),
    ("workflow_steps", {"status": "running", "started_at": _started(30)}),
    ("agent_jobs", {"status": "running", "updated_at": _started(30)}),
    ("subscriptions", {"stripe_subscription_id": "sub_1", "status": "canceled"}),
    ("org_billing", {"stripe_subscription_id": "sub_1", "billing_status": "incomplete_expired"}),
    ("org_billing", {"stripe_subscription_id": None, "billing_status": "trialing"}),
    ("org_billing", {"stripe_subscription_id": "sub_1", "billing_status": "cancelled"}),
    ("org_billing", {"stripe_subscription_id": "sub_1", "billing_status": "active", "cancel_at_period_end": True}),
])
def test_finished_things_do_not_block_deletion(env, table, row):
    client, db, state, _ = env
    _as(state, OWNER)
    db.tables[table] = [{"org_id": ORG, **row}]
    assert client.delete(f"/api/organizations/{ORG}").status_code == 200


def test_an_unreadable_check_deletes_nothing(env, monkeypatch):
    client, db, state, _ = env
    _as(state, OWNER)

    def unreadable(*_a):
        raise ConnectionError

    monkeypatch.setattr(org_router, "get_org_billing", unreadable)
    with pytest.raises(ConnectionError):
        client.delete(f"/api/organizations/{ORG}")
    assert db.tables["organizations"]


@pytest.mark.parametrize("answer_lost", [False, True])
def test_everyone_in_a_deleted_workspace_loses_it_at_once(answer_lost, env, monkeypatch):
    from app.auth import org_context_cache as remembered
    from app.core.org_state_cache import invalidate_org_and_users

    client, db, state, _ = env
    _as(state, OWNER)
    monkeypatch.setattr(org_router, "invalidate_org_and_users", invalidate_org_and_users)
    remembered.clear_org_context_cache()
    joined_late = "aaaaaaaa-0000-4000-8000-00000000000f"
    for user in (OWNER, ADMIN, MEMBER, joined_late):
        remembered.set_cached_org_context(user, ORG, org_id=ORG, forbidden=False)
        remembered.set_cached_org_context(user, "", org_id=ORG, forbidden=False)
    remembered.set_cached_org_context(OUTSIDER, OTHER_ORG, org_id=OTHER_ORG, forbidden=False)
    if answer_lost:
        delete = db.rpc

        def lost(name, params):
            delete(name, params).execute()
            raise RuntimeError("the answer was lost")

        monkeypatch.setattr(db, "rpc", lost)
        with pytest.raises(RuntimeError):
            client.delete(f"/api/organizations/{ORG}")
    else:
        assert client.delete(f"/api/organizations/{ORG}").status_code == 200
    assert not db.tables["organizations"]
    for user in (OWNER, ADMIN, MEMBER, joined_late):
        assert remembered.get_cached_org_context(user, ORG) is None and remembered.get_cached_org_context(user, "") is None
    assert remembered.get_cached_org_context(OUTSIDER, OTHER_ORG) == (OTHER_ORG, False)
    remembered.clear_org_context_cache()
