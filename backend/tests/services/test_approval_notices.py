"""Who may decide hears of a request once; once it is decided, no device keeps asking for it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.auth import org_role_permissions
from app.services import (
    approval_record_service,
    execution_outcome,
    notification_emitter,
    notification_live_bus,
    notification_preference_service,
    ops_notifications,
)
from app.services.approval_notices import no_longer_waiting, settle_leftovers, tell_approvers, tell_paused

ORG, OTHER, RUN = (f"{n}0000000-0000-4000-8000-000000000001" for n in "123")
ASKED, OWNER, ADMIN, MEMBER = (f"{n}0000000-0000-4000-8000-000000000002" for n in "1234")


class Taken(Exception):
    code = "23505"


class Database:
    def __init__(self, roles=None):
        self.rows = {
            "workflow_runs": [{"id": RUN, "org_id": ORG, "status": "pending_approval", "approval_status": "pending_approval", "approver_roles": roles}],
            "organization_members": [{"org_id": ORG, "user_id": u, "role": r} for u, r in (
                (ASKED, "admin"), (OWNER, "owner"), (ADMIN, "admin"), (MEMBER, "member"))] + [{"org_id": OTHER, "user_id": "x", "role": "owner"}],
            "approvals": [], "notifications": []}

    def table(self, name):
        rows, wanted = self.rows.setdefault(name, []), []

        class Query:
            new = change = None

            def __getattr__(self, _name):
                return lambda *_a, **_k: self

            def eq(self, key, value):
                wanted.append(lambda r: r.get(key) == value)
                return self

            def in_(self, key, values):
                wanted.append(lambda r: r.get(key) in values)
                return self

            def insert(self, row):
                self.new = row
                return self

            def update(self, change):
                self.change = change
                return self

            def execute(self):
                if self.new is not None:
                    if any(r.get("id") == self.new.get("id") for r in rows):
                        raise Taken
                    rows.append({"id": f"made-{len(rows)}", **self.new})
                    return SimpleNamespace(data=[rows[-1]])
                found = [r for r in rows if all(ok(r) for ok in wanted)]
                for r in found if self.change else []:
                    r.update(self.change)
                return SimpleNamespace(data=[dict(r) for r in found], count=len(found))
        return Query()


@pytest.fixture
def told(monkeypatch):
    said = []
    monkeypatch.setattr(notification_live_bus, "tell", lambda org, user, _id, change, *_a: said.append((org, user, change)))
    monkeypatch.setattr(notification_preference_service, "channel_enabled", lambda *a: a[-1] == "bell")
    return said


def ask(db):
    approval_record_service.sync_workflow_pending_approval(
        db, org_id=ORG, run_id=RUN, workflow_id="w", workflow_name="Close ticket", requested_by=ASKED, parameters=None, required_approvals=1)


def test_only_those_who_may_decide_hear_of_it_and_once(told):
    db = Database()
    ask(db)
    ask(db)
    assert sorted(told) == [(ORG, OWNER, "new"), (ORG, ADMIN, "new")]
    assert {(n["user_id"], n["entity_id"], n["url"], n["is_read"]) for n in db.rows["notifications"]} == {
        (OWNER, RUN, f"/approvals?id={RUN}", False), (ADMIN, RUN, f"/approvals?id={RUN}", False)}


def test_the_roles_chosen_for_this_run_decide_who_hears(told):
    assert tell_approvers(Database(["Owner"]), org_id=ORG, run_id=RUN, name="Close ticket", requested_by=ASKED) == 1
    assert told == [(ORG, OWNER, "new")]


def test_an_owner_hears_when_admins_may_decide(told):
    assert tell_approvers(Database(["admin"]), org_id=ORG, run_id=RUN, name="Close ticket", requested_by=ASKED) == 2
    assert sorted(told) == [(ORG, OWNER, "new"), (ORG, ADMIN, "new")]


def test_a_role_that_may_not_approve_here_is_not_asked(told, monkeypatch):
    monkeypatch.setattr(org_role_permissions, "has_capability", lambda _c, _o, role, what: what == "approve_writes" and role != "member")
    assert tell_approvers(Database(["member"]), org_id=ORG, run_id=RUN, name="Close ticket", requested_by=ASKED) == 0
    assert tell_approvers(Database(["member", "admin"]), org_id=ORG, run_id=RUN, name="Close ticket", requested_by=ASKED) == 2
    assert MEMBER not in {who for _, who, _ in told}


@pytest.mark.parametrize("allowed", [True, False])
def test_nothing_outside_is_called_while_the_relay_holds_its_lease(told, monkeypatch, allowed):
    sent = []
    monkeypatch.setattr(notification_preference_service, "channel_enabled", lambda *a: True)
    monkeypatch.setattr(notification_emitter, "_still_belongs", lambda *_a: True)
    monkeypatch.setattr(notification_emitter, "_send_slack_dm_if_configured", lambda *_a, **k: sent.append(k["user_id"]))
    approval_record_service.sync_workflow_pending_approval(
        Database(), org_id=ORG, run_id=RUN, workflow_id="w", workflow_name="Close ticket", requested_by=ASKED, parameters=None,
        required_approvals=1, slack=allowed)
    assert len(told) == 2 and sorted(sent) == ([OWNER, ADMIN] if allowed else [])


def past_due(db):
    """As the past-due notice named it: by the queue's record, not by the run."""
    db.rows["notifications"].append({"id": "late", "org_id": ORG, "user_id": ADMIN, "type": "approval_needed", "entity_type": "workflow_run",
                                     "entity_id": db.rows["approvals"][0]["id"], "is_read": False, "created_at": "2026-12-29"})


