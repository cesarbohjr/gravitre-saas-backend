"""What a budget move takes from the briefing that offered it, and when it isn't offered any more. Everything here is made up."""
from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.routers import plays
from app.services import recommendation_heuristics_service as heuristics
from app.services.briefing_run_inputs import ALREADY_STARTED, MOVE_BUDGET, BriefingOptionUnavailable, briefing_run_inputs, start_id, take_failed_start, with_ways_to_start
from app.workflows import repository
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG, NOW = "00000000-0000-4000-8000-00000000c0de", datetime(2027, 1, 2, 12, tzinfo=UTC)
LINKED = [{"id": "c1", "type": "google_ads", "vendor": "google_ads", "status": "active"}, {"id": "c2", "type": "hubspot", "vendor": "hubspot", "status": "active"}]
TAKEN = {"FROM_CAMPAIGN_ID": "11", "TO_CAMPAIGN_ID": "22", "DAILY_AMOUNT": 14.5}


def saved(key, *, days=0, first="move_budget", amount=435.0, moves=True):
    made = (NOW - timedelta(days=days)).isoformat()
    option = {"id": MOVE_BUDGET, "play_key": MOVE_BUDGET, "kind": "move_budget", "moves": [{"from": "11", "to": "22", "amount": amount, "currency": "USD"}] if moves else []}
    return {"id": key, "org_id": ORG, "status": "completed", "created_at": made, "results": {"briefing": {
        "generated_at": made, "coverage": {"areas": [{"area": "sales", "state": "read", "apps": [{"connector": c["id"], "app": c["vendor"], "label": c["vendor"], "state": "read"} for c in LINKED]}]},
        "metrics": [], "findings": [], "recommendations": [], "limits": [],
        "marketing_to_sales": {"first": first, "options": [option], "apps": ["google_ads", "hubspot"], "text": []}}}}


def company(*sweeps, runs=()):
    db = FakeSupabaseDB(range_filters=True)
    db.tables["intelligence_overview_sweeps"] = list(sweeps)
    db.tables["workflow_runs"] = [{"id": f"r{n}", "org_id": ORG, "status": status, "created_at": (NOW - timedelta(days=60)).isoformat(),
                                   "completed_at": None if days is None else (NOW - timedelta(days=days)).isoformat(),
                                   "parameters": {"play": {"key": MOVE_BUDGET}, "FROM_CAMPAIGN_ID": campaign, "TO_CAMPAIGN_ID": "99"}}
                                  for n, (days, status, campaign) in enumerate(runs)]
    return db


@pytest.fixture(autouse=True)
def linked(monkeypatch):
    def now_linked(apps):
        monkeypatch.setattr(heuristics, "load_connected_connectors", lambda _c, _o, unread: unread.append("connectors") or [] if apps is None else apps)

    now_linked(LINKED)
    return now_linked


def inputs(db, key="b2", org=ORG):
    return briefing_run_inputs(db, org, key, MOVE_BUDGET, now=NOW)


def test_the_campaigns_and_a_days_amount_come_from_the_newest_briefing():
    assert inputs(company(saved("b1", days=2), saved("b2"))) == TAKEN
    assert inputs(company(saved("b2", amount=434.99)))["DAILY_AMOUNT"] == 14.49  # Never more than was offered.


@pytest.mark.parametrize("db, key, apps", [
    (company(saved("b1", days=2), saved("b2")), "b1", LINKED),
    (company(saved("b2")), "someone-elses", LINKED),
    (company(saved("b2")), None, LINKED),
    (company(saved("b2", days=8)), "b2", LINKED),
    (company(saved("b2", first="no_change")), "b2", LINKED),
    (company(saved("b2", moves=False)), "b2", LINKED),
    (company(saved("b2", amount=0.2)), "b2", LINKED),
    (company(saved("b2")), "b2", LINKED[1:]),
    (company(), "b2", LINKED),
], ids=["an-older-one", "not-theirs", "none-named", "a-week-old", "not-put-first", "no-move", "too-small", "ads-app-removed", "no-briefing"])
def test_what_the_latest_briefing_does_not_offer_is_not_started(linked, db, key, apps):
    linked(apps)
    with pytest.raises(BriefingOptionUnavailable):
        inputs(db, key)


def test_another_workspaces_briefing_is_not_found():
    with pytest.raises(BriefingOptionUnavailable):
        inputs(company(saved("b2")), org="00000000-0000-4000-8000-0000000000ff")


