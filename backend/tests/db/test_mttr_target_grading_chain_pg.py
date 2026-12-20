"""MTTR grading through the real chain: a resolved ticket teaches a win only when it beat the Goal's target.

Synthetic and provider-free, on disposable PostgreSQL, reusing the NEXUS-DG-001 chain fixture unchanged:
approved run -> committed receipt -> ACTIONED bridge -> Freshservice recipe measurement -> verified result
-> learning delivery -> strategy ledger -> later plan ranking. Only the ticket re-read is a fixture reader.
The four registered native MTTR Plays are the candidates; nothing broadens eligibility. This proves the
grading mechanism only. Real-world benefit is NOT RUN.
"""
from datetime import datetime, timedelta

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.services import play_outcome_measurement as measurement
from app.services.approved_measurement_source import READ_EXPECTED_SOURCE
from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ENV, GOAL, ORG, PLAN
from tests.db.test_measurement_origin_scope_pg import CONNECTORS
from tests.db.test_nexus_decision_genome_chain_pg import (
    ACCOUNT,
    NOW,
    World,
    _learning_sql,
    _ledger_sql,
    _source,
)

SEGMENT = "objective:mttr"
TARGET = 240  # minutes
CREATED = datetime.fromisoformat("2026-12-08T08:00:00+00:00")
DUE = CREATED + timedelta(minutes=360)  # SLA: 6 hours from creation
FAST, AT_TARGET, SLOW, SLOWEST = ("resolution-copilot", "service-desk-optimization-review",
                                  "stale-ticket-recovery", "sla-rescue")
MTTR_PLAYS = (FAST, AT_TARGET, SLOW, SLOWEST)


def _contract(**target) -> dict:
    return {"contract": {"environmentId": ENV, "metricKey": "mttr", "unit": "minutes",
                         "direction": "decrease", "definitionConfirmed": True,
                         "sourceSystem": "freshservice", "verificationRecipe": "freshservice-ticket-resolution",
                         "target": target}}


class MttrWorld(World):
    def __init__(self, db, monkeypatch):
        super().__init__(db, monkeypatch)
        self.set_goal(_contract(value=TARGET, period="week"))

    def set_goal(self, metrics: dict) -> None:
        self.db.execute("UPDATE goals SET success_metrics=%s WHERE id=%s", (Jsonb(metrics), GOAL))

    def act(self, *args, **kwargs):
        # This prepared v1 fixture seeds its plan. Freeze its contract before the first dispatch only.
        from app.services.objective_performance_identity import performance_contract_identity

        contract, = self.db.execute("SELECT success_metrics->'contract' FROM goals WHERE id=%s", (GOAL,)).fetchone()
        identity = performance_contract_identity(contract)
        if identity:
            self.db.execute("""UPDATE goal_plans SET estimated_impact=estimated_impact || %s
                              WHERE id=%s AND NOT estimated_impact ? 'performanceContractId'""",
                            (Jsonb({"performanceContractId": identity}), PLAN))
        return super().act(*args, **kwargs)

    def resolve(self, row, minutes: float):
        resolved = (CREATED + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")

        def reader(_recipe, record_id, windows):
            record = {"current": {"ticket": {"id": int(record_id), "created_at": "2026-12-08T08:00:00Z",
                                             "due_by": DUE.isoformat().replace("+00:00", "Z"),
                                             "stats": {"resolved_at": resolved}}}, "baseline": None}
            if windows.get(READ_EXPECTED_SOURCE) is not None:
                record["measurement_source"] = _source(int(record_id), ACCOUNT)
            return record
        row = {**row, "created_at": (NOW - timedelta(hours=12)).isoformat()}
        return measurement.measure_actioned_row(self.client, ORG, row, reader=reader, now=NOW)

    def votes(self, play: str):
        return [r["outcome_polarity"] for r in self.ledger(play=play, segment=SEGMENT)]

    def results(self, metric: str):
        return self.rows("intelligence_outcome_events",
                         "metadata->>'metric_key'=%s AND metadata->>'verification_state' LIKE 'VERIFIED%%'",
                         (metric,))

    def evidence(self):
        from app.services import objective_capability_composer as composer
        return composer.strategy_evidence(ORG, "mttr", list(MTTR_PLAYS), environment_name="synthetic",
                                          environment_id=ENV)


@pytest.fixture()
def world(monkeypatch):
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);", CONNECTORS, *_ledger_sql(),
                    *_learning_sql()) as pg, \
            psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        yield MttrWorld(db, monkeypatch)


