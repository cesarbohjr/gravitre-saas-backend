import pytest

from app.outcome_packs.registry import get_recipe
from app.plays.outcomes import AttributionType
from app.plays.verification import (
    SourceVerificationEvidence,
    record_source_verified_play_result,
)
from app.services.play_outcome_measurement import evaluate_contribution


@pytest.mark.parametrize("recipe_key, current", [
    ("crm-deal-progress", lambda stage: {"evidence": {
        "stage_outcome": stage, "amount": 800, "currency": "CAD", "closedate": "2026-12-18T02:00:00+04:00",
    }}),
    ("salesforce-opportunity-progress", lambda stage: {"opportunity": {
        "IsClosed": stage in ("lost", "won"), "IsWon": stage == "won", "Amount": 800, "CurrencyIsoCode": "CAD",
        "CloseDate": "2026-12-17",
    }}),
])
def test_won_revenue_distinguishes_a_closed_loss_from_open_pipeline(recipe_key, current):
    _, recipe = get_recipe(recipe_key)
    contribution = next(item for item in recipe.contributions if item.metric_key == "won_revenue")
    outcomes = {stage: evaluate_contribution(contribution, {"current": current(stage)})
                for stage in ("open", "lost", "won")}
    assert outcomes["open"].decision == "undecided"
    assert outcomes["lost"].decision == "failure"
    assert outcomes["won"].decision == "success"
    assert (outcomes["won"].value, outcomes["won"].currency) == (800, "CAD")
    assert outcomes["won"].effective_date == outcomes["lost"].effective_date == "2026-12-17"


class _Response:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, name, rows, inserts):
        self.name = name
        self.rows = list(rows)
        self.inserts = inserts
        self.pending = None

    def select(self, *_a, **_k):
        return self

    def eq(self, key, value):
        self.rows = [row for row in self.rows if str(row.get(key)) == str(value)]
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    def insert(self, row):
        self.pending = dict(row)
        return self

    def execute(self):
        if self.pending is not None:
            self.inserts.append(self.pending)
            return _Response([self.pending])
        return _Response(self.rows)


class _Client:
    def __init__(self, rows):
        self.rows = rows
        self.inserts = []

    def table(self, name):
        assert name == "intelligence_outcome_events"
        return _Query(name, self.rows, self.inserts)


def _actioned():
    return {
        "id": "out-actioned",
        "org_id": "org-1",
        "outcome_event": "play_business_result",
        "entity_type": "invoice",
        "entity_id": "inv-42",
        "workflow_id": "wf-1",
        "workflow_run_id": "run-1",
        "agent_id": "agent-1",
        "connector_id": "conn-1",
        "metadata": {
            "play_key": "revenue-recovery",
            "play_version": "1",
            "play_instance_id": "play-1",
            "verification_state": "ACTIONED",
            "action_tools": ["quickbooks.invoices.create"],
            "evidence_ids": ["obs-action"],
        },
    }


def _verify_fixture_invoice():
    client = _Client([_actioned()])
    result = record_source_verified_play_result(
        client,
        org_id="org-1",
        actioned_outcome_id="out-actioned",
        evidence=SourceVerificationEvidence(
            system="quickbooks",
            record_type="invoice",
            record_id="inv-42",
            method="source_of_record_re_read",
            observed_at="2026-09-29T13:00:00+00:00",
            baseline_value=2500.0,
            result_value=0.0,
            outcome_type="recovered_revenue",
            metric_key="open_invoice_balance",
            unit="revenue",
            currency="USD",
            evidence_ids=("obs-reread",),
        ),
        success=True,
        attribution_type=AttributionType.DIRECT,
    )
    return client, result


def test_source_verified_result_appends_new_event_and_preserves_actioned_lineage():
    client, result = _verify_fixture_invoice()
    assert len(client.inserts) == 1
    assert result["metadata"]["verification_state"] == "VERIFIED SUCCESS"
    assert result["metadata"]["verified_from_actioned_outcome_id"] == "out-actioned"
    assert result["metadata"]["source_of_record_verified"] is True
    assert result["metadata"]["provider_acceptance_is_business_verification"] is False
    assert result["metadata"]["source_records"][0] == {
        "system": "quickbooks",
        "record_type": "invoice",
        "record_id": "inv-42",
    }
    assert result["metadata"]["evidence_ids"] == ["obs-action", "obs-reread"]
    assert result["before_value"] == 2500.0
    assert result["after_value"] == 0.0
    assert result["measured_at"] == "2026-09-29T13:00:00+00:00"


