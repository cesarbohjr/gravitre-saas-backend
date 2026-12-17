"""Regression coverage for dated targets on the canonical receipt/approval join.

The predecessor contract inferred a comparison target from research advice and
accepted minimal receipt metadata. The reconciled runtime deliberately does
neither. These tests retain the business-date, currency, replay, approval and
scheduler assertions using actual approved-run lineage and a confirmed target.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services.objective_verified_pace import scoped_target_pace
from tests.services.test_m1_dated_receipt_pace import dated_fixture, pace
from tests.services.test_objective_performance_intelligence import NOW, ORG, OBJ, ENV, ACTOR, add_result, add_plan


def _change_result(db, result, **metadata):
    db.table("intelligence_outcome_events").update({
        "metadata": {**result["metadata"], **metadata},
    }).eq("id", result["id"]).execute()


def _set_contract(db, contract):
    db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()


def _advice(db, contract, run, approved):
    contract["target"].pop("value")
    _set_contract(db, contract)
    db.table("workflow_runs").update({
        "approval_status": "approved" if approved else "pending_approval",
    }).eq("id", run).execute()
    db.table("audit_events").insert({
        "org_id": ORG, "action": "objective.approved_research",
        "resource_type": "workflow_run", "resource_id": run,
        "metadata": {"objectiveId": OBJ, "environmentId": ENV,
                     "targetProposal": {"status": "proposal", "metricKey": "won_revenue",
                         "sourceSystem": "hubspot", "measurementRecipe": "crm-deal-progress",
                         "currency": "USD", "target": {"value": "200.00", "start": "2026-12-01",
                         "endExclusive": "2027-01-01"}}},
    }).execute()


@pytest.mark.parametrize("approved", [True, False])
def test_research_proposal_never_sets_a_comparison_target(approved):
    db, contract, _, run, _ = dated_fixture()
    _advice(db, contract, run, approved)
    assert pace(db) is None
    assert "value" not in composer.load_objective(db, ORG, OBJ)["success_metrics"]["contract"]["target"]
    assert len(db.rows("goal_plans")) == 2


@pytest.mark.parametrize("field,value", [
    ("business_effective_date", "2026-11-30"), ("business_effective_date", None),
    ("currency", "CAD"), ("metric_key", "opportunities_created"),
])
def test_revenue_comparison_refuses_wrong_month_currency_or_metric(field, value):
    db, _, result, _, _ = dated_fixture()
    _change_result(db, result, **{field: value})
    assert pace(db) is None


@pytest.mark.parametrize("won,status,measured", [(True, "met", 10), (False, "missed", 0)])
def test_currency_window_counts_late_independent_readback_of_in_window_business_event(won, status, measured):
    db, contract, _, _, _ = dated_fixture()
    # A real separate approved action, not a success relabeled as a failure.
    db.tables["intelligence_outcome_events"] = []
    contract["target"]["value"] = 5
    _set_contract(db, contract)
    result, _, _ = add_result(db, contract, 2, won=won, dated=True)
    add_plan(db, contract, 100)
    _change_result(db, result, business_effective_date="2026-12-30")
    db.table("intelligence_outcome_events").update({
        "measured_at": "2027-01-02T00:00:00+00:00", "created_at": "2027-01-02T00:00:00+00:00",
    }).eq("id", result["id"]).execute()
    outcome = pace(db, datetime(2027, 1, 3, tzinfo=timezone.utc))
    assert outcome is not None
    assert outcome["status"] == status and outcome["measured"] == measured
    assert outcome["evidenceCount"] == 1 and outcome["currency"] == "USD"
    assert outcome["basis"] == "receipted_objective_contribution"


@pytest.mark.parametrize("effective,readback,now", [
    ("2027-01-01", "2027-01-02", "2027-01-03"),
    ("2026-12-30", "2026-12-29", "2027-01-03"),
    ("2026-12-30", "2027-01-04", "2027-01-03"),
])
def test_currency_window_rejects_out_of_window_or_temporally_inconsistent_evidence(effective, readback, now):
    db, _, result, _, _ = dated_fixture()
    _change_result(db, result, business_effective_date=effective)
    db.table("intelligence_outcome_events").update({
        "measured_at": readback + "T00:00:00+00:00",
    }).eq("id", result["id"]).execute()
    assert pace(db, datetime.fromisoformat(now + "T00:00:00+00:00")) is None


@pytest.mark.parametrize("won,expected", [(True, "succeeded"), (False, "inconclusive")])
def test_scheduler_refresh_retains_verified_verdict_and_replays_without_revision(monkeypatch, won, expected):
    db, contract, _, _, _ = dated_fixture()
    db.tables["intelligence_outcome_events"] = []
    contract["target"]["value"] = 5
    _set_contract(db, contract)
    add_result(db, contract, 2, won=won, dated=True)
    current = add_plan(db, contract, 100)
    now = datetime(2027, 1, 3, tzinfo=timezone.utc)
    monkeypatch.setattr(composer, "_now", lambda: now)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **kw: {
        "contract": deepcopy(kw["existing_contract"]), "resources": [], "plan": {"steps": [
            {"playKey": key, "status": "ready", "movesPrimary": True,
             "capabilityVendors": {}, "capabilityActions": {}, "approvals": []} for key in ("a", "b")]}})
    db.table("goal_plans").update({"estimated_impact": {
        **current["estimated_impact"], "planned_at": now.isoformat(),
    }}).eq("id", current["id"]).execute()
    assert composer.replan_due_objectives(db, org_id=ORG, now=now)["replanned"] == 1
    first = composer.load_objective(db, ORG, OBJ)["plan"]
    evidence = first["estimated_impact"]["datedVerdict"]
    assert evidence["verdict"] == expected
    assert evidence["scope"] == "receipted_objective_contribution"
    assert evidence["contributionStatus"] == ("met" if won else "missed")
    assert first["estimated_impact"]["environmentId"] == ENV
    assert first["estimated_impact"]["predecessorId"] == current["id"]
    assert evidence["evidenceFingerprint"]
    assert composer.replan_due_objectives(db, org_id=ORG, now=now)["replanned"] == 0
    assert composer.load_objective(db, ORG, OBJ)["plan"]["id"] == first["id"]

    now += composer.REPLAN_EVERY + timedelta(seconds=1)
    # A closed dated objective is not reopened by stale-plan age. An explicit
    # review may still produce a new revision with the same historical verdict.
    assert composer.replan_due_objectives(db, org_id=ORG, now=now)["replanned"] == 0
    refreshed = composer.load_objective(db, ORG, OBJ)["plan"]
    assert refreshed["id"] == first["id"]
    assert refreshed["estimated_impact"]["datedVerdict"] == evidence
    result = composer.replan_objective(db, ORG, OBJ, environment_name="synthetic", reason="requested", force=True)
    requested = composer.load_objective(db, ORG, OBJ)["plan"]
    assert result["revisionId"] == requested["id"]
    assert requested["estimated_impact"]["datedVerdict"] == evidence
    assert requested["estimated_impact"]["predecessorId"] == refreshed["id"]
    assert composer.load_objective(db, ORG, OBJ)["success_metrics"]["contract"] == contract
    assert composer.replan_due_objectives(db, org_id=ORG, now=now)["replanned"] == 0


@pytest.mark.parametrize("stage,currency,closedate,expected", [
    ("won", "USD", "2026-12-15", 800.0),
    ("won", "USD", "2026-12-14", None),  # same-day update has no proven transition order
    ("won", None, "2026-12-15", None),
    ("lost", "USD", "2026-12-15", 0.0),
    ("open", "USD", "2026-12-15", None),
])
def test_provider_decision_to_receipt_credit_and_scoped_pace(stage, currency, closedate, expected):
    db, _, result, _, _ = dated_fixture()
    db.tables["intelligence_outcome_events"] = [r for r in db.rows("intelligence_outcome_events")
                                                if r["id"] != result["id"]]
    action, = db.rows("intelligence_outcome_events")
    source = action["metadata"]["governed_receipt"]["source"]
    reads = []

    def reader(_recipe, record, _windows):
        assert record == source["record_id"]
        reads.append(record)
        return {"current": {"evidence": {"stage_outcome": stage, "amount": 800, "currency": currency,
                                          "closedate": closedate}}, "measurement_source": source}

    summary = measurement.measure_actioned_row(db, ORG, action, reader=reader, now=NOW)
    assert not summary.errors, summary.exceptions
    original = len(db.rows("intelligence_outcome_events"))
    measurement.measure_actioned_row(db, ORG, action, reader=reader, now=NOW)
    assert len(db.rows("intelligence_outcome_events")) == original
    progress = composer.objective_progress(db, ORG, OBJ)
    outcome = pace(db)
    credit = progress["attributedToObjective"]
    if expected is None:
        assert "won_revenue" not in credit and outcome is None
    else:
        assert outcome is not None and outcome["measured"] == expected and outcome["evidenceCount"] == 1
        if expected:
            assert credit["won_revenue"] == expected and progress["attributedCurrencies"]["won_revenue"] == "USD"
        else:
            assert "won_revenue" not in credit
    assert reads


def test_receipt_join_denies_late_or_self_approval_and_unconfirmed_target():
    for defect in ("late", "self", "unconfirmed"):
        db, contract, _, run, _ = dated_fixture()
        if defect == "unconfirmed":
            contract["definitionConfirmed"] = False
            _set_contract(db, contract)
        else:
            patch = {"created_at": NOW.isoformat()} if defect == "late" else {"approver_id": ACTOR}
            db.table("run_approvals").update(patch).eq("run_id", run).execute()
        assert pace(db) is None
