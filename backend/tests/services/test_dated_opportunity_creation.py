"""Source-dated count evidence uses the canonical receipt and approval join."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from app.marketplace.schemas import RecipeContributionConfig
from app.outcome_packs.registry import get_recipe
from app.services import objective_capability_composer as composer
from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.play_outcome_measurement import evaluate_contribution, measure_actioned_row
from tests.services.test_m1_dated_receipt_pace import pace
from tests.services.test_objective_performance_intelligence import fixture, add_result, add_plan, NOW, ORG, OBJ, ENV


@pytest.mark.parametrize("recipe_key,create,update,source", [
    ("crm-deal-progress", "hubspot.deals.create", "hubspot.deals.update",
     {"current": {"evidence": {"stage_outcome": "open", "createdate": "2026-12-14T12:00:00Z"}}}),
    ("salesforce-opportunity-progress", "salesforce.opportunities.create", "salesforce.opportunities.update",
     {"current": {"opportunity": {"IsWon": False, "IsClosed": False, "CreatedDate": "2026-12-14T12:00:00Z"}}}),
])
def test_registered_creation_date_is_not_inferred_for_updates_or_unbound_reads(recipe_key, create, update, source):
    _, recipe = get_recipe(recipe_key)
    contribution = next(c for c in recipe.contributions if c.metric_key == "opportunities_created")
    result = evaluate_contribution(contribution, source, authority_action=create)
    assert result.decision == "success" and result.effective_date == "2026-12-14"
    for action in (update, None, "other.create"):
        rolling = evaluate_contribution(contribution, source, authority_action=action)
        assert rolling.decision == "success" and rolling.effective_date is None


def test_action_scoped_date_cannot_relax_currency_verification():
    with pytest.raises(ValueError):
        RecipeContributionConfig(metric_key="won_revenue", currency_field="current.currency",
                                 effective_date_field="current.date", effective_date_actions=["crm.create"])


def count_fixture(action_kind, day):
    db, contract = fixture()
    contract.update(metricKey="opportunities_created", unit="count", sourceSystem="hubspot",
                    verificationRecipe="crm-deal-progress", definition="Opportunities created",
                    target={"value": 100, "period": "month", "window": {
                        "kind": "dated", "timezone": "UTC", "start": "2026-12-01", "end": "2026-12-31"}})
    db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()
    _, run, receipt_id = add_result(db, contract, 1, dated=True)
    actions = [r for r in db.rows("intelligence_outcome_events") if r["metadata"].get("verification_state") == "ACTIONED"]
    assert len(actions) == 1
    parent = actions[0]
    db.tables["intelligence_outcome_events"] = actions
    source = parent["metadata"]["governed_receipt"]["source"]
    action = "hubspot.deals." + action_kind
    if action_kind == "create":
        fields = {k: source[k] for k in ("connector_id", "environment", "account")}
        db.table("write_invoke_idempotency").update({
            "invoke_action": action, "verified_record_id": source["record_id"], "verified_record_generation": 1,
            "original_args": {"connector_id": source["connector_id"], RECEIPT_SOURCE_ARG: fields},
        }).eq("id", receipt_id).execute()
    receipt = committed_run_receipt(db, ORG, run, action)
    assert receipt and receipt["source"] == source
    db.table("intelligence_outcome_events").update({"metadata": {
        **parent["metadata"], "governed_receipt": receipt,
    }}).eq("id", parent["id"]).execute()
    parent = next(r for r in db.rows("intelligence_outcome_events") if r["id"] == parent["id"])
    add_plan(db, contract, 99)
    def reader(*_args):
        return {"current": {"evidence": {"stage_outcome": "open", "createdate": day}},
                "measurement_source": source}
    assert not measure_actioned_row(db, ORG, parent, reader=reader, now=NOW).errors
    assert not measure_actioned_row(db, ORG, parent, reader=reader, now=NOW).errors
    outcomes = [r for r in db.rows("intelligence_outcome_events") if r.get("outcome_event") == "play_business_result"
                and r["metadata"].get("metric_key") == "opportunities_created"]
    assert len(outcomes) == 1 and outcomes[0]["metadata"]["verification_state"] == "VERIFIED SUCCESS"
    return db, contract, outcomes[0]


@pytest.mark.parametrize("action,day,eligible", [
    ("create", "2026-12-14T12:00:00Z", True),
    ("create", None, False),
    ("create", "2026-12-01T12:00:00Z", False),
    ("update", "2026-12-14T12:00:00Z", False),
])
def test_dated_count_requires_creation_receipt_and_source_day(action, day, eligible):
    db, _, result = count_fixture(action, day)
    evidence = pace(db)
    if eligible:
        assert result["metadata"]["business_effective_date"] == "2026-12-14"
        assert evidence["measured"] == 1 and evidence["status"] == "behind"
        assert evidence["evidenceCount"] == 1 and evidence == pace(db)
    else:
        assert evidence is None


def test_same_scoped_count_replans_once_then_persists_terminal_verdict(monkeypatch):
    db, contract, _ = count_fixture("create", "2026-12-14T12:00:00Z")
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **kw: {
        "contract": deepcopy(kw["existing_contract"]), "resources": [], "plan": {
            "steps": [{"playKey": key, "status": "ready", "movesPrimary": True,
                       "capabilityVendors": {}, "capabilityActions": {}, "approvals": []} for key in ("b", "a")]}})
    before = composer.load_objective(db, ORG, OBJ)["plan"]
    db.table("goal_plans").update({"estimated_impact": {
        **before["estimated_impact"], "planned_at": NOW.isoformat(),
    }}).eq("id", before["id"]).execute()
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 1
    next_plan = composer.load_objective(db, ORG, OBJ)["plan"]
    assert next_plan["estimated_impact"]["reason"] == "below_target"
    assert next_plan["estimated_impact"]["environmentId"] == ENV
    assert next_plan["estimated_impact"]["predecessorId"] == before["id"]
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    after = datetime(2027, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(composer, "_now", lambda: after)
    assert composer.replan_due_objectives(db, org_id=ORG, now=after)["replanned"] == 1
    goal = composer.load_objective(db, ORG, OBJ)
    verdict = goal["plan"]["estimated_impact"]["datedVerdict"]
    assert verdict["verdict"] == "inconclusive" and verdict["contributionStatus"] == "missed"
    assert verdict["evidence"]["measured"] == 1 and goal["success_metrics"]["contract"] == contract
    assert composer.replan_due_objectives(db, org_id=ORG, now=after)["replanned"] == 0
