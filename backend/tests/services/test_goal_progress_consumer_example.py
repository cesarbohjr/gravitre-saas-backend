"""Pins the consumer example in docs/delivery/goal-progress-read-contract.md.

Three cases for one Freshservice ticket action (the recipe owes five
measurements): partial measurement, terminal no-credit, fully credited. Each
case runs the real ``credit_objective_results`` over ledger-shaped rows and
must equal the doc's "after" block. The assistant read must carry the same
state fields and never ``revisionId``.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.outcome_packs.registry import recipes_for_action
from app.services import objective_progress_read as read
from app.services.objective_outcome_receipts import credit_objective_results
from app.services.play_outcome_measurement import claim_key

GOAL, RUN, ACTION = "goal-1", "run-1", "freshservice.tickets.update_status"
# The approved original source bound on the receipt; a credited decision measured exactly this source.
SOURCE = {"connector_id": "qa-freshservice", "environment": "production", "account": "fixture-msp", "record_id": "42"}
RECEIPT = {"receiptId": "receipt-1", "runId": RUN, "action": ACTION, "source": SOURCE}
(_PACK, RECIPE), = recipes_for_action(ACTION)
CANDIDATE = {"recipe_key": RECIPE.key, "system": "freshservice", "record_type": "ticket", "record_id": "42"}
VALUES = {"tickets_resolved": 1, "tickets_resolved_within_sla": 1, "tickets_rescued": 1, "mttr": 240, "mtta": 15}

STATE_FIELDS = ("attributedToObjective", "actionsAwaitingVerification", "measurementsAwaitingVerification",
                "measurementsClosedWithoutCredit", "verifiedWithoutReceipt")


def _action() -> dict[str, Any]:
    return {"id": "act-1", "workflow_run_id": RUN, "metadata": {
        "objective_id": GOAL, "verification_state": "ACTIONED", "governed_receipt": RECEIPT,
        "source_record_candidates": [CANDIDATE]}}


def _decision(metric: str, state: str = "VERIFIED SUCCESS") -> dict[str, Any]:
    ck = claim_key(metric, CANDIDATE["system"], CANDIDATE["record_type"], CANDIDATE["record_id"])
    meta = {"verification_state": state, "verified_from_actioned_outcome_id": "act-1", "decision_key": f"act-1|{ck}",
            "claim_key": ck, "metric_key": metric, "objective_id": GOAL}
    if state == "VERIFIED SUCCESS":
        meta.update(counted_in_total=True, delta_value=VALUES[metric], governed_receipt=RECEIPT,
                    measurement_source=SOURCE)
    return {"id": f"d-{metric}", "workflow_run_id": RUN, "metadata": meta}


CASES = {
    # 4 of 5 measurements verified; mtta has no decision yet.
    "partial": (
        [_decision(m) for m in ("tickets_resolved", "tickets_resolved_within_sla", "tickets_rescued", "mttr")],
        {"attributedToObjective": {"tickets_resolved": 1.0, "tickets_resolved_within_sla": 1.0,
                                   "tickets_rescued": 1.0, "mttr": 240.0},
         "actionsAwaitingVerification": 1, "measurementsAwaitingVerification": 1,
         "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": 0},
    ),
    # The window closed: mtta INCONCLUSIVE, within-SLA failed. Nothing pending, two final no-credit.
    "terminal_no_credit": (
        [_decision(m) for m in ("tickets_resolved", "tickets_rescued", "mttr")]
        + [_decision("tickets_resolved_within_sla", "VERIFIED FAILURE"), _decision("mtta", "INCONCLUSIVE")],
        {"attributedToObjective": {"tickets_resolved": 1.0, "tickets_rescued": 1.0, "mttr": 240.0},
         "actionsAwaitingVerification": 0, "measurementsAwaitingVerification": 0,
         "measurementsClosedWithoutCredit": 2, "verifiedWithoutReceipt": 0},
    ),
    # Every required measurement verified and credited.
    "fully_credited": (
        [_decision(m) for m in VALUES],
        {"attributedToObjective": {k: float(v) for k, v in VALUES.items()},
         "actionsAwaitingVerification": 0, "measurementsAwaitingVerification": 0,
         "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": 0},
    ),
}


def test_recipe_still_owes_the_five_measurements_the_example_uses():
    assert sorted(c.metric_key for c in RECIPE.contributions) == sorted(VALUES)


@pytest.mark.parametrize("case", CASES)
def test_example_after_values(case):
    decisions, expected = CASES[case]
    credit = credit_objective_results([_action(), *decisions], GOAL)
    assert {k: credit[k] for k in STATE_FIELDS} == expected


@pytest.mark.parametrize("evidence", ["receipt_without_source", "other_measured_account", "no_measured_source"])
def test_example_credit_requires_the_approved_source(evidence):
    """The fully credited example earns nothing when the source evidence is missing or does not match."""
    decisions, _expected = CASES["fully_credited"]
    action = _action()
    if evidence == "receipt_without_source":
        bare = {k: v for k, v in RECEIPT.items() if k != "source"}
        action["metadata"]["governed_receipt"] = bare
        decisions = [{**d, "metadata": {**d["metadata"], "governed_receipt": bare}} for d in decisions]
    elif evidence == "other_measured_account":
        decisions = [{**d, "metadata": {**d["metadata"], "measurement_source": {**SOURCE, "account": "other-msp"}}}
                     for d in decisions]
    else:
        decisions = [{**d, "metadata": {k: v for k, v in d["metadata"].items() if k != "measurement_source"}}
                     for d in decisions]
    credit = credit_objective_results([action, *decisions], GOAL)
    assert {k: credit[k] for k in STATE_FIELDS} == {
        "attributedToObjective": {}, "actionsAwaitingVerification": 0, "measurementsAwaitingVerification": 0,
        "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": len(VALUES)}


@pytest.mark.parametrize("case", CASES)
def test_assistant_carries_the_same_states_and_never_the_revision(case, monkeypatch):
    decisions, expected = CASES[case]
    credit = credit_objective_results([_action(), *decisions], GOAL)
    # Keep the actual shared REST/Chat/Voice projection and authorization gate.
    # Only its upstream measured ledger is supplied as a deterministic fixture.
    from app.outcome_packs.memory_store import MemoryStore
    from app.services import objective_capability_composer as composer
    from uuid import UUID

    org, actor, objective, env, revision, wrong_org = [str(UUID(int=i)) for i in range(1, 7)]
    store = MemoryStore()
    store.table("organization_members").insert({"org_id": org, "user_id": actor, "role": "member"}).execute()
    store.table("environments").insert({"org_id": org, "id": env, "name": "production", "is_active": True}).execute()
    store.table("goals").insert({"org_id": org, "id": objective, "category": composer.GOAL_CATEGORY,
                                 "success_metrics": {"contract": {"environmentId": env}}}).execute()
    store.table("goal_plans").insert({"org_id": org, "goal_id": objective, "id": revision,
                                      "estimated_impact": {"environmentId": env, "revision": 1}}).execute()
    measured = {
        "objectiveId": objective, "statement": "Rescue SLA tickets", "status": "active",
        "metricKey": "tickets_resolved_within_sla", "target": 10, "period": "month", "current": None,
        "currentStatus": None, "remaining": None, "metrics": [], "plan": [], "planHistory": [],
        "truthRule": "x", "revisionId": revision, **{k: credit[k] for k in STATE_FIELDS}}

    def ledger(client, org_id, goal_id):
        assert (client, org_id, goal_id) == (store, org, objective)
        return dict(measured)

    monkeypatch.setattr(composer, "objective_progress", ledger)
    signed_in = read.read_objective_progress(store, org, "production", objective)
    assert signed_in["revisionId"] == revision
    spoken = read.assistant_objective_progress(store, org_id=org, environment_name="production",
                                               actor_id=actor, conversation_id="c", turn_id="t",
                                               objective_id=objective)
    assert {k: spoken[k] for k in STATE_FIELDS} == {k: signed_in[k] for k in STATE_FIELDS} == expected
    assert spoken["primaryMeasurement"] == signed_in["primaryMeasurement"] == {
        "value": None, "status": None, "currency": None, "scope": None, "window": None,
        "supportingMetricsAreTargetEvidence": True, "executionAuthorized": False,
    }
    assert "revisionId" not in spoken and "plan" not in spoken and "planHistory" not in spoken
    assert set(spoken["resultStates"]) == {*STATE_FIELDS, "current"}
    for scope_org, scope_env, refusal in ((wrong_org, "production", read.ACTOR_NOT_AUTHORIZED),
                                            (org, "staging", read.NOT_FOUND)):
        denied = read.assistant_objective_progress(store, org_id=scope_org, environment_name=scope_env,
            actor_id=actor, conversation_id="c", turn_id="t", objective_id=objective)
        assert denied["refusal"] == refusal and "primaryMeasurement" not in denied


def test_duplicate_and_cross_run_decisions_cannot_add_credit_or_clear_pending():
    from copy import deepcopy
    decision = _decision("tickets_resolved")
    duplicate = deepcopy(decision)
    duplicate["id"] = "replayed"
    forged = deepcopy(_decision("mtta"))
    forged["workflow_run_id"] = "another-run"
    out = credit_objective_results([_action(), decision, duplicate, forged], GOAL)
    assert out["attributedToObjective"] == {"tickets_resolved": 1.0}
    assert out["measurementsAwaitingVerification"] == 4