@pytest.mark.parametrize("days, status, campaign, said", [
    (3, "completed", "11", "on December 30. Its result can be counted from January 27"),
    (3, "verification_inconclusive", "22", "already moved"),
    (None, "pending_approval", "11", "already waiting for approval"), (None, "awaiting_approval", "33", "already waiting for approval"),
    (None, "running", "33", "has not finished yet"), (None, "flagged_for_review", "11", "has not finished yet"),
    (3, "failed", "11", None), (3, "cancelled", "11", None), (29, "completed", "11", None), (3, "completed", "33", None),
], ids=["moved", "perhaps-moved", "waiting-to-start", "another-waiting-to-write", "under-way", "left-open", "refused", "cancelled", "long-ago", "other-campaigns"])
def test_a_campaign_is_not_moved_again_before_the_last_move_can_be_counted(days, status, campaign, said):
    """All were asked for 60 days ago: what counts is when the move was made."""
    db = company(saved("b2"), runs=[(days, status, campaign)])
    if status == "cancelled":  # One that had already moved the budget still counts.
        db.tables["workflow_steps"] = [{"org_id": ORG, "run_id": "r0", "step_index": n, "step_type": kind, "status": "completed"} for n, kind in enumerate(("invoke_tool", "approval", "invoke_tool"))]
        with pytest.raises(BriefingOptionUnavailable, match="can be counted from"):
            inputs(db)
        db.tables["workflow_steps"][2]["status"] = "pending"
    if said is None:
        assert inputs(db) == TAKEN
    else:
        with pytest.raises(BriefingOptionUnavailable, match=said):
            inputs(db)


def found(**rows):
    """The briefing as it is shown, with these rows in the database."""
    db = company(saved("b2"), runs=rows.pop("runs", ()))
    db.tables.update(rows)
    shown = {"sweep_id": "b2", **db.tables["intelligence_overview_sweeps"][0]["results"]["briefing"],
             "recommendations": [{"finding_id": "a", "goal": {"play": MOVE_BUDGET}}, {"finding_id": "b", "goal": {"text": "Another"}}, {"finding_id": "c", "goal": None}]}
    made = with_ways_to_start(db, ORG, shown)
    assert [r.get("start") for r in made["recommendations"][1:]] == [None, None]
    return made["recommendations"][0].get("start")


def test_the_briefing_says_where_a_move_can_be_asked_for():
    mine = {"org_id": ORG, "environment_name": "production", "play_key": MOVE_BUDGET, "status": "ready", "id": "i"}
    listing = {"slug": f"growth-pipeline-play-{MOVE_BUDGET}", "status": "published", "visibility": "public"}
    assert found(play_installations=[mine]) == {"play": MOVE_BUDGET}
    assert found(marketplace_assets=[listing]) == {"listing": listing["slug"]}
    for other in ({"play_installations": [{**mine, "org_id": "another"}]}, {"play_installations": [{**mine, "environment_name": "staging"}]},
                  {"marketplace_assets": [{**listing, "status": "draft"}]}, {}):
        assert found(**other) is None  # Nothing to ask with, so nothing is offered but the goal.


