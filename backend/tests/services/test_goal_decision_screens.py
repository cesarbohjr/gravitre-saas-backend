"""What the approval, run and Goal screens are told: whose decision it is, what it changes, and what happened to it."""
import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services import decision_queue_enrichment as queue
from app.services import objective_review_eligibility as rules
from app.services import run_approver_rules
from app.services.objective_progress_read import _confirmed_input
from app.workflows.repository import get_run_rejection

ORG, REQUESTER, REVIEWER, MEMBER, OUTSIDER = "org", "requester", "reviewer", "member", "outsider"
WRITE = "freshservice.tickets.update_status"


class Down:
    def table(self, _name):
        raise RuntimeError("database unavailable")


@pytest.fixture
def store():
    db = MemoryStore()
    for user, role in ((REQUESTER, "owner"), (REVIEWER, "admin"), (MEMBER, "member")):
        db.table("organization_members").insert({"org_id": ORG, "user_id": user, "role": role}).execute()
    return db


def _run(rid="run", goal=True, **over):
    params = {run_approver_rules.SOURCE_KEY: run_approver_rules.SOURCE_SAFE_DEFAULT}
    if goal:
        params[rules.OBJECTIVE_RUN_MARKER] = "production"
    return {"id": rid, "org_id": ORG, "status": "pending_approval", "triggered_by": REQUESTER,
            "approver_roles": ["admin"], "parameters": params, **over}


@pytest.mark.parametrize("viewer,goal_run,own_plain_run", [
    (REVIEWER, True, True), (REQUESTER, False, True), (MEMBER, False, False), (OUTSIDER, False, False)])
def test_the_queue_says_who_may_approve_each_run(store, viewer, goal_run, own_plain_run):
    # Asking for a Goal change never lets someone approve it; other runs keep their own rule.
    runs = [_run("goal"), _run("plain", goal=False), _run("moved", status="running")]
    assert rules.viewer_can_approve_listed(store, ORG, runs, viewer) == {"goal": goal_run, "plain": own_plain_run}


def test_the_queue_agrees_with_the_run_page_for_every_goal_run_and_person(store):
    store.table("run_approvals").insert({"run_id": "two", "approver_id": REVIEWER, "status": "approved"}).execute()
    for run in (_run("one"), _run("two", required_approvals=2)):
        for viewer in (REVIEWER, REQUESTER, MEMBER, OUTSIDER):
            assert rules.viewer_can_approve_listed(store, ORG, [run], viewer)[run["id"]] is rules.viewer_can_approve(store, ORG, run, viewer)


def test_an_unknown_answer_is_left_out_and_never_fails_the_queue(store):
    assert rules.viewer_can_approve_listed(Down(), ORG, [_run()], REVIEWER) == {}
    assert rules.viewer_can_approve_listed(store, ORG, [_run()], None) == {}
    assert rules.outdated_runs(Down(), ORG, [{**_run(), "definition_snapshot": {}}, _run("other")]) == set()


def test_only_a_waiting_goal_run_whose_plan_changed_is_out_of_date(store, monkeypatch):
    seen = []

    def current(_client, _org, run, **_):
        seen.append((run["id"], run["definition_snapshot"]))
        return run["id"] != "old"

    monkeypatch.setattr(rules, "objective_revision_current", current)
    store.table("workflow_runs").insert({"id": "old", "org_id": ORG, "definition_snapshot": {"rev": 1}}).execute()
    runs = [_run("old"), _run("new", definition_snapshot={"rev": 2}), _run("plain", goal=False), _run("done", status="completed"),
            _run("unreadable")]
    assert rules.outdated_runs(store, ORG, runs) == {"old"}
    # The saved definition is read when the caller didn't have it; a run it can't be read for isn't judged.
    assert sorted(seen) == [("new", {"rev": 2}), ("old", {"rev": 1})]