@requires_pg
def test_faster_wins_equal_abstains_and_worse_loses_through_the_real_chain(world):
    minutes = {FAST: 60, AT_TARGET: TARGET, SLOW: 300, SLOWEST: 1200}
    i = 0
    for play in MTTR_PLAYS:
        for _ in range(MIN_SAMPLES_FOR_UCB):
            i += 1
            summary = world.resolve(world.act(i, play=play), minutes[play])
            assert summary.verified >= 1 and summary.errors == 0, summary.as_dict()

    # Meeting the target contributes elapsed time but no decided sample.
    assert world.votes(FAST) == ["win"] * MIN_SAMPLES_FOR_UCB
    assert world.votes(AT_TARGET) == []
    for play in (SLOW, SLOWEST):
        assert world.votes(play) == ["loss"] * MIN_SAMPLES_FOR_UCB, play
    evidence = world.evidence()
    assert evidence[FAST]["winRate"] == 1.0 and evidence[FAST]["decidedSamples"] == MIN_SAMPLES_FOR_UCB
    assert evidence[AT_TARGET]["decidedSamples"] == 0 and evidence[AT_TARGET]["winRate"] is None
    assert {evidence[p]["winRate"] for p in (SLOW, SLOWEST)} == {0.0}

    # The measurement itself stays honest: every ticket's real time is one counted MTTR value,
    # so the Goal's average is not flattered by dropping slow tickets.
    mttr = world.results("mttr")
    assert len(mttr) == 4 * MIN_SAMPLES_FOR_UCB
    assert all(r["metadata"]["verification_state"] == "VERIFIED SUCCESS" for r in mttr)
    assert [r["metadata"].get("counted_in_total") for r in mttr] == [True] * len(mttr), [(r["after_value"], r["metadata"].get("counted_in_total"), r["metadata"].get("claim_key")) for r in mttr]
    assert sorted(r["after_value"] for r in mttr) == sorted(m for m in minutes.values() for _ in range(MIN_SAMPLES_FOR_UCB))
    grades = {(r["after_value"], r["metadata"]["objective_target_grade"]["beats_target"]) for r in mttr}
    assert grades == {(60.0, True), (240.0, False), (300.0, False), (1200.0, False)}

    # tickets_rescued criteria are unchanged: rescued iff resolved by the SLA due time, whatever MTTR teaches.
    # 60, 240 and 300 minutes are within the 360-minute SLA; 1200 minutes breached it.
    rescued = sorted(r["metadata"]["verification_state"] for r in world.results("tickets_rescued"))
    assert rescued == (["VERIFIED FAILURE"] * MIN_SAMPLES_FOR_UCB + ["VERIFIED SUCCESS"] * 3 * MIN_SAMPLES_FOR_UCB)


@requires_pg
@pytest.mark.parametrize("metrics", [
    _contract(relative=True, requested=20, period="week"),            # no absolute target
    {"contract": {"environmentId": ENV, "metricKey": "tickets_rescued", "unit": "count",
                  "direction": "increase", "target": {"value": 3, "period": "week"}}},  # another metric's Goal
    _contract(value=True, period="week"),                             # not a number
], ids=["relative-target", "other-metric-goal", "boolean-target"])
def test_without_a_usable_target_a_resolved_ticket_teaches_nothing(world, metrics):
    world.set_goal(metrics)
    for i in range(1, MIN_SAMPLES_FOR_UCB + 1):
        summary = world.resolve(world.act(i, play=FAST), 60)
        assert summary.verified >= 1 and summary.errors == 0, summary.as_dict()
    assert world.votes(FAST) == []  # previously: a win for every resolved ticket
    mttr = world.results("mttr")
    assert len(mttr) == MIN_SAMPLES_FOR_UCB and all("objective_target_grade" not in r["metadata"] for r in mttr)


@requires_pg
def test_the_grade_is_frozen_at_measurement_and_replay_adds_nothing(world):
    summary = world.resolve(world.act(1, play=SLOW), 300)
    assert summary.verified >= 1, summary.as_dict()
    assert world.votes(SLOW) == ["loss"]
    # A later, looser target does not rewrite a decided vote, and a rerun records nothing new.
    world.set_goal(_contract(value=10_000, period="week"))
    signals = len(world.rows("intelligence_learning_signals"))
    assert world.resolve(world.bridge(1), 300).verified == 0
    assert world.votes(SLOW) == ["loss"] and len(world.rows("intelligence_learning_signals")) == signals
    # Re-delivering the stored result directly reproduces the same loss, not a win from the new target.
    from app.services.verified_play_learning import deliver_verified_play_learning
    result, = world.results("mttr")
    assert deliver_verified_play_learning(world.client, ORG, result["id"]) == "complete"
    assert world.votes(SLOW) == ["loss"] and len(world.rows("intelligence_learning_signals")) == signals


@requires_pg
def test_predeclared_120_minute_reference_controls_and_a_reversed_observation(world):
    # NEXUS-DG-001 amendment 2: against a 120-minute reference, 60 improves, 120 is unchanged and 180 is
    # worse; neither equal nor worse earns a positive vote. A resolution stamped before creation is invalid.
    world.set_goal(_contract(value=120, period="week"))
    minutes = {FAST: 60, AT_TARGET: 120, SLOW: 180, SLOWEST: -60}
    for i, play in enumerate(MTTR_PLAYS, start=1):
        summary = world.resolve(world.act(i, play=play), minutes[play])
        assert summary.errors == 0, summary.as_dict()
    assert world.votes(FAST) == ["win"]
    assert world.votes(AT_TARGET) == [] and world.votes(SLOW) == ["loss"]
    assert world.votes(SLOWEST) == []  # reversed: inconclusive, no positive credit
    grades = {r["after_value"]: r["metadata"].get("objective_target_grade") for r in world.results("mttr")}
    assert {v: g["beats_target"] for v, g in grades.items() if g} == {60.0: True, 120.0: False, 180.0: False}
    assert set(grades) == {60.0, 120.0, 180.0}
    counted = [r["after_value"] for r in world.results("mttr") if r["metadata"]["counted_in_total"]]
    assert len(counted) == 3 and sum(counted) / len(counted) == 120.0


@requires_pg
@pytest.mark.parametrize("change", ["edited-target", "missing-identity", "foreign-receipt"])
def test_prepared_run_requires_its_own_reference_and_receipt(world, change):
    row = world.act(1, play=FAST)
    if change == "edited-target":
        world.set_goal(_contract(value=600, period="week"))
    elif change == "missing-identity":
        world.db.execute("UPDATE goal_plans SET estimated_impact=estimated_impact-'performanceContractId'")
    else:
        other = world.act(2, play=SLOW)
        row["metadata"]["governed_receipt"]["receiptId"] = other["metadata"]["governed_receipt"]["receiptId"]
    summary = world.resolve(row, 60)
    assert summary.errors == 0 and not world.votes(FAST)
    result, = world.results("mttr")
    assert result["after_value"] == 60 and "objective_target_grade" not in result["metadata"]
