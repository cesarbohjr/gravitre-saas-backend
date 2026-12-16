"""NEXUS-DG-001 stages 8 and 11 on the objective path: verified outcome -> strategy ledger -> later plan.

Offline. The measurement emitter, the canonical learning-signal aggregator and the
objective planner's ranking run for real; only the Supabase tables, the strategy
ledger store and the org learning profile are in memory.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from app.services import learning_signal_aggregator as lsa
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as pom
from app.services import strategy_performance_ledger as spl
from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key

ORG = "00000000-0000-4000-8000-0000000000e1"


class _Table:
    def __init__(self, sink: list, name: str, fail: bool):
        self.sink, self.name, self.fail = sink, name, fail

    def insert(self, row):
        if self.fail:
            raise RuntimeError("insert refused")
        self.sink.append((self.name, row))
        return self

    def execute(self):
        return type("R", (), {"data": []})()


class _Client:
    def __init__(self, fail: bool = False):
        self.rows: list = []
        self.fail = fail

    def table(self, name):
        return _Table(self.rows, name, self.fail)


class _Ledger:
    """In-memory strategy ledger with the real ranking semantics."""

    def __init__(self):
        self.records: list[tuple[str, str, str, str]] = []

    async def record_from_signal(self, org_id, strategy_key, polarity, *, segment_key="default", metadata=None):
        self.records.append((org_id, strategy_key, polarity, segment_key))

    async def rank_strategies(self, org_id, candidate_keys, *, segment_key="default", provenance=None, environment=None):
        assert provenance == composer.VERIFIED_PLAY_RESULT_SOURCE  # planning reads verified Play results only
        out = []
        for key in candidate_keys:
            mine = [r for r in self.records if r[0] == org_id and r[1] == key and r[3] == segment_key]
            wins = sum(1 for r in mine if r[2] == "positive")
            decided = len(mine)
            out.append({"strategy_key": key, "decided_samples": decided,
                        "win_rate": round(wins / decided, 4) if decided else None})
        return out


class _Profile:
    async def update_segment_weight(self, *_a, **_k):
        return None


@pytest.fixture()
def world(monkeypatch):
    ledger, signals = _Ledger(), _Client()
    aggregator = lsa.LearningSignalAggregator.__new__(lsa.LearningSignalAggregator)
    aggregator.settings = None
    aggregator._client = lambda: signals
    monkeypatch.setattr(lsa, "get_learning_signal_aggregator", lambda *_a, **_k: aggregator)
    monkeypatch.setattr(spl, "get_strategy_performance_ledger", lambda *_a, **_k: ledger)
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                        lambda *_a, **_k: _Profile())
    monkeypatch.setattr("app.outcome_packs.registry.learning_signals",
                        lambda: {"won_revenue": {"improved_event": "business_metric_improved",
                                                 "declined_event": "business_metric_declined"}})
    return ledger, signals


SOURCE = {"connector_id": "test-connector", "environment": "production", "account": "a", "record_id": "42"}


def _route(client, org_id, verified, *, success, actioned=None):
    if actioned is None:
        actioned = _actioned(verified)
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
    assert ledger.records == [(ORG, "play:deal-followup", polarity, "objective:won_revenue")]
    (sig_table, sig), = signals.rows
    assert sig_table == lsa.LearningSignalAggregator.TABLE and sig["strategy_key"] == "play:deal-followup"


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
    assert composer.strategy_evidence(ORG, "won_revenue", ["a-play"]) == {}


def test_verified_outcomes_change_the_next_plan(world):
    """Stage 8 -> 11: outcomes for one Play on this metric reorder a later plan for the same metric."""
    ledger, _ = world
    resources = [_resource("a-play"), _resource("b-play")]
    before = composer.recommend_plan({}, resources, evidence=composer.strategy_evidence(
        ORG, "won_revenue", ["a-play", "b-play"]))
    assert [s["playKey"] for s in before["steps"]] == ["a-play", "b-play"]

    for i in range(5):
        _route(_Client(), ORG, _verified("b-play", i), success=True)
        _route(_Client(), ORG, _verified("a-play", i), success=False)
    evidence = composer.strategy_evidence(ORG, "won_revenue", ["a-play", "b-play"])
    after = composer.recommend_plan({}, resources, evidence=evidence)
    assert [s["playKey"] for s in after["steps"]] == ["b-play", "a-play"]
    assert evidence["b-play"] == {"strategyKey": "play:b-play", "segment": "objective:won_revenue",
                                  "decidedSamples": 5, "winRate": 1.0}
    # Another metric's segment is untouched: no pooling across objectives.
    other = composer.strategy_evidence(ORG, "qualified_pipeline_value", ["a-play", "b-play"])
    assert all(v["decidedSamples"] == 0 for v in other.values())
    # Another tenant sees nothing.
    assert all(v["decidedSamples"] == 0 for v in composer.strategy_evidence(
        "00000000-0000-4000-8000-0000000000e2", "won_revenue", ["b-play"]).values())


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


def test_workspace_id_fences_learning_even_when_workspace_name_is_reused():
    meta = {"learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE,
            "governed_receipt_id": "r", "verified_result_id": "v",
            "measurement_environment": "synthetic", "measurement_environment_id": "workspace-current"}
    own = {"outcome_polarity": "win", "metadata": meta}
    old = {"outcome_polarity": "win", "metadata": {**meta, "verified_result_id": "old",
                                                   "measurement_environment_id": "workspace-old"}}
    legacy = {"outcome_polarity": "win", "metadata": {**meta, "verified_result_id": "legacy",
                                                      "measurement_environment_id": None}}
    assert spl._receipted_rows([own, old, legacy, own], composer.VERIFIED_PLAY_RESULT_SOURCE,
                              "synthetic", "workspace-current") == [own]
