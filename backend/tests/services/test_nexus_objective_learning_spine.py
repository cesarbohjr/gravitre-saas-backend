"""NEXUS-DG-001 stages 8 and 11 on the objective path: verified outcome -> strategy ledger -> later plan.

Offline. The measurement emitter, the canonical learning-signal aggregator and the
objective planner's ranking run for real; only the Supabase tables, the strategy
ledger store and the org learning profile are in memory.
"""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import learning_signal_aggregator as lsa
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as pom
from app.services import strategy_performance_ledger as spl
from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key

ORG = "00000000-0000-4000-8000-0000000000e1"
WORKSPACE = "00000000-0000-4000-8000-0000000000a1"
OTHER_WORKSPACE = "00000000-0000-4000-8000-0000000000a2"
ENVIRONMENT = "production"


class _Table:
    def __init__(self, client, name: str):
        self.client, self.name = client, name
        self.filters = {}
        self.limit_count = None

    def insert(self, row):
        if self.client.fail:
            raise RuntimeError("insert refused")
        self.client.rows.append((self.name, row))
        return self

    def select(self, fields):
        assert self.name == "workflow_runs"
        return self

    def eq(self, field, value):
        self.filters[field] = value
        return self

    def limit(self, count):
        self.limit_count = count
        return self

    def execute(self):
        rows = [row for row in self.client.workflow_runs
                if self.name == "workflow_runs" and all(row.get(k) == v for k, v in self.filters.items())]
        return type("R", (), {"data": rows[:self.limit_count]})()


class _Client:
    def __init__(self, fail: bool = False):
        self.rows: list = []
        self.workflow_runs: list[dict] = []
        self.profile_updates: list[tuple] = []
        self.fail = fail

    def table(self, name):
        return _Table(self, name)


class _Ledger:
    """In-memory strategy ledger with the real ranking semantics."""

    def __init__(self):
        self.records: list[tuple[str, str, str, str, str, str]] = []

    async def record_from_signal(self, org_id, strategy_key, polarity, *, segment_key="default", metadata=None):
        self.records.append((org_id, strategy_key, polarity, segment_key,
                             metadata["measurement_environment"], metadata["measurement_environment_id"]))

    async def rank_strategies(self, org_id, candidate_keys, *, segment_key="default", provenance=None,
                              environment=None, environment_id=None):
        assert provenance == composer.VERIFIED_PLAY_RESULT_SOURCE  # planning reads verified Play results only
        out = []
        for key in candidate_keys:
            mine = [r for r in self.records if r[:2] == (org_id, key)
                    and r[3:] == (segment_key, environment, environment_id)]
            wins = sum(1 for r in mine if r[2] == "positive")
            decided = len(mine)
            out.append({"strategy_key": key, "decided_samples": decided,
                        "win_rate": round(wins / decided, 4) if decided else None})
        return out


class _Profile:
    def __init__(self, sink):
        self.sink = sink

    async def update_segment_weight(self, org_id, segment, *, strategy_key, weight_delta):
        self.sink.append((org_id, segment, strategy_key, weight_delta))


@pytest.fixture()
def world(monkeypatch):
    ledger, signals = _Ledger(), _Client()
    aggregator = lsa.LearningSignalAggregator.__new__(lsa.LearningSignalAggregator)
    aggregator.settings = None
    aggregator._client = lambda: signals
    monkeypatch.setattr(lsa, "get_learning_signal_aggregator", lambda *_a, **_k: aggregator)
    monkeypatch.setattr(spl, "get_strategy_performance_ledger", lambda *_a, **_k: ledger)
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                        lambda *_a, **_k: _Profile(signals.profile_updates))
    monkeypatch.setattr("app.outcome_packs.registry.learning_signals",
                        lambda: {"won_revenue": {"improved_event": "business_metric_improved",
                                                 "declined_event": "business_metric_declined"}})
    return ledger, signals


SOURCE = {"connector_id": "test-connector", "environment": ENVIRONMENT, "account": "a", "record_id": "42"}


def _route(client, org_id, verified, *, success, actioned=None, run_workspace=WORKSPACE):
    if actioned is None:
        actioned = _actioned(verified)
    client.workflow_runs.append({
        "id": verified["workflow_run_id"], "org_id": org_id, "environment": ENVIRONMENT,
        "environment_id": run_workspace, "parameters": {"_core_objective_environment": WORKSPACE},
    })
    pom._emit_learning(client, org_id, verified, success=success, actioned=actioned)