def test_a_move_that_is_waiting_or_not_counted_yet_is_explained_and_not_offered_again(monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setitem(globals(), "NOW", now)
    mine = {"org_id": ORG, "environment_name": "production", "play_key": MOVE_BUDGET, "status": "ready", "id": "i"}
    assert "can be counted from" in found(play_installations=[mine], runs=[(3, "completed", "11")])["waiting"]
    assert "waiting for approval" in found(play_installations=[mine], runs=[(None, "pending_approval", "11")])["waiting"]


def test_a_briefing_that_was_used_or_is_old_says_so_instead_of_offering_it_again(monkeypatch):
    now = datetime.now(UTC)
    mine = {"org_id": ORG, "environment_name": "production", "play_key": MOVE_BUDGET, "status": "ready", "id": "i"}
    begun = lambda status, runs, briefing="b2": {"id": start_id(ORG, briefing, MOVE_BUDGET), "org_id": ORG, "status": status, "workflow_run_ids": runs}  # noqa: E731
    monkeypatch.setitem(globals(), "NOW", now)
    for row in (begun("awaiting_approval", ["r"]), begun("running", []), begun("failed", ["r"])):
        assert found(play_installations=[mine], play_runs=[row]) == {"waiting": ALREADY_STARTED}
    for row in (begun("failed", []), begun("awaiting_approval", ["r"], "b1")):  # Nothing was made, or it was another briefing's.
        assert found(play_installations=[mine], play_runs=[row]) == {"play": MOVE_BUDGET}
    monkeypatch.setitem(globals(), "NOW", now - timedelta(days=8))
    assert "over a week old" in found(play_installations=[mine])["waiting"]


def test_a_start_that_failed_before_a_run_was_made_is_taken_up_once():
    db, row = FakeSupabaseDB(), {"id": "p", "org_id": ORG, "status": "running", "workflow_run_ids": []}
    db.tables["play_runs"] = [{**row, "status": "failed", "workflow_run_ids": "{}"}]  # As PostgREST compares an empty list.
    assert [take_failed_start(db, ORG, row), take_failed_start(db, ORG, row)] == [True, False]
    db.tables["play_runs"] = [{**row, "status": "failed", "workflow_run_ids": "{r}"}]
    assert take_failed_start(db, ORG, row) is False


@pytest.mark.parametrize("bound, named, action, refused", [
    (MOVE_BUDGET, None, "googleads.campaigns.update_budget_split", True), (MOVE_BUDGET, "another", "google_ads.campaigns.update_budget_split", True),
    (None, MOVE_BUDGET, "gmail.send", True), (None, None, "googleads.campaigns.update_budget_split", False),
    ("stalled-deal-recovery", None, "googleads.campaigns.update_budget_split", False), (None, "stalled-deal-recovery", "gmail.send", False),
], ids=["play-not-named", "named-as-another", "named-in-the-values", "their-own-workflow", "another-play", "no-such-step"])
def test_no_other_way_starts_this_play(monkeypatch, bound, named, action, refused):
    """Where every new run is made, whether a button, the API, a schedule, an event or a repeat asked for it."""
    monkeypatch.setattr("app.billing.entitlement_service.assert_org_can_start_work", lambda *_a, **_k: None)
    monkeypatch.setattr("app.plays.workflow_bindings.stored_play_binding", lambda *_a, **_k: {"key": bound} if bound else None)
    monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", lambda *_a, **_k: True)
    db = FakeSupabaseDB()
    values = {**TAKEN, "DAILY_AMOUNT": 9999.0, **({"play": {"key": named}} if named else {})}
    make = lambda **more: repository.create_execute_run(db, ORG, "w", "u", {"steps": [{"id": "s", "config": {"action": action}}]}, values, "h",  # noqa: E731
                                                        "pending_approval", "pending_approval", 1, ["admin"], event_run_id="r1", **more)
    if refused:
        with pytest.raises(HTTPException) as no:
            make()
        assert no.value.status_code == 422 and not db.tables.get("workflow_runs")
        make(from_briefing=True)
    else:
        make()
    assert len(db.tables["workflow_runs"]) == 1


def test_the_public_start_cannot_say_it_comes_from_a_briefing():
    from app.routers import workflows

    assert "from_briefing" not in inspect.signature(workflows.execute_workflow).parameters
    assert not {"from_briefing", "fromBriefing"} & {n for k, f in workflows.ExecuteRequest.model_fields.items() for n in (k, f.alias)}


def test_an_amount_in_a_currency_without_cents_is_whole():
    yen = saved("b2", amount=43500)
    yen["results"]["briefing"]["marketing_to_sales"]["options"][0]["moves"][0]["currency"] = "JPY"
    assert inputs(company(yen))["DAILY_AMOUNT"] == 1450
    yen["results"]["briefing"]["marketing_to_sales"]["options"][0]["moves"][0]["amount"] = 43520
    assert inputs(company(yen))["DAILY_AMOUNT"] == 1450


def test_a_briefing_is_shown_even_when_that_cannot_be_told():
    class Down:
        def table(self, _name):
            raise RuntimeError("down")

    shown = {**saved("b2")["results"]["briefing"], "recommendations": [{"goal": {"play": MOVE_BUDGET}}]}
    assert with_ways_to_start(Down(), ORG, shown) == shown


STEPS = [{"id": "read", "config": {"action": "googleads.campaigns.get_budget_split"}}, {"id": "move", "config": {"action": "googleads.campaigns.update_budget_split"}}]


@pytest.mark.parametrize("change, code", [
    ({}, None), ({"play_key": "stalled-deal-recovery"}, 422), ({"role": "member"}, 403), ({"environment": "staging"}, 422), ({"claim": object()}, 422),
    ({"steps": STEPS[:1]}, 422), ({"steps": []}, 422), ({"unread": True}, 503), ({"briefing": None}, 422),
], ids=["started", "another-play", "a-member", "staging", "a-goals-plan", "no-write-step", "nothing-installed", "apps-unknown", "no-briefing"])
def test_who_may_start_it_and_where(monkeypatch, linked, change, code):
    how = {"play_key": MOVE_BUDGET, "role": "admin", "environment": "production", "claim": None, "steps": STEPS, "unread": False, "briefing": "b2", **change}
    monkeypatch.setattr(plays, "get_workflow_def", lambda *_: {"definition": {"steps": how["steps"]}})
    linked(None if how["unread"] else LINKED)
    fresh = saved("b2")
    fresh["results"]["briefing"]["generated_at"] = datetime.now(UTC).isoformat()
    body = plays.RunPlayRequest(installationId="i", **({"briefingId": how["briefing"]} if how["briefing"] else {}))
    ask = lambda: plays._inputs_from_briefing(company(fresh), ORG, how["role"], how["environment"], how["play_key"], body, how["claim"], [{"workflowId": "w"}])  # noqa: E731
    if code is None:
        assert ask() == TAKEN
    else:
        with pytest.raises(HTTPException) as refused:
            ask()
        assert refused.value.status_code == code