def test_people_are_named_by_the_id_they_sign_in_with():
    db = MemoryStore()
    for row in ({"id": "row-1", "auth_user_id": "sign-in-1", "full_name": "Ana Ruiz", "email": "x@example.test"},
                {"id": "row-2", "auth_user_id": "sign-in-2", "full_name": "", "email": "sam.lee@example.test"},
                {"id": "old-row", "auth_user_id": None, "full_name": "Kim Older", "email": ""}):
        db.table("users").insert(row).execute()
    assert queue.member_labels(db, {"sign-in-1", "sign-in-2", "old-row", "nobody", ""}) == {
        "sign-in-1": "Ana Ruiz", "sign-in-2": "Sam Lee", "old-row": "Kim Older"}
    assert queue.member_labels(Down(), {"sign-in-1"}) == {}


def test_a_planned_write_shows_its_values_and_names_what_an_earlier_step_supplies():
    rows = queue._step_rows({"steps": [
        {"id": "read", "type": "invoke", "config": {"action": "freshservice.tickets.get", "params": {"ticket_id": 4242}}},
        {"id": "write", "type": "invoke", "config": {"action": WRITE, "params": {"ticket_id": 4242, "status": 4, "note": "draft"},
                                                    "param_sources": {"note": {"step": "read"}}}}]})
    read, write = rows
    assert "arguments" not in read
    assert write["arguments"] == {"ticket_id": 4242, "status": 4} and write["inputs_from_steps"] == ["note"]


def test_a_rejection_keeps_its_newest_reason_and_stays_in_its_workspace():
    db = MemoryStore()
    for org, at, why in ((ORG, "2026-01-01T00:00:00Z", "first"), (ORG, "2026-01-02T00:00:00Z", "Wrong ticket"),
                         ("elsewhere", "2026-01-03T00:00:00Z", "not yours")):
        db.table("run_approvals").insert({"org_id": org, "run_id": "run", "approver_id": REVIEWER, "status": "rejected",
                                          "comment": why, "created_at": at}).execute()
    assert get_run_rejection(db, ORG, "run")["comment"] == "Wrong ticket"
    assert get_run_rejection(db, ORG, "another") is None and get_run_rejection(Down(), ORG, "run") is None


BINDING = {"record_id": 4242, "target_status": 4, "action": WRITE, "scope": {"play_key": "sla"}}


@pytest.mark.parametrize("binding,revision,shown", [
    (BINDING, "rev", {"playKey": "sla", "action": WRITE, "ticketId": 4242, "status": 4}),
    (BINDING, "newer", None), ({**BINDING, "target_status": None}, "rev", None), (None, "rev", None)])
def test_the_chosen_ticket_is_shown_only_for_the_plan_on_screen(binding, revision, shown):
    goal = {"plan": {"id": "rev", "estimated_impact": {"capabilityInputBinding": binding}}}
    assert _confirmed_input(goal, {"revisionId": revision}) == shown


def test_steps_that_send_or_let_an_agent_decide_are_never_listed_as_only_reading():
    steps = [{"name": "Email", "type": "email_send"}, {"name": "Post", "node_type": "slack_post_message"},
             {"name": "Hook", "type": "webhook_post"}, {"name": "Decide", "type": "agent"},
             {"name": "Look", "type": "connector", "config": {"tool_action": "freshservice.tickets.get"}}]
    rows = queue._step_rows({"steps": steps})
    assert [r["access"] for r in rows] == ["write", "write", "write", "read", "read"]
    assert [bool(r.get("may_change")) for r in rows] == [False, False, False, True, False]
    # A Goal run's one write is fixed in advance, so its analysis step can't add another.
    assert not any(r.get("may_change") for r in queue._step_rows({"steps": steps, "_core_objective_binding": {"action": "x"}}))


def test_one_list_reads_each_goal_once(store, monkeypatch):
    import app.services.objective_capability_composer as composer
    reads = []
    monkeypatch.setattr(composer, "load_objective", lambda _c, _o, goal: reads.append(goal) or {"plan": {"id": "now"}})
    runs = [{**_run(str(i)), "definition_snapshot": {"_core_objective_binding": {"scope": {
        "org_id": ORG, "objective_id": "goal", "revision_id": rev}}}} for i, rev in enumerate(["now", "old", "now"])]
    assert rules.outdated_runs(store, ORG, runs) == {"1"}
    assert reads == ["goal"]