def _actioned(verified):
    m = verified["metadata"]
    return {"id": m["verified_from_actioned_outcome_id"], "workflow_run_id": verified["workflow_run_id"],
            "metadata": {"verification_state": "ACTIONED", "objective_id": m["objective_id"],
                         "governed_receipt": deepcopy(m["governed_receipt"])}}


def _verified(play_key: str, i: int = 0) -> dict[str, Any]:
    return {"id": f"ver-{play_key}-{i}", "entity_type": "deal", "entity_id": f"o-{i}", "workflow_run_id": f"run-{i}",
            "before_value": 100.0, "after_value": 150.0, "measured_at": "2026-12-01T00:00:00+00:00",
            "metadata": {"metric_key": "won_revenue", "play_key": play_key, "objective_id": "obj-1",
                         "verified_from_actioned_outcome_id": f"act-{i}", "measurement_source": dict(SOURCE),
                         "governed_receipt": {"receiptId": f"rcpt-{i}", "runId": f"run-{i}",
                                              "action": "crm.deals.update", "source": dict(SOURCE)}}}


def _resource(key: str, *, status: str = "ready", moves: bool = True) -> dict[str, Any]:
    return {"playKey": key, "name": key, "objective": f"why {key}", "status": status, "movesPrimary": moves,
            "capabilities": [], "approvals": [], "measurement": {}}


def test_keys_are_play_and_metric_scoped():
    assert play_strategy_key("Deal-Followup") == "play:deal-followup"
    assert play_strategy_key("") is None and play_strategy_key(None) is None
    assert objective_segment_key("won_revenue") == "objective:won_revenue"
    assert objective_segment_key(None) == "default"


@pytest.mark.parametrize("success,polarity", [(True, "positive"), (False, "negative")])
def test_verified_result_reaches_the_strategy_ledger_through_the_aggregator(world, success, polarity):
    ledger, signals = world
    client = _Client()
    _route(client, ORG, _verified("deal-followup"), success=success)
    (table, row), = client.rows
    assert table == pom.LEDGER and row["department"] == "objective:won_revenue"
    assert row["metadata"]["strategy_key"] == "play:deal-followup"
    assert row["metadata"]["objective_id"] == "obj-1" and row["metadata"]["governed_receipt_id"] == "rcpt-0"
    assert ledger.records == [(ORG, "play:deal-followup", polarity, "objective:won_revenue", ENVIRONMENT, WORKSPACE)]
    assert row["metadata"]["measurement_environment_id"] == WORKSPACE
    (sig_table, sig), = signals.rows
    assert sig_table == lsa.LearningSignalAggregator.TABLE and sig["strategy_key"] == "play:deal-followup"
    assert signals.profile_updates == []


def test_unrecorded_result_is_not_learned_from(world):
    ledger, _ = world
    _route(_Client(fail=True), ORG, _verified("deal-followup"), success=True)
    assert ledger.records == []


def test_ledger_evidence_reorders_equal_plays_only_past_the_evidence_minimum():
    resources = [_resource("a-play"), _resource("b-play"), _resource("c-play", moves=False)]
    plain = composer.recommend_plan({}, resources)
    assert [s["playKey"] for s in plain["steps"]] == ["a-play", "b-play", "c-play"]
    assert "strategySelection" not in plain

    thin = {"b-play": {"strategyKey": "play:b-play", "decidedSamples": 2, "winRate": 1.0}}
    assert [s["playKey"] for s in composer.recommend_plan({}, resources, evidence=thin)["steps"]][:2] == ["a-play", "b-play"]

    strong = {"a-play": {"strategyKey": "play:a-play", "decidedSamples": 10, "winRate": 0.2},
              "b-play": {"strategyKey": "play:b-play", "decidedSamples": 10, "winRate": 0.8},
              "c-play": {"strategyKey": "play:c-play", "decidedSamples": 50, "winRate": 1.0}}
    plan = composer.recommend_plan({}, resources, evidence=strong)
    # Evidence never lifts an indirect Play above a direct one.
    assert [s["playKey"] for s in plan["steps"]] == ["b-play", "a-play", "c-play"]
    assert plan["steps"][0]["strategyEvidence"]["winRate"] == 0.8
    assert plan["strategySelection"] == {"source": "strategy_performance_ledger", "evidenceUsed": True}