def test_a_past_due_notice_stops_asking_too_and_a_run_is_past_due_once(told):
    db = Database()
    ask(db)
    past_due(db)
    db.rows["workflow_runs"][0]["created_at"] = db.rows["approvals"][0]["requested_at"] = "2026-12-01T00:00:00+00:00"
    assert [r["id"] for r in ops_notifications._pending_requests(db, ORG)] == [RUN]
    no_longer_waiting(db, org_id=ORG, entity_id=RUN)
    assert all(n["is_read"] for n in db.rows["notifications"])


def test_a_vote_settles_only_that_persons_notice(told):
    db = Database()
    ask(db)
    no_longer_waiting(db, org_id=ORG, entity_id=RUN, person=OWNER)
    assert [n["user_id"] for n in db.rows["notifications"] if not n["is_read"]] == [ADMIN]


def test_cancelling_a_waiting_run_stops_the_asking(told, monkeypatch):
    db = Database()
    ask(db)
    monkeypatch.setattr(execution_outcome, "_load_fanout_receipt", lambda *_a: {})
    monkeypatch.setattr(execution_outcome, "_run_already_finalized", lambda *_a: False)
    monkeypatch.setattr(execution_outcome, "_persist_run", lambda *_a: {"accepted": True, "status": "cancelled", "parameters": {}})
    execution_outcome.finalize_execution_outcome(db, org_id=ORG, run_id=RUN, status="cancelled", source="worker", actor_id=OWNER)
    assert not [n for n in db.rows["notifications"] if n["type"] == "approval_needed" and not n["is_read"]]


@pytest.mark.parametrize("change, settled", [
    ({}, 0), ({"approval_status": "approved"}, 3), ({"status": "cancelled"}, 3), ({"approval_status": "approved", "org_id": OTHER}, 0)])
def test_what_ended_elsewhere_is_settled_by_the_sweep(told, change, settled):
    db = Database()
    ask(db)
    past_due(db)
    db.rows["workflow_runs"][0].update(change)
    assert settle_leftovers(db, "", "~") == settled


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_a_decision_settles_everyones_notice_on_every_device(told, decision):
    db = Database()
    ask(db)
    db.rows["notifications"] += [
        {"id": "other-org", "org_id": OTHER, "user_id": "x", "type": "approval_needed", "entity_id": RUN, "is_read": False},
        {"id": "result", "org_id": ORG, "user_id": OWNER, "type": "run_completed", "entity_id": RUN, "is_read": False}]
    told.clear()
    approval_record_service.finalize_contract_approval(db, org_id=ORG, run_id=RUN, status=decision, reviewed_by=OWNER)
    assert db.rows["approvals"][0]["status"] == decision
    assert sorted(told) == [(ORG, OWNER, "read"), (ORG, ADMIN, "read")]
    assert [n["id"] for n in db.rows["notifications"] if not n["is_read"]] == ["other-org", "result"]
    ask(db)  # A late repeat of the request wakes nobody.
    assert len(told) == 2


