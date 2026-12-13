"""The one-option disposition is server-checked from the sealed plan and the catalog, never a fallback."""
from __future__ import annotations

import copy

import pytest

from app.services import objective_single_option
from app.services.objective_single_option import (
    catalog_governed_writes,
    plan_review_disposition,
    sole_option_disposition,
)

ACTION = "freshservice.tickets.update_status"
STEP = "sla-approved-status-update"


def _run(**overrides):
    run = {
        "status": "running",
        "approval_status": "approved",
        "parameters": {"_core_objective_environment": "env-1"},
        "definition_snapshot": {
            "steps": [
                {"id": "sla-ticket-context", "type": "invoke_tool", "config": {"action": "freshservice.tickets.get"}},
                {"id": "sla-ticket-activities", "type": "invoke_tool",
                 "config": {"action": "freshservice.tickets.activities"}},
                {"id": "sla-rescue-analyze", "type": "agent", "config": {}},
                {"id": STEP, "type": "invoke_tool", "config": {"action": ACTION}},
            ],
            "_core_objective_binding": {"version": 1, "action": ACTION, "arguments": {"ticket_id": "1"},
                                        "scope": {"org_id": "org-1", "objective_id": "obj-1",
                                                  "revision_id": "rev-1", "play_key": "sla-rescue"}},
        },
    }
    definition = run["definition_snapshot"]
    definition["_core_objective_binding"]["review"] = plan_review_disposition(definition, ACTION)
    run.update(overrides)
    return run


def test_the_catalog_offers_one_freshservice_write_and_several_elsewhere():
    assert catalog_governed_writes(ACTION) == frozenset({ACTION})
    for multi in ("hubspot.contacts.update", "salesforce.leads.update", "slack.post_message", "apollo.sequences.add"):
        assert len(catalog_governed_writes(multi)) >= 2, multi


def test_the_sole_sla_write_is_not_applicable_for_review():
    sealed = {
        "nexusReview": "not_applicable", "revisionId": "rev-1", "playKey": "sla-rescue",
        "reason": "no_qualifying_shortlist", "basis": "frozen_sla_play_sole_governed_write", "stepKey": STEP, "action": ACTION,
        "catalogOptions": [ACTION],
    }
    run = _run()
    assert run["definition_snapshot"]["_core_objective_binding"]["review"] == sealed
    assert sole_option_disposition(run, STEP, ACTION) == sealed


def _plan(run):
    return run["definition_snapshot"]


def _resealed(mutate):
    """A plan changed before preparation, then sealed by the server as preparation would."""
    run = _run()
    definition = _plan(run)
    del definition["_core_objective_binding"]["review"]
    mutate(definition)
    review = plan_review_disposition(definition, ACTION)
    if review is not None:
        definition["_core_objective_binding"]["review"] = review
    return run


def _other_play(definition):
    definition["_core_objective_binding"]["scope"]["play_key"] = "stale-ticket-recovery"


def _write_only(definition):
    definition["steps"] = [s for s in definition["steps"] if s["id"] == STEP]


def _extra_read(definition):
    definition["steps"].insert(0, {"id": "sla-extra", "type": "invoke_tool",
                                   "config": {"action": "freshservice.tickets.list"}})


def _renamed_write(definition):
    definition["steps"][3]["id"] = "write-1"


@pytest.mark.parametrize("mutate", [_other_play, _write_only, _extra_read, _renamed_write])
def test_an_unrelated_one_option_objective_seals_nothing_and_stays_refused(mutate):
    """One Freshservice write and no catalog alternative, but not the frozen SLA Play and plan."""
    run = _resealed(mutate)
    assert "review" not in _plan(run)["_core_objective_binding"]
    step = next(s for s, a in objective_single_option.governed_write_steps(_plan(run)))
    assert sole_option_disposition(run, step, ACTION) is None


def test_a_reviewable_plan_seals_nothing():
    assert plan_review_disposition(_with_second_write()["definition_snapshot"], ACTION) is None
    assert plan_review_disposition(_vendor_with_alternatives()["definition_snapshot"],
                                   "hubspot.contacts.update") is None


def _unsealed():
    run = _run()
    del run["definition_snapshot"]["_core_objective_binding"]["review"]
    return run


