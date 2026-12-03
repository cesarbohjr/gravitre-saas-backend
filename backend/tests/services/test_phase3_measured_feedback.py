from types import SimpleNamespace
from unittest.mock import patch

from app.services.cognitive_outcome_loop import bias_from_outcomes, bias_notes_from_event_rows
from app.services.play_outcome_measurement import _emit_learning


class Ledger:
    def __init__(self):
        self.rows = []
        self.pending = None
        self.filters = {}
        self.exclusions = {}
    def table(self, name):
        assert name == "intelligence_outcome_events"
        self.filters = {}
        self.exclusions = {}
        return self
    def insert(self, row):
        self.pending = row
        return self
    def select(self, fields):
        return self
    def eq(self, key, value):
        self.filters[key] = value
        return self
    def neq(self, key, value):
        self.exclusions[key] = value
        return self
    def order(self, *a, **kw):
        return self
    def limit(self, count):
        return self
    def execute(self):
        if self.pending is not None:
            inserted = self.pending
            self.rows.append(inserted)
            self.pending = None
            return SimpleNamespace(data=[inserted])
        return SimpleNamespace(data=[r for r in self.rows if all(r.get(k) == v for k, v in self.filters.items())
                                     and all(r.get(k) != v for k, v in self.exclusions.items())])


def test_verified_play_measurement_reaches_next_relevant_decision_without_cross_tenant_or_entity_bias():
    ledger = Ledger()
    ledger.rows.append({"org_id": "org-a", "outcome_event": "workflow_executed", "entity_id": "account-a"})
    assert bias_from_outcomes(ledger, "org-a", "Review account-a", settings=object())["weight_delta"] == 0
    from app.plays.verification import SourceVerificationEvidence, record_source_verified_play_result
    from app.plays.outcomes import PlayBusinessResult, BusinessResultStatus

    def verified(org, entity, success):
        actioned = PlayBusinessResult(
            org_id=org, play_key="renewal", play_version="1", outcome_type="business_metric",
            status=BusinessResultStatus.ACTIONED, entity_type="account", entity_id=entity,
            workflow_run_id=f"run-{org}-{entity}",
        ).to_storage_row()
        ledger.rows.append(actioned)
        return record_source_verified_play_result(
            ledger, org_id=org, actioned_outcome_id=actioned["id"],
            evidence=SourceVerificationEvidence(
                system="crm", record_type="deal", record_id=entity, method="independent_readback",
                observed_at="2026-12-02T00:00:00Z", baseline_value=10,
                result_value=20 if success else 5, outcome_type="business_metric",
                metric_key="retained_revenue",
            ),
            success=success,
        )

    with patch("app.outcome_packs.registry.learning_signals", return_value={"retained_revenue": {"improved_event": "business_metric_improved", "declined_event": "business_metric_declined"}}):
        _emit_learning(ledger, "org-a", verified("org-a", "account-a", True), success=True)
        _emit_learning(ledger, "org-b", verified("org-b", "account-a", False), success=False)
        _emit_learning(ledger, "org-a", verified("org-a", "other-account", False), success=False)
    result = bias_from_outcomes(ledger, "org-a", "Review account-a today", settings=object())
    assert result["weight_delta"] == .1
    assert len(result["bias_notes"]) == 1
    assert "business_metric_improved" in result["bias_notes"][0]
    assert bias_from_outcomes(ledger, "org-b", "Review account-a today", settings=object())["weight_delta"] == -.1
    assert bias_from_outcomes(ledger, "org-a", "Review account-ab today", settings=object())["weight_delta"] == 0


def test_unrelated_outcomes_cannot_change_matching_entity_feedback_weight():
    rows = [{"outcome_event": "business_metric_improved", "entity_id": "account-a"},
            *[{"outcome_event": "business_metric_declined", "entity_id": "account-b"} for _ in range(20)]]
    assert bias_notes_from_event_rows(rows, "Review account-a")["weight_delta"] == 0
