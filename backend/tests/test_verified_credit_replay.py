"""Component controls. Registered sign-in and provider readback are separate gates."""
from datetime import timedelta

from app.services import objective_capability_composer as composer
from app.services import objective_outcome_receipts as outcomes
from app.services import strategy_performance_ledger as ledger


def test_duplicate_measurement_does_not_double_count_objective():
    source = {"connector_id": "connector", "environment": "staging", "account": "tenant", "record_id": "42"}
    receipt = {"receiptId": "original", "runId": "run", "source": source}
    original = {"id": "action", "workflow_run_id": "run", "metadata": {
        "objective_id": "goal", "verification_state": "ACTIONED", "governed_receipt": receipt}}
    row = {"id": "measurement", "workflow_run_id": "run", "metadata": {
        "verification_state": "VERIFIED SUCCESS", "verified_from_actioned_outcome_id": "action",
        "metric_key": "opportunities_created", "delta_value": 1, "counted_in_total": True,
        "governed_receipt": receipt, "measurement_source": source,
    }}
    alias = {**row, "id": "alias"}
    forged = {**row, "id": "forged", "workflow_run_id": "different-run"}
    result = outcomes.credit_objective_results([original, row, row, alias, forged], "goal")
    assert result["creditedReceipts"] == 1
    assert result["attributedToObjective"] == {"opportunities_created": 1}
    assert result["verifiedWithoutReceipt"] == 1


def test_same_receipt_with_alias_result_cannot_cross_reuse_threshold():
    provenance = "source_of_record_verified_play_result"
    def row(receipt, result):
        return {"outcome_polarity": "win", "metadata": {
            "learning_source": provenance, "governed_receipt_id": receipt,
            "verified_result_id": result, "measurement_environment": "staging",
        }}
    first = [row(f"receipt-{i}", f"result-{i}") for i in range(4)]
    replay_alias = row("receipt-0", "retry-result")
    assert len(ledger._receipted_rows(first + [replay_alias], provenance, "staging")) == 4
    fifth = row("receipt-4", "result-4")
    assert len(ledger._receipted_rows(first + [fifth, fifth], provenance, "staging")) == 5


def test_same_scheduler_tick_does_not_resave_plan(monkeypatch):
    from tests.services.test_objective_scheduled_replan_reconciliation import Store, ORG, NOW
    from copy import deepcopy
    db = Store()
    db.goal["plan"]["estimated_impact"]["planned_at"] = (NOW - timedelta(days=8)).isoformat()
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(composer, "load_objective", lambda *_: deepcopy(db.goal))
    monkeypatch.setattr(composer, "objective_progress", lambda *_, **_kw: {})
    calls = []

    def replan(*args, **kwargs):
        assert kwargs["environment_name"] == "synthetic"
        assert kwargs["expected_revision"] == db.goal["plan"]["id"]
        assert kwargs["require_workspace_binding"]
        assert kwargs["reason"] == "scheduled"
        assert kwargs["decision_at"] == NOW
        calls.append(kwargs)
        db.goal["plan"]["id"] = "new"
        db.goal["plan"]["estimated_impact"]["planned_at"] = NOW.isoformat()
        return {"revisionId": "new", "changed": False}

    monkeypatch.setattr(composer, "replan_objective", replan)
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 1
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert len(calls) == 1


def test_monetary_objective_credit_never_sums_incompatible_or_unknown_currency():
    def pair(index, currency, business_date="2026-12-02"):
        source = {"connector_id": "connector", "environment": "staging", "account": "tenant", "record_id": str(index)}
        receipt = {"receiptId": f"receipt-{index}", "runId": f"run-{index}", "source": source,
                   "action": "hubspot.deals.update"}
        action = {"id": f"action-{index}", "workflow_run_id": receipt["runId"],
                  "created_at": "2026-12-01T12:00:00Z", "metadata": {
            "objective_id": "goal", "verification_state": "ACTIONED", "governed_receipt": receipt}}
        decision = {"id": f"decision-{index}", "workflow_run_id": receipt["runId"],
                    "before_value": 0, "after_value": 100, "measured_at": "2026-12-03T12:00:00Z", "metadata": {
            "verification_state": "VERIFIED SUCCESS", "verified_from_actioned_outcome_id": action["id"],
            "metric_key": "won_revenue", "unit": "currency", "currency": currency, "delta_value": 100,
            "business_effective_date": business_date,
            "counted_in_total": True, "governed_receipt": receipt, "measurement_source": source}}
        return [action, decision]

    first = pair(1, "CAD")
    same = outcomes.credit_objective_results(first + pair(2, "CAD") + first, "goal")
    assert same["attributedToObjective"] == {"won_revenue": 200}
    assert same["attributedCurrencies"] == {"won_revenue": "CAD"}
    for incomplete in (pair(2, "USD"), pair(2, None)):
        result = outcomes.credit_objective_results(first + incomplete, "goal")
        assert "won_revenue" not in result["attributedToObjective"]
        assert "won_revenue" in result["attributionUnavailable"]

    # An invalid historical row cannot contribute or poison a valid subtotal.
    historical = outcomes.credit_objective_results(first + pair(2, None, "2026-11-30"), "goal")
    assert historical["attributedToObjective"] == {"won_revenue": 100}
    assert historical["attributedCurrencies"] == {"won_revenue": "CAD"}
    assert historical["verifiedWithoutReceipt"] == 1