def _other_revision():
    run = _run()
    run["definition_snapshot"]["_core_objective_binding"]["scope"]["revision_id"] = "rev-2"
    return run


def _tampered():
    run = _run()
    run["definition_snapshot"]["_core_objective_binding"]["review"]["stepKey"] = "sla-ticket-context"
    return run


def test_a_catalog_that_gained_a_second_write_fails_closed(monkeypatch):
    run = _run()
    monkeypatch.setattr(objective_single_option, "catalog_governed_writes",
                        lambda action: frozenset({action, "freshservice.tickets.add_note"}))
    assert sole_option_disposition(run, STEP, ACTION) is None


def _with_second_write():
    run = _run()
    run["definition_snapshot"]["steps"].append(
        {"id": "notify-1", "type": "invoke_tool", "config": {"action": "slack.post_message"}})
    return run


def _vendor_with_alternatives():
    run = _run()
    run["definition_snapshot"]["steps"][3]["config"]["action"] = "hubspot.contacts.update"
    run["definition_snapshot"]["_core_objective_binding"]["action"] = "hubspot.contacts.update"
    return run


@pytest.mark.parametrize(("case", "run", "step", "action"), [
    ("second governed write in the plan", _with_second_write(), STEP, ACTION),
    ("vendor has alternative writes", _vendor_with_alternatives(), STEP, "hubspot.contacts.update"),
    ("another step", _run(), "sla-ticket-context", ACTION),
    ("no step identity", _run(), None, ACTION),
    ("another action", _run(), STEP, "freshservice.tickets.get"),
    ("not approved", _run(approval_status="pending_approval"), STEP, ACTION),
    ("not running", _run(status="completed"), STEP, ACTION),
    ("not an Objective run", _run(parameters={}), STEP, ACTION),
    ("not prepared", _run(definition_snapshot={"steps": [
        {"id": STEP, "type": "invoke_tool", "config": {"action": ACTION}}]}), STEP, ACTION),
    ("sealed for another action", None, STEP, ACTION),
    ("prepared without the sealed disposition", _unsealed(), STEP, ACTION),
    ("sealed disposition altered", _tampered(), STEP, ACTION),
    ("sealed for another revision", _other_revision(), STEP, ACTION),
    ("no run", None, STEP, ACTION),
])
def test_lineage_is_still_required(case, run, step, action):
    if case == "sealed for another action":
        run = copy.deepcopy(_run())
        run["definition_snapshot"]["_core_objective_binding"]["action"] = "freshservice.tickets.close"
    assert sole_option_disposition(run, step, action) is None, case


def test_preparing_the_sla_plan_seals_the_disposition_under_the_approval_digest():
    from copy import deepcopy

    from app.services import objective_capability_binding as binding
    from app.services.workflow_approval_scope import definition_digest_matches
    from tests.services import test_objective_approved_run_arguments as sla

    candidate = binding.compile_objective_approval_candidate(
        scope=sla.SCOPE, prepared_plan=sla._prepared_plan(), definition=sla._stored_definition())
    compiled, approval = candidate["definition"], candidate["approval_scope"]
    review = compiled["_core_objective_binding"]["review"]
    write_step = next(s["id"] for s in compiled["steps"] if (s.get("config") or {}).get("action") == sla.ACTION)
    assert write_step == "sla-approved-status-update"
    assert review == {
        "nexusReview": "not_applicable", "revisionId": str(compiled["_core_objective_binding"]["scope"]["revision_id"]),
        "playKey": "sla-rescue", "reason": "no_qualifying_shortlist",
        "basis": "frozen_sla_play_sole_governed_write", "stepKey": write_step, "action": sla.ACTION, "catalogOptions": [sla.ACTION],
    }
    assert definition_digest_matches(approval, compiled)
    for tamper in ("drop", "step"):
        changed = deepcopy(compiled)
        if tamper == "drop":
            del changed["_core_objective_binding"]["review"]
        else:
            changed["_core_objective_binding"]["review"]["stepKey"] = "other"
        assert not definition_digest_matches(approval, changed), tamper
    run = {"status": "running", "approval_status": "approved", "definition_snapshot": compiled,
           "parameters": {"approval_scope": approval, "_core_objective_environment": sla.ENV}}
    assert sole_option_disposition(run, write_step, sla.ACTION) == review
