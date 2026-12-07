"""Nexus measured-outcome provenance and tenant isolation."""
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.services.nexus_outcome_provenance import recommendation_learning_id, verified_business_outcome
from app.services.cognitive_outcome_loop import bias_from_outcomes
from app.services.outcome_learning_service import OutcomeLearningService
from app.services.learning_signal_aggregator import LearningSignalAggregator


class Ledger:
    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        assert name == "intelligence_outcome_events"
        return Query(self.rows)


class Query:
    def __init__(self, rows):
        self.rows = rows
        self.filters = {}
        self.exclusions = {}
        self.lower_bounds = {}
        self.max_rows = None
        self.ordering = None
        self.pending = None

    def select(self, fields):
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def neq(self, key, value):
        self.exclusions[key] = value
        return self

    def gte(self, key, value):
        self.lower_bounds[key] = datetime.fromisoformat(value)
        return self

    def order(self, key, *, desc=False):
        self.ordering = (key, desc)
        return self

    def limit(self, count):
        self.max_rows = count
        return self

    def insert(self, payload):
        self.pending = payload
        return self

    def execute(self):
        if self.pending is not None:
            self.rows.append(self.pending)
            return SimpleNamespace(data=[self.pending])
        rows = [
            row for row in self.rows
            if all(row.get(key) == value for key, value in self.filters.items())
            and all(row.get(key) != value for key, value in self.exclusions.items())
            and all(row.get(key) and datetime.fromisoformat(row[key].replace("Z", "+00:00")) >= value
                    for key, value in self.lower_bounds.items())
        ]
        if self.ordering:
            key, desc = self.ordering
            rows.sort(key=lambda row: row.get(key, ""), reverse=desc)
        return SimpleNamespace(data=rows[:self.max_rows])


def source(org="org-a", source_id="s1", success=True):
    return {
        "id": source_id, "org_id": org, "outcome_event": "play_business_result",
        "entity_type": "account", "entity_id": "account-a", "workflow_run_id": "run-1",
        "before_value": 10, "after_value": 20 if success else 5,
        "measured_at": "2026-12-02T00:00:00Z", "measurement_status": "recorded",
        "metadata": {
            "verified": True, "source_of_record_verified": True,
            "provider_acceptance_is_business_verification": False,
            "verified_from_actioned_outcome_id": "actioned-1",
            "verification_state": "VERIFIED SUCCESS" if success else "VERIFIED FAILURE",
            "verification_method": "independent_readback", "metric_key": "revenue",
            "outcome_type": "business_metric", "play_key": "renewal", "play_version": "1",
            "source_records": [{"system": "crm", "record_type": "deal", "record_id": "d1"}],
        },
    }


def derived(src):
    return {
        **{key: src[key] for key in ("org_id", "before_value", "after_value", "measured_at", "measurement_status")},
        "id": recommendation_learning_id(src["id"]), "entity_type": "recommendation",
        "entity_id": "play:renewal", "recommendation_id": "play:renewal",
        "outcome_event": "business_metric_improved" if src["metadata"]["verification_state"] == "VERIFIED SUCCESS" else "business_metric_declined",
        "department": "sales", "model_name": "model-a",
        "metadata": {"source_play_result_id": src["id"], "workflow_run_id": "run-1", "strategy_key": "route-a"},
    }


@pytest.mark.parametrize("success, delta", [(True, .1), (False, -.1)])
def test_derived_identity_is_bound_to_verified_play_and_changes_relevant_plan(success, delta):
    src = source(success=success)
    row = derived(src)
    assert verified_business_outcome(Ledger([src]), "org-a", row)
    assert bias_from_outcomes(Ledger([src, row]), "org-a", "renewal", object())["weight_delta"] == delta
    assert bias_from_outcomes(Ledger([row]), "org-a", "renewal", object())["weight_delta"] == 0
    assert bias_from_outcomes(Ledger([src, row]), "org-b", "renewal", object())["weight_delta"] == 0
    assert bias_from_outcomes(Ledger([src, row]), "org-a", "payroll", object())["weight_delta"] == 0


@pytest.mark.parametrize("override", [
    {"entity_id": "play:other"}, {"recommendation_id": "play:other"},
    {"id": "forged"}, {"after_value": 999}, {"org_id": "org-b"},
    {"metadata": {"source_play_result_id": "s1", "workflow_run_id": "foreign-run"}},
])
def test_forged_projection_is_ineligible(override):
    src = source()
    assert not verified_business_outcome(Ledger([src]), "org-a", {**derived(src), **override})


@pytest.mark.asyncio
async def test_scoring_and_training_ignore_unverified_foreign_and_execution_rows():
    sources = [source(source_id=f"s{i}", success=i != 4) for i in range(5)]
    rows = [derived(src) for src in sources]
    garbage = [dict(rows[0], id="forged"), dict(rows[0], org_id="org-b"),
               {"org_id": "org-a", "outcome_event": "workflow_executed"}]
    service = OutcomeLearningService(SimpleNamespace())
    with patch.object(service, "_client", return_value=Ledger(sources)), patch.object(
        service, "_fetch_events", AsyncMock(return_value=rows + garbage + [rows[0]])
    ):
        score = await service.calculate_outcome_score("org-a", "recommendation", "play:renewal")
        assert score["score"] == .8 and score["events_count"] == 5
        assert len(await service.get_training_signal_candidates("org-a")) == 5