def test_a_notice_that_cannot_be_saved_stops_neither_request_nor_decision(told):
    class Down(Database):
        def table(self, name):
            if name in ("notifications", "organization_members"):
                raise RuntimeError("down")
            return super().table(name)
    db = Down()
    ask(db)
    approval_record_service.finalize_contract_approval(db, org_id=ORG, run_id=RUN, status="approved", reviewed_by=OWNER)
    assert db.rows["approvals"][0]["status"] == "approved" and told == [] and no_longer_waiting(db, org_id=ORG, entity_id=RUN) == 0


def stopped(db):
    db.rows["workflow_runs"][0].update(status="awaiting_approval", approval_status="approved", workflow_id="w", triggered_by=ASKED)
    db.rows["workflow_defs"] = [{"id": "w", "org_id": ORG, "name": "Close ticket"}]


def test_a_run_that_stops_partway_asks_again_and_whoever_started_it_too(told):
    db = Database()
    ask(db)
    no_longer_waiting(db, org_id=ORG, entity_id=RUN)  # Approved to start.
    stopped(db)
    told.clear()
    for gate in ("a:1", "a:1", "b:2"):  # The same stop asks once; a later one is a decision of its own.
        tell_paused(db, org_id=ORG, run_id=RUN, gate=gate)
    assert sorted(told) == sorted([(ORG, who, "new") for who in (ASKED, OWNER, ADMIN)] * 2)
    asking = [n for n in db.rows["notifications"] if not n["is_read"]]
    assert {n["url"] for n in asking} == {f"/runs/{RUN}"} and all("stopped partway" in n["body"] for n in asking)


@pytest.mark.parametrize("status, settled", [("awaiting_approval", 0), ("running", 3), ("completed", 3)])
def test_the_sweep_leaves_a_stopped_runs_notices_until_it_goes_on(told, status, settled):
    db = Database()
    stopped(db)
    tell_paused(db, org_id=ORG, run_id=RUN, gate="a")
    db.rows["workflow_runs"][0]["status"] = status
    assert settle_leftovers(db, "", "~") == settled


def test_a_stop_nobody_can_be_told_of_still_waits(told):
    db = Database()
    assert tell_paused(db, org_id=OTHER, run_id=RUN, gate="a") == 0 and told == []


def test_a_run_sent_back_and_stopped_at_the_same_step_asks_again(told):
    db = Database()
    stopped(db)
    tell_paused(db, org_id=ORG, run_id=RUN, gate="a:1")
    no_longer_waiting(db, org_id=ORG, entity_id=RUN)  # Rejected, and the step before it runs again.
    told.clear()
    assert tell_paused(db, org_id=ORG, run_id=RUN, gate="a:3") == 3
    assert sorted(told) == [(ORG, who, "new") for who in (ASKED, OWNER, ADMIN)]


def test_a_decision_made_while_people_are_being_told_leaves_nobody_asked(told, monkeypatch):
    db = Database()
    stopped(db)
    monkeypatch.setattr(notification_live_bus, "tell", lambda *_a: db.rows["workflow_runs"][0].update(status="running"))
    tell_paused(db, org_id=ORG, run_id=RUN, gate="a:1")
    assert db.rows["notifications"] and all(n["is_read"] for n in db.rows["notifications"])


@pytest.mark.parametrize("releases, asked", [(True, [OWNER, ADMIN]), (False, [ASKED, OWNER, ADMIN])])
def test_who_asked_for_a_goals_run_is_not_asked_to_release_its_change(told, monkeypatch, releases, asked):
    from app.services.objective_review_eligibility import OBJECTIVE_RUN_MARKER
    from app.workflows import execution_engine_runtime
    monkeypatch.setattr(execution_engine_runtime, "paused_gate_releases_write", lambda _run: releases)
    db = Database()
    stopped(db)
    db.rows["workflow_runs"][0]["parameters"] = {OBJECTIVE_RUN_MARKER: True}
    tell_paused(db, org_id=ORG, run_id=RUN, gate="a:1")
    assert sorted(told) == [(ORG, who, "new") for who in asked]
