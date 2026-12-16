"""Component controls. Registered sign-in and provider readback are separate gates."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.services import objective_capability_composer as composer
from app.services import objective_outcome_receipts as outcomes
from app.services import strategy_performance_ledger as ledger


def test_duplicate_measurement_does_not_double_count_objective(monkeypatch):
    original = {"id": "action", "metadata": {"objective_id": "goal", "verification_state": "ACTIONED"}}
    row = {"id": "measurement", "metadata": {
        "verification_state": "VERIFIED SUCCESS", "verified_from_actioned_outcome_id": "action",
        "metric_key": "opportunities_created", "delta_value": 1,
    }}
    from app.plays import impact
    monkeypatch.setattr(impact, "counts_in_total", lambda _: True)
    monkeypatch.setattr(outcomes, "source_verified_action_receipt", lambda *_: {"receiptId": "original"})
    result = outcomes.credit_objective_results([original, row, row], "goal")
    assert result["creditedReceipts"] == 1
    assert result["attributedToObjective"] == {"opportunities_created": 1}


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
    from app.services import capability_availability
    tick = datetime(2026, 12, 15, tzinfo=timezone.utc)
    old = (tick - timedelta(days=8)).isoformat()
    saved = {"plan": {"estimated_impact": {"planned_at": old}}, "success_metrics": {}}
    monkeypatch.setattr(capability_availability, "load_blocks", lambda *_, **kwargs: [])
    monkeypatch.setattr(composer, "load_objective", lambda *_: saved)
    persisted = []

    def replan(*args, **kwargs):
        persisted.append(kwargs["planned_at"])
        saved["plan"] = composer.objective_plan_fields(
            {}, revision=2, reason=kwargs["reason"], planned_at=kwargs["planned_at"],
        )
        return {"revisionId": "new", "changed": False}

    monkeypatch.setattr(composer, "replan_objective", replan)
    class Goals:
        def select(self, *_): return self
        def eq(self, *_): return self
        def limit(self, *_): return self
        def execute(self): return SimpleNamespace(data=[{"id": "goal", "org_id": "org"}])

    client = SimpleNamespace(table=lambda _: Goals())
    assert composer.replan_due_objectives(client, now=tick)["replanned"] == 1
    assert composer.replan_due_objectives(client, now=tick)["replanned"] == 0
    assert persisted == [tick]


def test_monetary_objective_credit_never_sums_incompatible_or_unknown_currency():
    def pair(index, currency):
        source = {"connector_id": "connector", "environment": "staging", "account": "tenant", "record_id": str(index)}
        receipt = {"receiptId": f"receipt-{index}", "runId": f"run-{index}", "source": source}
        action = {"id": f"action-{index}", "workflow_run_id": receipt["runId"], "metadata": {
            "objective_id": "goal", "verification_state": "ACTIONED", "governed_receipt": receipt}}
        decision = {"id": f"decision-{index}", "workflow_run_id": receipt["runId"], "metadata": {
            "verification_state": "VERIFIED SUCCESS", "verified_from_actioned_outcome_id": action["id"],
            "metric_key": "won_revenue", "unit": "currency", "currency": currency, "delta_value": 100,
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