def test_source_verification_rejects_non_actioned_or_cross_tenant_event():
    client = _Client([{**_actioned(), "org_id": "org-other"}])
    try:
        record_source_verified_play_result(
            client,
            org_id="org-1",
            actioned_outcome_id="out-actioned",
            evidence=SourceVerificationEvidence(
                system="quickbooks",
                record_type="invoice",
                record_id="inv-42",
                method="source_of_record_re_read",
                observed_at="2026-09-29T13:00:00+00:00",
                baseline_value=2500.0,
                result_value=0.0,
                outcome_type="recovered_revenue",
            ),
            success=True,
        )
    except ValueError as exc:
        assert "ACTIONED" in str(exc)
    else:
        raise AssertionError("expected cross-tenant/non-actioned verification refusal")


def test_source_verification_requires_measured_result():
    evidence = SourceVerificationEvidence(
        system="quickbooks",
        record_type="invoice",
        record_id="inv-42",
        method="source_of_record_re_read",
        observed_at="2026-09-29T13:00:00+00:00",
        baseline_value=2500.0,
        result_value=None,
        outcome_type="recovered_revenue",
    )
    try:
        evidence.validate()
    except ValueError as exc:
        assert "measured result" in str(exc)
    else:
        raise AssertionError("expected missing measurement refusal")


def test_source_success_requires_business_metric_and_baseline():
    client = _Client([_actioned()])
    evidence = SourceVerificationEvidence(
        system="quickbooks",
        record_type="invoice",
        record_id="inv-42",
        method="source_of_record_re_read",
        observed_at="2026-09-29T13:00:00+00:00",
        baseline_value=None,
        result_value=0.0,
        outcome_type="recovered_revenue",
        metric_key="open_invoice_balance",
    )
    try:
        record_source_verified_play_result(
            client,
            org_id="org-1",
            actioned_outcome_id="out-actioned",
            evidence=evidence,
            success=True,
        )
    except ValueError as exc:
        assert "baseline" in str(exc)
    else:
        raise AssertionError("expected missing baseline refusal")


def test_action_execution_source_read_cannot_be_business_verified_success():
    client = _Client([_actioned()])
    evidence = SourceVerificationEvidence(
        system="quickbooks",
        record_type="invoice",
        record_id="inv-42",
        method="source_of_record_re_read",
        observed_at="2026-09-29T13:00:00+00:00",
        baseline_value=2500.0,
        result_value=0.0,
        outcome_type="action_execution",
        metric_key="open_invoice_balance",
    )
    try:
        record_source_verified_play_result(
            client,
            org_id="org-1",
            actioned_outcome_id="out-actioned",
            evidence=evidence,
            success=True,
        )
    except ValueError as exc:
        assert "business-result" in str(exc)
    else:
        raise AssertionError("expected action-only verification refusal")


def test_source_verified_measurement_alone_does_not_enter_recommendation_bias(monkeypatch):
    from app.services.cognitive_outcome_loop import bias_notes_from_event_rows
    from app.services.cognitive_turn_kernel import CognitiveTurnContext, to_prompt_sections

    monkeypatch.setenv("DOMAIN_ADAPTIVE_LEARNING_ENABLED", "false")
    client, measurement = _verify_fixture_invoice()
    assert measurement["metadata"]["source_of_record_verified"] is True
    assert measurement["workflow_run_id"] == "run-1"
    assert measurement["metadata"]["verified_from_actioned_outcome_id"] == "out-actioned"

    bias = bias_notes_from_event_rows([measurement], "Review inv-42")
    context = CognitiveTurnContext(turn_id="offline-turn", plan={"outcome_bias": bias})
    assert bias == {"bias_notes": [], "weight_delta": 0.0}
    assert to_prompt_sections(context)["outcome_bias_section"] == ""
    assert len(client.inserts) == 1


@pytest.mark.parametrize("currency,amount,closedate", [
    (None, 800, "2026-12-17"), ("not-a-code", 800, "2026-12-17"),
    ("CAD", "NaN", "2026-12-17"), ("CAD", "Infinity", "2026-12-17"),
    ("CAD", 800, None), ("CAD", 800, "not-a-date"),
])
def test_won_revenue_waits_for_complete_monetary_source_evidence(currency, amount, closedate):
    _, recipe = get_recipe("crm-deal-progress")
    contribution = next(item for item in recipe.contributions if item.metric_key == "won_revenue")
    result = evaluate_contribution(contribution, {"current": {"evidence": {
        "stage_outcome": "won", "amount": amount, "currency": currency, "closedate": closedate,
    }}})
    assert result.decision == "undecided"


def test_positive_won_revenue_uses_currency_from_the_source_not_a_default():
    _, recipe = get_recipe("salesforce-opportunity-progress")
    contribution = next(item for item in recipe.contributions if item.metric_key == "won_revenue")
    result = evaluate_contribution(contribution, {"current": {"opportunity": {
        "IsClosed": True, "IsWon": True, "Amount": 250.5, "CurrencyIsoCode": "cad", "CloseDate": "2026-12-17",
    }}})
    assert (result.decision, result.value, result.currency, result.effective_date) == ("success", 250.5, "CAD", "2026-12-17")