@pytest.mark.asyncio
async def test_strategy_ingestion_requires_resolved_source():
    src = source()
    row = derived(src)
    service = LearningSignalAggregator(SimpleNamespace())
    service.ingest = AsyncMock()
    with patch.object(service, "_client", return_value=Ledger([])):
        await service.ingest_outcome_event(row)
    service.ingest.assert_not_awaited()
    with patch.object(service, "_client", return_value=Ledger([src])):
        await service.ingest_outcome_event(row)
    # No legacy mutable weight update even when the transactional RPC is unavailable.
    service.ingest.assert_not_awaited()


@pytest.mark.asyncio
async def test_verified_strategy_uses_canonical_rpc_and_never_legacy_weight_write():
    from unittest.mock import MagicMock
    src = source()
    row = derived(src)
    client = MagicMock()
    client.table.side_effect = Ledger([src]).table
    service = LearningSignalAggregator(SimpleNamespace())
    service.ingest = AsyncMock()
    with patch.object(service, "_client", return_value=client):
        await service.ingest_outcome_event(row)
        await service.ingest_outcome_event(row)
    expected = {"p_org": "org-a", "p_segment": "sales", "p_strategy": "route-a",
                "p_source": "play:s1", "p_polarity": "positive"}
    assert client.rpc.call_count == 2
    assert all(call.args == ("nexus_apply_verified_strategy", expected) for call in client.rpc.call_args_list)
    service.ingest.assert_not_awaited()


@pytest.mark.asyncio
async def test_advisory_creation_stays_visible_without_evicting_verified_plan_evidence():
    src = source()
    decision_evidence = {**derived(src), "created_at": "2026-12-01T00:00:00Z"}
    ledger = Ledger([src, decision_evidence])
    settings = SimpleNamespace()
    outcomes = OutcomeLearningService(settings)
    aggregator = LearningSignalAggregator(settings)
    expected = bias_from_outcomes(ledger, "org-a", "renewal", settings)
    assert expected["weight_delta"] == .1
    with (
        patch.object(outcomes, "_client", return_value=ledger),
        patch.object(outcomes, "_mirror_clickhouse") as mirror,
        patch.object(outcomes, "_now_iso", return_value="2026-12-03T00:00:00Z"),
        patch("app.services.outcome_learning_service.datetime", wraps=datetime) as clock,
        patch("app.services.learning_signal_aggregator.get_learning_signal_aggregator", return_value=aggregator),
        patch.object(aggregator, "_client") as learning_client,
    ):
        clock.now.return_value = datetime(2026, 12, 3, tzinfo=timezone.utc)
        for i in range(30):
            await outcomes.record_recommendation_outcome(
                "org-a", f"advisory-{i}", "recommendation_created",
                department="sales", strategy_key="route-a",
                metadata={"advisory_only": True, "recommendation_type": "add_missing_source"},
            )
        learning_client.assert_not_called()
        assert mirror.call_count == 30
        admin = await outcomes.load_admin_outcomes_summary("org-a")
        assert admin["by_event_type"]["recommendation_created"] == 30
        assert len(await outcomes.get_training_signal_candidates("org-a")) == 1
        assert bias_from_outcomes(ledger, "org-a", "renewal", settings) == expected
        assert bias_from_outcomes(ledger, "org-a", "advisory-0", settings)["weight_delta"] == 0
        assert bias_from_outcomes(ledger, "org-b", "renewal", settings)["weight_delta"] == 0


@pytest.mark.parametrize("field, value", [
    ("before_value", False), ("after_value", True),
    ("before_value", float("-inf")), ("after_value", float("inf")),
    ("before_value", float("nan")), ("after_value", "20"),
    ("before_value", Decimal("NaN")), ("after_value", Decimal("Infinity")),
    ("measured_at", "not-a-time"), ("measured_at", "2026-12-02T00:00:00"),
])
def test_malformed_measurement_cannot_influence_nexus_even_when_projection_matches(field, value):
    src = {**source(), field: value}
    row = derived(src)
    ledger = Ledger([src, row])
    assert not verified_business_outcome(ledger, "org-a", row)
    assert bias_from_outcomes(ledger, "org-a", "renewal", object())["weight_delta"] == 0


def test_real_zero_and_negative_measurements_remain_eligible():
    src = {**source(success=False), "before_value": 0, "after_value": -5.5}
    row = derived(src)
    ledger = Ledger([src, row])
    assert verified_business_outcome(ledger, "org-a", row)
    assert bias_from_outcomes(ledger, "org-a", "renewal", object())["weight_delta"] == -.1


def test_boolean_projection_is_not_equivalent_to_numeric_source():
    src = {**source(), "before_value": 1}
    row = {**derived(src), "before_value": True}
    assert not verified_business_outcome(Ledger([src]), "org-a", row)


def test_native_postgresql_numeric_measurements_remain_eligible():
    src = {**source(), "before_value": Decimal("0"), "after_value": Decimal("20.50")}
    row = derived(src)
    assert verified_business_outcome(Ledger([src]), "org-a", row)
