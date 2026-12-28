"""Teammates' emails go to their owner and to people who manage invitations. Everyone else gets names, roles, titles.

Synthetic people, checked in what the server returns, not in a page. Every list that names people is covered twice:
as a regular member and as someone who invites.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from app.routers import audit, connectors, departments, enterprise, org
from app.routers import settings as settings_router
from app.services import intelligence_reports_service as reports
from app.services import intelligence_share_service as share
from app.services.member_email_visibility import EmailFilter

ORG = "22222222-2222-4222-8222-222222222222"
OTHER_ORG = "99999999-9999-4999-8999-999999999999"
OWNER, ADMIN, MEMBER, VIEWER, RECRUITER, OUTSIDER, INVITED = (f"{n}" * 8 + "-1111-4111-8111-" + f"{n}" * 12 for n in range(1, 8))
PEOPLE = {
    OWNER: ("Olga Owner", "olga@example.test", "owner"),
    ADMIN: ("Ada Admin", "ada@example.test", "admin"),
    MEMBER: ("Max Member", "max@example.test", "member"),
    VIEWER: ("Vic Viewer", "vic@example.test", "viewer"),
    RECRUITER: ("Rae Recruiter", "rae@example.test", "recruiter"),  # custom role that may invite
    INVITED: (None, "ivy.invited@example.test", "member"),
}
EMAILS = {email for _, email, _ in PEOPLE.values()}
MANAGERS, REGULAR = [OWNER, ADMIN, RECRUITER], [MEMBER, VIEWER]


class _Query:
    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows
        self.count = len(rows)

    def __getattr__(self, _name: str):  # select, order, or_, gte: no effect on these rows
        return lambda *_a, **_k: self

    def eq(self, key, value):
        return _Query([r for r in self.rows if str(r.get(key)) == str(value)])

    def is_(self, key, _null):
        return _Query([r for r in self.rows if r.get(key) is None])

    def in_(self, key, values):
        return _Query([r for r in self.rows if str(r.get(key)) in {str(v) for v in values}])

    def range(self, start, end):
        return _Query(self.rows[start : end + 1])

    def limit(self, count):
        return _Query(self.rows[:count])

    def execute(self):
        return SimpleNamespace(data=[dict(r) for r in self.rows], count=self.count, error=None)


class _Db:
    def __init__(self, **extra: list[dict[str, Any]]):
        self.tables = {
            "organizations": [{"id": ORG, "settings": {"role_permissions": {"roles": [
                {"key": "recruiter", "name": "Recruiter", "capabilities": ["team_roles"]}]}}}],
            "organization_members": [
                {"org_id": ORG, "user_id": uid, "role": role, "created_at": "2026-01-01"} for uid, (_, _, role) in PEOPLE.items()
            ] + [{"org_id": OTHER_ORG, "user_id": OUTSIDER, "role": "owner"}],
            "users": [
                {"id": f"row-{uid}", "org_id": ORG, "auth_user_id": uid, "email": email, "full_name": name, "job_title": "Support lead"}
                for uid, (name, email, _) in PEOPLE.items()
            ],
            **extra,
        }
        self.auth = SimpleNamespace(admin=SimpleNamespace(get_user_by_id=self._auth_user))

    def _auth_user(self, uid):
        pending = uid == INVITED
        return SimpleNamespace(user={
            "email": PEOPLE[uid][1], "invited_at": "2026-01-01" if pending else None,
            "email_confirmed_at": None if pending else "2026-01-01"})

    def table(self, name):
        return _Query(self.tables.get(name, []))


def _use(monkeypatch, module, db):
    monkeypatch.setattr(module, "shared_service_client", lambda *_a, **_k: db)


def _user(uid: str) -> dict[str, str]:
    return {"user_id": uid, "email": PEOPLE[uid][1]}


def _shown(payload: Any) -> set[str]:
    """Every synthetic address anywhere in a response, whatever field it is in."""
    text = json.dumps(payload, default=str).lower()
    return {email for email in EMAILS if email in text}


# ---------- the member list ----------


@pytest.mark.parametrize("viewer", REGULAR)
def test_a_regular_member_gets_names_roles_and_titles_but_only_their_own_email(monkeypatch, viewer):
    _use(monkeypatch, org, _Db())
    people = org.list_organization_members(UUID(ORG), _user(viewer), None)["members"]
    assert _shown(people) == {PEOPLE[viewer][1]}
    assert {p["user_id"]: p["role"] for p in people} == {uid: role for uid, (_, _, role) in PEOPLE.items()}
    assert {p["full_name"] for p in people} == {name for name, _, _ in PEOPLE.values()}
    assert {p["job_title"] for p in people} == {"Support lead"}


@pytest.mark.parametrize("viewer", MANAGERS)
def test_people_who_manage_invitations_get_every_email(monkeypatch, viewer):
    _use(monkeypatch, org, _Db())
    assert _shown(org.list_organization_members(UUID(ORG), _user(viewer), None)) == EMAILS


def test_the_viewers_role_in_another_workspace_does_not_count():
    db = _Db()
    assert EmailFilter.for_viewer(db, OTHER_ORG, {"user_id": OUTSIDER}).manager
    assert not EmailFilter.for_viewer(db, ORG, {"user_id": OUTSIDER}).manager
    assert not EmailFilter.for_viewer(db, ORG, {}).manager


@pytest.mark.parametrize("viewer,seen", [(MEMBER, set()), (VIEWER, set()), (ADMIN, {"ivy.invited@example.test"})])
def test_pending_invites_show_the_address_only_to_people_who_invite(monkeypatch, viewer, seen):
    _use(monkeypatch, org, _Db())
    out = org.list_pending_invites(_user(viewer), ORG, None)
    assert [i["user_id"] for i in out["invites"]] == [INVITED]  # still counted as pending for everyone
    assert _shown(out) == seen


@pytest.mark.parametrize("viewer,seen", [(MEMBER, {"max@example.test"}), (ADMIN, {"max@example.test", "vic@example.test"})])
def test_a_department_manager_who_cannot_invite_sees_names_only(monkeypatch, viewer, seen):
    db = _Db(departments=[{"id": "dep", "org_id": ORG}], department_members=[
        {"id": "a", "department_id": "dep", "user_id": VIEWER, "role": "viewer"},
        {"id": "b", "department_id": "dep", "user_id": MEMBER, "role": "admin"}])
    monkeypatch.setattr(departments, "_client", lambda *_a: db)
    monkeypatch.setattr(departments, "_seat", lambda *_a: None)
    monkeypatch.setattr(departments, "assert_department_manager", lambda *_a: None)
    out = departments.list_department_members("dep", _user(viewer), ORG, None)
    assert {m["name"] for m in out["members"]} == {"Vic Viewer", "Max Member"}
    assert _shown(out) == seen


# ---------- records that mention teammates ----------


def _event(n: int, **kw):
    return {"id": f"00000000-0000-4000-8000-{n:012d}", "org_id": ORG, "created_at": f"2026-12-0{n}T00:00:00+00:00",
            "timestamp": None, "details": {}, **kw}


EVENTS = [
    _event(3, action="org.member.invited", resource_type="org_member", actor_id=ADMIN,
           details={"email": "ivy.invited@example.test", "note": "Asked by gone@example.test"}),
    _event(2, action="tool.invoke.completed", resource_type="workflow", actor_id=INVITED, actor="ivy.invited@example.test",
           details={"to": "buyer@customer.test", "message": "Copied VIC@example.test and max@example.test"}),
    _event(1, action="workflow.executed", resource_type="workflow", actor_id=MEMBER, actor="max@example.test"),
]


@pytest.fixture()
def audit_db(monkeypatch):
    db = _Db(audit_logs=EVENTS)
    _use(monkeypatch, audit, db)
    monkeypatch.setattr(audit, "get_plan_for_org", lambda *_a: {})
    monkeypatch.setattr(audit, "require_feature", lambda *_a: None)
    monkeypatch.setattr(audit, "_fetch_rows", lambda *_a, **_k: [dict(e) for e in EVENTS])
    return db


def _audit(viewer: str, **kw):
    return audit.list_audit_logs(_user=_user(viewer), org_id=ORG, settings=None, user_id=None, entity_type=None, action=None,
                                 category=None, outcome=None, from_ts=None, to_ts=None, range_value=None, limit=50, offset=0,
                                 **{"q": None, **kw})


def test_the_audit_log_hides_teammates_addresses_and_keeps_customers(audit_db):
    body = _audit(MEMBER)
    text = json.dumps(body)
    assert _shown(body) == {"max@example.test"}
    assert "gone@example.test" not in text  # left the workspace, still a person
    assert "buyer@customer.test" in text
    assert [log["user_name"] for log in body["logs"]] == ["Ada Admin", "A teammate", "Max Member"]
    assert [log["user_email"] for log in body["logs"]] == [None, None, "max@example.test"]


def test_a_search_cannot_confirm_a_hidden_address(audit_db):
    assert _audit(MEMBER, q="ivy.invited@example.test")["total"] == 0
    assert _audit(ADMIN, q="ivy.invited@example.test")["total"] == 1


def test_an_admin_still_sees_who_was_invited(audit_db):
    body = _audit(ADMIN)
    assert "ivy.invited@example.test" in _shown(body) and "gone@example.test" in json.dumps(body)


def test_one_audit_event_and_the_summary_follow_the_same_rule(audit_db):
    one = audit.get_audit_log(EVENTS[0]["id"], _user=_user(VIEWER), org_id=ORG, settings=None)
    assert _shown(one) == set() and "gone@example.test" not in json.dumps(one)
    summary = audit.audit_summary(_user=_user(VIEWER), org_id=ORG, settings=None, range_value=None)
    assert _shown(summary) == set()


@pytest.mark.parametrize("viewer,by", [(MEMBER, "a teammate"), (ADMIN, "ada@example.test")])
def test_connector_history(monkeypatch, viewer, by):
    connector = "33333333-3333-4333-8333-333333333333"
    db = _Db(connectors=[{"id": connector, "org_id": ORG, "environment": "default", "deleted_at": None}],
             audit_events=[{"id": "e", "org_id": ORG, "resource_type": "connector", "resource_id": connector,
                            "action": "connector.connected", "metadata": {"by": "ada@example.test", "scopes": ["tickets"]}}])
    _use(monkeypatch, connectors, db)
    out = connectors.connector_activity_route(UUID(connector), _user(viewer), ORG, "default", None, 50)
    assert out["events"][0]["metadata"] == {"by": by, "scopes": ["tickets"]}


@pytest.mark.parametrize("viewer", [MEMBER, ADMIN])
def test_the_evidence_export_already_hides_every_address(monkeypatch, viewer):
    _use(monkeypatch, enterprise, _Db())
    monkeypatch.setattr(enterprise, "get_plan_for_org", lambda *_a: {})
    monkeypatch.setattr(enterprise, "require_feature", lambda *_a: None)
    monkeypatch.setattr(enterprise, "scan_audit_rows", lambda *_a: [dict(e) for e in EVENTS])
    bundle = enterprise.export_soc2_bundle(_user(viewer), ORG, None, None, None)
    assert bundle["summary"]["auditLogCount"] == 3 and "@" not in json.dumps(bundle)


def test_sharing_offers_names_without_addresses(monkeypatch):
    monkeypatch.setattr(share, "_slack_token", lambda *_a: None)
    monkeypatch.setattr(share, "email_available", lambda *_a: True)
    for viewer in (MEMBER, ADMIN):
        out = share.share_options(_Db(), ORG, None, user_id=viewer)
        assert _shown(out) == set()
        assert {"id": OWNER, "name": "Olga Owner"} in out["apps"][0]["people"]


def test_an_old_saved_view_no_longer_names_its_author_by_email():
    db = _Db(organizations=[{"id": ORG, "settings": {reports.REPORTS_KEY: {"views": [
        {"id": "v1", "savedBy": ADMIN, "savedByName": "ada@example.test"}, {"id": "v2", "savedBy": ADMIN, "savedByName": "Ada Admin"}]}}}])
    views = reports.list_views(db, ORG, user_id=MEMBER, is_admin=False)
    assert [v["savedByName"] for v in views] == [None, "Ada Admin"]


def test_workspace_settings_do_not_carry_a_saved_views_author_email(monkeypatch):
    db = _Db(organizations=[{"id": ORG, "settings": {"theme": "x", reports.REPORTS_KEY: {"views": [
        {"id": "v1", "savedByName": "ada@example.test"}]}}}])
    _use(monkeypatch, settings_router, db)
    out = settings_router.get_settings_route(_user(MEMBER), ORG, None)["settings"]
    assert _shown(out) == set() and out["theme"] == "x" and out[reports.REPORTS_KEY]["views"][0]["id"] == "v1"


CONNECTION = {"id": "c1", "org_id": ORG, "type": "pagerduty", "status": "active", "environment": "default", "config": {
    "region": "us", "auth_provider": "managed", "managed_connection_id": "n1", "webhook_secret_encrypted": "sealed",
    "pagerduty_requester_email": "personal@elsewhere.test", "owner": "ada@example.test",
    "pagerduty_triggers": [{"workflow_id": "wf"}]}}


@pytest.mark.parametrize("viewer", [MEMBER, ADMIN])
def test_a_connections_settings_hide_the_teammate_who_connected_it(monkeypatch, viewer):
    _use(monkeypatch, connectors, _Db())
    monkeypatch.setattr(connectors, "list_connectors", lambda *_a, **_k: [CONNECTION])
    monkeypatch.setattr(connectors, "get_connector", lambda *_a, **_k: CONNECTION)
    one = connectors.get_integration_route(UUID(MEMBER), _user(viewer), ORG, "default", None)
    listed = connectors.list_integrations_route(_user(viewer), ORG, "default", None)["integrations"][0]
    for shown in (one["config"], listed["config"]):
        assert shown["region"] == "us" and "webhook_secret_encrypted" not in shown
        assert ("personal@elsewhere.test" in str(shown), "ada@example.test" in str(shown)) == ((viewer == ADMIN),) * 2


@pytest.mark.parametrize("as_text", [False, True])
@pytest.mark.parametrize("viewer", [MEMBER, ADMIN])
def test_saving_a_connections_settings_keeps_what_the_caller_cannot_see_or_send(monkeypatch, viewer, as_text):
    saved: dict[str, Any] = {}

    def update(_client, _org, _id, config, _status, **_k):
        saved.update(config)
        return {**CONNECTION, "config": config}

    _use(monkeypatch, connectors, _Db())
    stored = {**CONNECTION, "config": json.dumps(CONNECTION["config"]) if as_text else CONNECTION["config"]}
    monkeypatch.setattr(connectors, "get_connector", lambda *_a, **_k: stored)
    monkeypatch.setattr(connectors, "update_connector", update)
    shown = connectors.get_integration_route(UUID(MEMBER), _user(viewer), ORG, "default", None)["config"]
    body = connectors.UpdateIntegrationRequest(config={
        **shown, "region": "eu", "pagerduty_triggers": [], "auth_provider": "forged", "managed_connection_id": "forged"})
    connectors.update_integration_route(UUID(MEMBER), body, (_user(viewer), ORG), "default", None)
    assert saved == {**CONNECTION["config"], "region": "eu"}


def test_an_address_used_as_a_name_is_hidden_with_the_address(monkeypatch):
    db = _Db()
    db.tables["users"][0]["full_name"] = "olga@example.test"
    _use(monkeypatch, org, db)
    for viewer, hidden in ((MEMBER, True), (ADMIN, False)):
        people = org.list_organization_members(UUID(ORG), _user(viewer), None)["members"]
        assert ("olga@example.test" in _shown(people)) is not hidden


def test_every_teammate_is_covered_past_the_databases_row_limit():
    rows = [{"org_id": ORG, "email": f"p{n}@example.test"} for n in range(2500)]
    emails = EmailFilter.for_viewer(_Db(users=rows), ORG, _user(MEMBER))
    assert emails.clean("Told p2499@example.test") == "Told a teammate"