def test_unreadable_ledger_yields_no_evidence(monkeypatch):
    class _Broken:
        async def rank_strategies(self, *_a, **_k):
            raise RuntimeError("ledger down")

    monkeypatch.setattr(spl, "get_strategy_performance_ledger", lambda *_a, **_k: _Broken())
    assert composer.strategy_evidence(ORG, "won_revenue", ["a-play"], environment_id=WORKSPACE) == {}


def test_verified_outcomes_change_the_next_plan(world):
    """Stage 8 -> 11: outcomes for one Play on this metric reorder a later plan for the same metric."""
    ledger, _ = world
    resources = [_resource("a-play"), _resource("b-play")]
    before = composer.recommend_plan({}, resources, evidence=composer.strategy_evidence(
        ORG, "won_revenue", ["a-play", "b-play"], environment_id=WORKSPACE))
    assert [s["playKey"] for s in before["steps"]] == ["a-play", "b-play"]

    for i in range(5):
        _route(_Client(), ORG, _verified("b-play", i), success=True)
        _route(_Client(), ORG, _verified("a-play", i), success=False)
    evidence = composer.strategy_evidence(ORG, "won_revenue", ["a-play", "b-play"], environment_id=WORKSPACE)
    after = composer.recommend_plan({}, resources, evidence=evidence)
    assert [s["playKey"] for s in after["steps"]] == ["b-play", "a-play"]
    assert evidence["b-play"] == {"strategyKey": "play:b-play", "segment": "objective:won_revenue",
                                  "decidedSamples": 5, "winRate": 1.0}
    # Another metric's segment is untouched: no pooling across objectives.
    for org, metric, environment_id in (
        (ORG, "qualified_pipeline_value", WORKSPACE),
        ("00000000-0000-4000-8000-0000000000e2", "won_revenue", WORKSPACE),
        (ORG, "won_revenue", OTHER_WORKSPACE),
    ):
        other = composer.strategy_evidence(org, metric, ["a-play", "b-play"], environment_id=environment_id)
        assert {key: entry["decidedSamples"] for key, entry in other.items()} == {"a-play": 0, "b-play": 0}


@pytest.mark.parametrize("change", ["no_receipt", "other_run", "source_mismatch", "receipt_without_source", "different_receipt", "neither_source"])
def test_result_without_its_own_receipt_or_source_is_recorded_but_never_routed(world, change):
    """Ineligible for Objective credit means ineligible for learning (NEXUS-DG-001 stage 8)."""
    ledger, signals = world
    verified = _verified("deal-followup")
    actioned = _actioned(verified)
    meta = verified["metadata"]
    if change == "no_receipt":
        meta["governed_receipt"] = None
    elif change == "other_run":
        meta["governed_receipt"]["runId"] = "run-other"
    elif change == "source_mismatch":
        meta["measurement_source"] = {**SOURCE, "account": "b"}
    elif change == "receipt_without_source":
        meta["governed_receipt"].pop("source")
    elif change == "different_receipt":
        meta["governed_receipt"]["receiptId"] = "another-on-same-run"
    elif change == "neither_source":
        meta["governed_receipt"].pop("source")
        meta.pop("measurement_source")
        actioned = _actioned(verified)
    client = _Client()
    _route(client, ORG, verified, success=True, actioned=actioned)
    (_table, row), = client.rows
    assert row["metadata"]["strategy_key"] is None and row["metadata"]["governed_receipt_id"] is None
    assert ledger.records == [] and signals.rows == []


def test_matching_approved_source_is_eligible(world):
    ledger, _ = world
    verified = _verified("deal-followup")
    _route(_Client(), ORG, verified, success=True)
    assert len(ledger.records) == 1


@pytest.mark.parametrize("workspace", [None, OTHER_WORKSPACE])
def test_learning_rejects_missing_or_unbound_workspace(world, workspace):
    ledger, signals = world
    client = _Client()
    _route(client, ORG, _verified("deal-followup"), success=True, run_workspace=workspace)
    (_, row), = client.rows
    assert row["metadata"]["measurement_environment_id"] is None
    assert ledger.records == [] and signals.rows == []


