"""NEXUS-DG-001 stages 8 and 11 on the objective path: verified outcome -> strategy ledger -> later plan.

Offline. The measurement emitter, the durable learning delivery and the
objective planner's ranking run for real; only the Supabase tables, the strategy
ledger store and the org learning profile are in memory.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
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
    def __init__(self, client, name):
        self.client, self.name = client, name
        self.filters = []
        self.cap = 1000
        self.new = None

    def select(self, *_): return self
    def eq(self, key, value):
        self.filters.append((key, value))
        return self
    def limit(self, cap):
        self.cap = cap
        return self
    def insert(self, row):
        self.new = deepcopy(row)
        return self

    def execute(self):
        client = self.client
        sink = client.rows if self.name == pom.LEDGER else client.signals.rows if self.name == lsa.LearningSignalAggregator.TABLE else client.strategy_rows
        if self.new is not None:
            if client.fail or client.fail_table == self.name:
                raise RuntimeError("insert refused")
            sink.append((self.name, self.new))
            if self.name == "strategy_performance_records":
                row = self.new
                client.ledger.records.append((row["org_id"], row["strategy_key"],
                    "positive" if row["outcome_polarity"] == "win" else "negative", row["segment_key"],
                    row["metadata"]["measurement_environment"], row["metadata"]["measurement_environment_id"]))
            if client.ambiguous_table == self.name:
                client.ambiguous_table = None
                return type("R", (), {"data": []})()
            return type("R", (), {"data": [self.new]})()
        def get(row, key):
            if "->>" in key:
                field, nested = key.split("->>")
                value = (row.get(field) or {}).get(nested)
                return str(value).lower() if isinstance(value, bool) else value
            return row.get(key)
        rows = [r for name, r in [*client.stored, *sink] if name == self.name
                and all(get(r, key) == value for key, value in self.filters)]
        return type("R", (), {"data": deepcopy(rows[:self.cap])})()


class _Client:
    def __init__(self, fail: bool = False):
        self.rows: list = []
        self.stored: list = []
        self.strategy_rows: list = []
        self.profile_updates: list = []
        self.fail = fail
        self.fail_table = None
        self.ambiguous_table = None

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
                              environment=None, environment_id=None, decision_at=None):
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
    monkeypatch.setattr(_Client, "signals", signals, raising=False)
    monkeypatch.setattr(_Client, "ledger", ledger, raising=False)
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
    verified = deepcopy(verified)
    actioned = deepcopy(actioned)
    for row in (verified, actioned):
        row.update(org_id=org_id, outcome_event="play_business_result")
    actioned["metadata"]["objective_environment_id"] = run_workspace
    verified["metadata"].update(source_of_record_verified=True,
        verification_state="VERIFIED SUCCESS" if success else "VERIFIED FAILURE", counted_in_total=success)
    client.stored.extend((pom.LEDGER, row) for row in (verified, actioned))
    client.stored.append(("workflow_runs", {
        "id": verified["workflow_run_id"], "org_id": org_id,
        "environment": ENVIRONMENT, "environment_id": WORKSPACE,
        "parameters": {"_core_objective_environment": WORKSPACE},
    }))
    return pom._emit_learning(client, org_id, verified, success=success, actioned=actioned)


def _actioned(verified):
    m = verified["metadata"]
    return {"id": m["verified_from_actioned_outcome_id"], "workflow_run_id": verified["workflow_run_id"],
            "created_at": "2026-11-29T00:00:00+00:00",
            "metadata": {"verification_state": "ACTIONED", "objective_id": m["objective_id"],
                         "objective_environment_id": WORKSPACE,
                         "governed_receipt": deepcopy(m["governed_receipt"])}}


def _verified(play_key: str, i: int = 0) -> dict[str, Any]:
    return {"id": f"ver-{play_key}-{i}", "entity_type": "deal", "entity_id": f"o-{i}", "workflow_run_id": f"run-{i}",
            "before_value": 100.0, "after_value": 150.0, "measured_at": "2026-12-01T00:00:00+00:00",
            "metadata": {"metric_key": "won_revenue", "play_key": play_key, "objective_id": "obj-1",
                         "currency": "USD", "business_effective_date": "2026-11-30",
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
def test_verified_result_reaches_the_strategy_ledger_through_durable_delivery(world, success, polarity):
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


@pytest.mark.parametrize("success", [True, False])
@pytest.mark.parametrize("change", ["no_receipt", "other_run", "source_mismatch", "receipt_without_source", "different_receipt", "neither_source"])
def test_result_without_its_own_receipt_or_source_is_never_routed(world, change, success):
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
    status = _route(client, ORG, verified, success=success, actioned=actioned)
    if success:
        # Governed won revenue without its own sealed provenance cannot even
        # emit an informational positive learning event.
        assert status == "ineligible" and not client.rows
    else:
        # Retain the generic informational-only negative delivery invariant.
        assert status == "complete"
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


@pytest.mark.parametrize("change", ["missing", "duplicate", "foreign_org", "foreign_id",
                                    "wrong_name", "wrong_workspace", "missing_marker", "wrong_marker"])
def test_learning_workspace_requires_independent_run_binding(change):
    from app.services.verified_play_learning import _bound_learning_workspace
    client = _Client()
    run = {"id": "run-1", "org_id": ORG, "environment": ENVIRONMENT,
           "environment_id": WORKSPACE, "parameters": {"_core_objective_environment": WORKSPACE}}
    if change == "duplicate":
        client.stored.append(("workflow_runs", deepcopy(run)))
    elif change == "foreign_org":
        run["org_id"] = "foreign"
    elif change == "foreign_id":
        run["id"] = "run-2"
    elif change == "wrong_name":
        run["environment"] = "staging"
    elif change == "wrong_workspace":
        run["environment_id"] = OTHER_WORKSPACE
    elif change == "missing_marker":
        run["parameters"] = {}
    elif change == "wrong_marker":
        run["parameters"]["_core_objective_environment"] = OTHER_WORKSPACE
    if change != "missing":
        client.stored.append(("workflow_runs", run))
    assert _bound_learning_workspace(client, ORG, "run-1", WORKSPACE, ENVIRONMENT) is None


def test_second_workspace_is_eligible_when_its_own_run_is_bound():
    from app.services.verified_play_learning import _bound_learning_workspace
    client = _Client()
    client.stored.append(("workflow_runs", {
        "id": "run-1", "org_id": ORG, "environment": ENVIRONMENT,
        "environment_id": OTHER_WORKSPACE,
        "parameters": {"_core_objective_environment": OTHER_WORKSPACE},
    }))
    assert _bound_learning_workspace(client, ORG, "run-1", OTHER_WORKSPACE, ENVIRONMENT) == OTHER_WORKSPACE
    assert _bound_learning_workspace(client, ORG, "run-1", WORKSPACE, ENVIRONMENT) is None


def test_learning_scope_read_error_retries_without_unscoped_delivery(world, monkeypatch):
    ledger, signals = world
    client = _Client()
    verified = _verified("deal-followup")
    original = client.table
    def fault(table):
        if table == "workflow_runs":
            raise RuntimeError("run lookup temporarily unavailable")
        return original(table)
    monkeypatch.setattr(client, "table", fault)
    assert _route(client, ORG, verified, success=True) == "pending"
    assert not client.rows and not ledger.records and not signals.rows
    monkeypatch.setattr(client, "table", original)
    assert pom._emit_learning(client, ORG, verified, success=False) == "complete"
    assert len(ledger.records) == len(signals.rows) == 1


@pytest.mark.asyncio
async def test_legacy_ranking_cannot_consume_scoped_play_receipts(monkeypatch):
    receipt = {"learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE, "governed_receipt_id": "r1",
               "verified_result_id": "v1", "measurement_environment": ENVIRONMENT,
               "measurement_environment_id": WORKSPACE}
    from tests.services.test_nexus_strategy_scope_page import Query
    clock = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(spl, "_now", lambda: clock)
    # The legacy path's wall clock uses real time: only its provenance predicate
    # is under test; use a current timestamp for the ordinary feedback row.
    common = {"org_id": ORG, "strategy_key": "play:deal-followup",
              "segment_key": "objective:won_revenue"}
    rows = [{**common, "id": "001", "created_at": clock.isoformat(),
             "outcome_polarity": "win", "metadata": receipt},
            {**common, "id": "002", "created_at": datetime.now(timezone.utc).isoformat(),
             "outcome_polarity": "loss", "metadata": {}}]
    ledger = spl.StrategyPerformanceLedger.__new__(spl.StrategyPerformanceLedger)
    monkeypatch.setattr(ledger, "_client", lambda: SimpleNamespace(table=lambda _: Query(rows)))
    args = (ORG, "play:deal-followup")
    legacy = await ledger.get_strategy_stats(*args)
    scope = {"segment_key": "objective:won_revenue", "provenance": composer.VERIFIED_PLAY_RESULT_SOURCE,
             "environment": ENVIRONMENT}
    incomplete = await ledger.get_strategy_stats(*args, **scope)
    scoped = await ledger.get_strategy_stats(*args, **scope, environment_id=WORKSPACE)
    outside = await ledger.get_strategy_stats(*args, **scope, environment_id=OTHER_WORKSPACE)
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


def test_receipt_replays_cannot_manufacture_five_samples_or_cross_play_credit():
    def row(receipt, result, *, key="play:a", polarity="win"):
        return {"strategy_key": key, "outcome_polarity": polarity,
                "metadata": {"learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE,
                             "governed_receipt_id": receipt, "verified_result_id": result}}
    rows = [row("one", f"replay-{i}") for i in range(5)]
    assert len(spl._receipted_rows(rows, composer.VERIFIED_PLAY_RESULT_SOURCE)) == 1
    assert spl._receipted_rows(rows + [row("one", "contradiction", polarity="loss")],
                               composer.VERIFIED_PLAY_RESULT_SOURCE) == []
    assert spl._receipted_rows(rows + [row("one", "copied", key="play:b")],
                               composer.VERIFIED_PLAY_RESULT_SOURCE) == []
    assert spl._receipted_rows([row("one", "same"), row("two", "same")],
                               composer.VERIFIED_PLAY_RESULT_SOURCE) == []


@pytest.mark.parametrize("count,rate", [(True, 1.0), (5, float("nan")), (5, 1.5), (5, True), ("5", 1)])
def test_invalid_statistics_are_neutral_not_an_execution_preference(count, rate):
    assert composer._evidence_rank({"decidedSamples": count, "winRate": rate}) == 0.5


@pytest.mark.asyncio
async def test_verified_cohort_read_is_scoped_complete_and_deduplicates_across_candidates(monkeypatch):
    from types import SimpleNamespace

    base = {"learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE, "measurement_environment": "synthetic",
            "measurement_environment_id": "workspace"}
    rows = [{"id": "001", "strategy_key": "play:a", "outcome_polarity": "win",
             "metadata": {**base, "governed_receipt_id": "r", "verified_result_id": "v"}}]
    filters = {}
    clock = datetime(2026, 12, 16, tzinfo=timezone.utc)
    monkeypatch.setattr(spl, "_now", lambda: clock)
    rows[0]["created_at"] = clock.isoformat()

    class Query:
        def __init__(self): self.cursor = ""; self.cap = None; self.lower = self.upper = None
        def select(self, *_, count): assert count == "exact"; return self
        def eq(self, key, value): filters[key] = value; return self
        def gte(self, key, value):
            assert key == "created_at"; self.lower = value; return self
        def lte(self, key, value):
            assert key == "created_at"; self.upper = value; return self
        def order(self, *_): return self
        def gt(self, _, value): self.cursor = value; return self
        def limit(self, cap): self.cap = cap; return self
        def execute(self):
            assert self.lower == (clock - timedelta(days=30)).isoformat()
            assert self.upper == clock.isoformat()
            remaining = sorted((r for r in rows if r["id"] > self.cursor
                                and self.lower <= r["created_at"] <= self.upper), key=lambda r: r["id"])
            return SimpleNamespace(data=remaining[:self.cap], count=len(remaining))

    ledger = spl.StrategyPerformanceLedger.__new__(spl.StrategyPerformanceLedger)
    from app.services.verified_play_learning import ERASURE_EVENT, EVENT_TABLE

    class Markers(Query):
        def __init__(self):
            super().__init__()
            self.scope = {}

        def eq(self, key, value):
            self.scope[key] = value
            return self

        def execute(self):
            assert self.scope == {"org_id": ORG, "outcome_event": ERASURE_EVENT}
            return SimpleNamespace(data=[], count=0)

    ledger._client = lambda: SimpleNamespace(table=lambda name: Markers() if name == EVENT_TABLE else Query())

    async def read():
        return await ledger.rank_strategies(ORG, ["play:a", "play:b"], segment_key="objective:won_revenue",
                                            provenance=composer.VERIFIED_PLAY_RESULT_SOURCE,
                                            environment="synthetic", environment_id="workspace")

    stats = await read()
    assert {s["strategy_key"]: s["decided_samples"] for s in stats} == {"play:a": 1, "play:b": 0}
    assert filters == {"org_id": ORG, "segment_key": "objective:won_revenue",
                       "metadata->>learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE,
                       "metadata->>measurement_environment": "synthetic",
                       "metadata->>measurement_environment_id": "workspace"}
    future = {**rows[0], "id": "future", "created_at": (clock+timedelta(seconds=1)).isoformat(),
              "metadata": {**base, "governed_receipt_id": "future-r", "verified_result_id": "future-v"}}
    rows.append(future)
    assert {s["strategy_key"]: s["decided_samples"] for s in await read()} == {"play:a": 1, "play:b": 0}
    rows.pop()
    rows.append({**rows[0], "id": "002", "strategy_key": "play:b"})
    assert all(s["decided_samples"] == 0 for s in await read())
    rows[:] = [{**rows[0], "id": f"{i:05d}"} for i in range(spl.VERIFIED_COHORT_PAGE_SIZE + 1)]
    assert {s["strategy_key"]: s["decided_samples"] for s in await read()} == {"play:a": 1, "play:b": 0}
    rows[:] = [{**rows[0], "id": f"{i:05d}"} for i in range(spl.VERIFIED_COHORT_LIMIT + 1)]
    assert await read() == []


def test_partial_candidate_cohort_is_not_interpreted_as_zero_samples(monkeypatch):
    class Partial:
        async def rank_strategies(self, *_a, **_k):
            return [{"strategy_key": "play:a", "decided_samples": 5, "win_rate": 1.0}]
    monkeypatch.setattr(spl, "get_strategy_performance_ledger", lambda *_a: Partial())
    assert composer.strategy_evidence(ORG, "won_revenue", ["a", "b"], environment_id="scope") == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["missing_count", "changed_count", "stalled_cursor", "empty_page"])
async def test_incomplete_or_mutating_cohort_never_becomes_a_ranking(monkeypatch, mode):
    from types import SimpleNamespace
    monkeypatch.setattr(spl, "VERIFIED_COHORT_PAGE_SIZE", 1)
    base = {"strategy_key": "play:a", "outcome_polarity": "win", "metadata": {
        "learning_source": composer.VERIFIED_PLAY_RESULT_SOURCE,
        "measurement_environment": "synthetic", "measurement_environment_id": "workspace",
        "governed_receipt_id": "r", "verified_result_id": "v"}}
    replies = [SimpleNamespace(data=[{**base, "id": "001"}], count=None if mode == "missing_count" else 2),
               SimpleNamespace(data=[] if mode == "empty_page" else [
                   {**base, "id": "001" if mode == "stalled_cursor" else "002"}],
                   count=2 if mode == "changed_count" else 1)]

    class Query:
        def select(self, *_, **_kw): return self
        def eq(self, *_): return self
        def gte(self, *_): return self
        def lte(self, *_): return self
        def gt(self, *_): return self
        def order(self, *_): return self
        def limit(self, *_): return self
        def execute(self): return replies.pop(0)

    ledger = spl.StrategyPerformanceLedger.__new__(spl.StrategyPerformanceLedger)
    ledger._client = lambda: SimpleNamespace(table=lambda _: Query())
    assert await ledger.rank_strategies(ORG, ["play:a"], segment_key="objective:won_revenue",
                                       provenance=composer.VERIFIED_PLAY_RESULT_SOURCE,
                                       environment="synthetic", environment_id="workspace") == []


@pytest.mark.parametrize("table", ["intelligence_outcome_events", "intelligence_learning_signals", "strategy_performance_records"])
@pytest.mark.parametrize("ambiguous", [False, True])
def test_partial_delivery_recovers_once_without_remeasuring(world, table, ambiguous):
    ledger, signals = world
    client = _Client()
    if ambiguous:
        client.ambiguous_table = table
    else:
        client.fail_table = table
    verified = _verified("deal-followup")
    assert _route(client, ORG, verified, success=True) == "pending"
    client.fail_table = None
    # Replay a stored decision, with contradictory caller hints.
    assert pom._emit_learning(client, ORG, verified, success=False, actioned={}) == "complete"
    assert pom._emit_learning(client, ORG, verified, success=False) == "complete"
    assert len(client.rows) == len(signals.rows) == len(client.strategy_rows) == 1
    assert ledger.records == [(ORG, "play:deal-followup", "positive", "objective:won_revenue", ENVIRONMENT, WORKSPACE)]
    assert client.strategy_rows[0][1]["created_at"] == verified["measured_at"]


def test_conflicting_legacy_delivery_does_not_create_another_signal(world):
    client = _Client()
    verified = _verified("deal-followup")
    assert _route(client, ORG, verified, success=True) == "complete"
    client.rows[0][1]["id"] = "legacy-random-id"
    assert pom._emit_learning(client, ORG, verified, success=True) == "complete"
    client.rows[0][1]["metadata"]["strategy_key"] = "play:other"
    assert pom._emit_learning(client, ORG, verified, success=True) == "pending"
    assert len(client.rows) == 1


@pytest.mark.parametrize("change", ["same_day", "before_action", "after_read", "missing_currency", "zero_delta"])
def test_governed_revenue_learning_rejects_unverified_monetary_basis(world, change):
    ledger, signals = world
    verified = _verified("deal-followup")
    if change == "zero_delta":
        verified["after_value"] = verified["before_value"]
    elif change == "missing_currency":
        verified["metadata"].pop("currency")
    else:
        verified["metadata"]["business_effective_date"] = {
            "same_day": "2026-11-29", "before_action": "2026-11-28", "after_read": "2026-12-02",
        }[change]
    client = _Client()
    assert _route(client, ORG, verified, success=True) == "ineligible"
    assert client.rows == signals.rows == ledger.records == []