@pytest.mark.asyncio
async def test_legacy_ranking_cannot_consume_scoped_play_receipts(monkeypatch):
    receipt = {"learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE, "governed_receipt_id": "r1",
               "verified_result_id": "v1", "measurement_environment": ENVIRONMENT,
               "measurement_environment_id": WORKSPACE}
    rows = [{"outcome_polarity": "win", "metadata": receipt}, {"outcome_polarity": "loss", "metadata": {}}]

    class Query:
        def execute(self):
            return type("R", (), {"data": rows})()

        def __getattr__(self, name):
            assert name in {"table", "select", "eq", "gte", "or_", "limit"}
            return lambda *_args: self

    ledger = spl.StrategyPerformanceLedger.__new__(spl.StrategyPerformanceLedger)
    monkeypatch.setattr(ledger, "_client", Query)
    args = (ORG, "play:deal-followup")
    legacy = await ledger.get_strategy_stats(*args)
    incomplete = await ledger.get_strategy_stats(*args, provenance=composer.VERIFIED_PLAY_RESULT_SOURCE,
                                                environment=ENVIRONMENT)
    scoped = await ledger.get_strategy_stats(*args, provenance=composer.VERIFIED_PLAY_RESULT_SOURCE,
                                            environment=ENVIRONMENT, environment_id=WORKSPACE)
    outside = await ledger.get_strategy_stats(*args, provenance=composer.VERIFIED_PLAY_RESULT_SOURCE,
                                             environment=ENVIRONMENT, environment_id=OTHER_WORKSPACE)
    assert (legacy["wins"], legacy["losses"]) == (0, 1)
    assert incomplete["decided_samples"] == outside["decided_samples"] == 0
    assert (scoped["wins"], scoped["losses"]) == (1, 0)


@pytest.mark.asyncio
async def test_verified_receipt_creates_one_shadow_version_in_the_declared_workspace(monkeypatch):
    ledger = spl.StrategyPerformanceLedger.__new__(spl.StrategyPerformanceLedger)
    ledger.settings = SimpleNamespace(objective_verified_reuse_qualification_enabled=True,
                                      objective_verified_reuse_qualification_environment_id=WORKSPACE)
    calls = []

    async def capture(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(ledger, "record", capture)
    monkeypatch.setattr(ledger, "_client", lambda: object())
    monkeypatch.setattr("app.services.objective_qualification_scope.allows_verified_reuse", lambda *a, **k: True)
    metadata = {"learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE, "governed_receipt_id": "receipt-1",
                "verified_result_id": "result-1", "measurement_environment": "staging",
                "measurement_environment_id": WORKSPACE}
    args = (ORG, "play:deal-followup", "negative")
    await ledger.record_from_signal(*args, segment_key="objective:won_revenue", metadata=metadata)
    await ledger.record_from_signal(*args, segment_key="objective:won_revenue", metadata=metadata)
    await ledger.record_from_signal(*args, segment_key="objective:won_revenue",
                                    metadata={**metadata, "measurement_environment_id": OTHER_WORKSPACE})
    first, replay, outside = [kwargs for _, kwargs in calls]
    candidate = first["metadata"]["learning_candidate"]
    assert candidate == {"state": "shadow", "policy": "verified-play-ranking/v1", "id": first["record_id"]}
    assert first["record_id"] == replay["record_id"] and first["record_id"] is not None
    assert "learning_candidate" not in outside["metadata"] and outside.get("record_id") is None
    assert "learning_candidate" not in metadata


def test_ledger_counts_one_row_per_verified_receipted_result():
    rows = [
        {"outcome_polarity": "win", "metadata": {"learning_source": "source_of_record_verified_play_result",
                                                  "governed_receipt_id": "r1", "verified_result_id": "v1"}},
        {"outcome_polarity": "win", "metadata": {"learning_source": "source_of_record_verified_play_result",
                                                  "governed_receipt_id": "r1", "verified_result_id": "v1"}},
        {"outcome_polarity": "win", "metadata": {"learning_source": "source_of_record_verified_play_result",
                                                  "verified_result_id": "v2"}},
        {"outcome_polarity": "win", "metadata": {"helpful": True}},
        {"outcome_polarity": "win", "metadata": None},
    ]
    kept = spl._receipted_rows(rows, composer.VERIFIED_PLAY_RESULT_SOURCE)
    assert [r["metadata"]["verified_result_id"] for r in kept] == ["v1"]

