"""NEXUS-DG-001 adversarial matrix on the Play-learning path (M1 Gate 4).

Covers the cases the Gate 4 assessment found missing: contradictory outcomes on
one receipt (A), delayed outcomes (B), revocation after a shadow candidate
exists (C) and erasure (D).

What runs for real (unchanged production code):

* ``play_outcome_measurement.measure_actioned_row`` (decision write, claim and
  decision uniqueness, ``_emit_learning``) and ``recover_play_learning``;
* ``verified_play_learning.deliver_verified_play_learning`` (all three channels) and
  ``erase_play_learning_inputs``;
* ``strategy_performance_ledger.StrategyPerformanceLedger`` (``_shadow_play_candidate``,
  ``rank_strategies`` -> ``_rank_verified_cohort`` -> ``_available_rows`` -> ``_receipted_rows``);
* ``objective_qualification_scope.allows_verified_reuse`` and
  ``objective_execution_scope.active_environment_id``;
* ``objective_capability_composer.plan_objective`` -> ``strategy_evidence`` ->
  ``recommend_plan`` (the "later plan").

What is a fixture: the in-memory PostgREST-shaped store
(``app.outcome_packs.memory_store.MemoryStore``, which mirrors the ledger's
partial unique indexes), the provider re-read (a reader function), the approved
run/receipt/ACTIONED row (``approved_action``), and the planner's candidate
inventory (``org_context``, ``discover_resources``, ``compose``,
``assess_feasibility``, ``summarize`` are stubbed exactly as the existing
qualification tests stub them). The qualification flags live on this module's
own ``SimpleNamespace`` settings object only; no global setting is changed, no
provider, model or network is used.

Founder decisions of 2026-12-18 (code-health register CH-31..CH-33): a vote delivered late
is not backdated for ranking (B), Play-learning inputs have one erasure path that
reconciliation respects (D), and the per-metric decision rule is kept and pinned (A). No
``test_recorded_gap_*`` test remains in this module.
"""
from __future__ import annotations

import inspect
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

import pytest

from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services import strategy_performance_ledger as spl
from app.services import verified_play_learning as vpl
from app.services.verified_play_learning import (
    DELIVERED_AT, ERASURE_EVENT, EVENT_TABLE, SIGNAL_TABLE, SOURCE, STRATEGY_TABLE,
    deliver_verified_play_learning, erase_play_learning_inputs,
)
from tests.services.test_m1_consolidated_objective_lifecycle import approved_action, resource
from tests.services.test_objective_performance_intelligence import ENV, NOW, OBJ, ORG, add_plan, fixture, uid

METRIC = "won_revenue"
SEGMENT = f"objective:{METRIC}"
PLAY, RIVAL = "b", "a"          # with no usable evidence the planner orders by key: [a, b]
NEUTRAL, LEARNED = [RIVAL, PLAY], [PLAY, RIVAL]
THRESHOLD = spl.MIN_SAMPLES_FOR_UCB
T0 = NOW - timedelta(days=6)    # 2026-12-10T00:00Z: first approved write


class World:
    def __init__(self, monkeypatch):
        self.db, contract = fixture()
        self.db.table("environments").update({"name": "staging"}).eq("id", ENV).execute()
        contract.update(metricKey=METRIC, unit="currency", sourceSystem="hubspot",
                        verificationRecipe="crm-deal-progress", definition="Won revenue", direction="increase",
                        target={"value": 100000, "currency": "USD", "period": "month", "window": {
                            "kind": "dated", "timezone": "UTC", "start": "2026-12-01", "end": "2026-12-31"}})
        self.db.table("goals").update({"success_metrics": {"contract": contract},
                                      "created_at": (T0 - timedelta(days=1)).isoformat()}).eq("id", OBJ).execute()
        self.contract = contract
        # The qualification scope exists only on this object.
        self.settings = SimpleNamespace(
            app_env="test", supabase_url="http://127.0.0.1:54321",
            objective_verified_reuse_qualification_enabled=True,
            objective_verified_reuse_qualification_org_id=ORG,
            objective_verified_reuse_qualification_environment_id=ENV)
        monkeypatch.setattr(spl, "get_supabase_client", lambda *_a, **_k: self.db)
        # Wiring only: the real ledger class, bound to the settings the caller passes
        # (the planner) or to this world's current settings (the delivery path, which
        # production resolves through get_settings()).
        monkeypatch.setattr(spl, "get_strategy_performance_ledger",
                            lambda settings=None: spl.StrategyPerformanceLedger(
                                settings if settings is not None else self.settings))
        monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
        monkeypatch.setattr(composer, "org_context",
                            lambda *_a, **_k: {"connected": [], "blocks": [], "webResearch": {}, "plan": {}})
        monkeypatch.setattr(composer, "discover_resources", lambda *_a, **_k: [resource(RIVAL), resource(PLAY)])
        monkeypatch.setattr(composer, "compose", lambda *_a, **_k: {})
        monkeypatch.setattr(composer, "assess_feasibility", lambda *_a, **_k: {})
        monkeypatch.setattr(composer, "summarize", lambda *_a, **_k: "")

    # -- fixtures at the provider/approval boundary ---------------------------------
    def act(self, n: int, *, play: str = PLAY, at: datetime | None = None):
        """One approved, committed, receipt-bound CRM write in the staging workspace.

        Each write is claimed under its own saved plan revision (one Play claim per revision).
        """
        return approved_action(self.db, add_plan(self.db, self.contract, n), n,
                               at or T0 + timedelta(minutes=n), environment="staging", play=play)

    def measure(self, action, source, at: datetime, *, won: bool):
        """Independent source re-read at ``at`` through the real measurement engine."""
        business_date = (datetime.fromisoformat(action["created_at"]).date() + timedelta(days=1)).isoformat()

        def reader(_recipe, record, _windows):
            assert record == source["record_id"]
            return {"current": {"evidence": {"stage_outcome": "won" if won else "lost", "amount": 125,
                                             "currency": "USD", "closedate": business_date}},
                    "measurement_source": source}
        return measurement.measure_actioned_row(self.db, ORG, action, reader=reader, now=at)

    def outcome(self, n: int, at: datetime, *, won: bool, play: str = PLAY):
        action, source = self.act(n, play=play)
        summary = self.measure(action, source, at, won=won)
        assert not summary.errors and (summary.verified if won else summary.failed), summary.as_dict()
        return action, source

    # -- reads ----------------------------------------------------------------------
    def decisions(self, action) -> list[dict]:
        return [r for r in self.db.rows(EVENT_TABLE)
                if r.get("outcome_event") == "play_business_result"
                and (r.get("metadata") or {}).get("verified_from_actioned_outcome_id") == action["id"]
                and (r.get("metadata") or {}).get("metric_key") == METRIC]

    def votes(self, play: str = PLAY) -> list[dict]:
        return [r for r in self.db.rows(STRATEGY_TABLE)
                if r["segment_key"] == SEGMENT and r["strategy_key"] == f"play:{play}"]

    def receipt_votes(self, action, segment: str | None = SEGMENT) -> list[dict]:
        receipt = action["metadata"]["governed_receipt"]["receiptId"]
        return [r for r in self.db.rows(STRATEGY_TABLE) if r["metadata"].get("governed_receipt_id") == receipt
                and segment in (None, r["segment_key"])]

    def learning_rows(self, segment: str | None = None) -> dict[str, list[dict]]:
        """Stored rows of the three learning channels; optionally one metric cohort's delivered rows."""
        def keep(table, row):
            if segment is None:
                return True
            if table == STRATEGY_TABLE:
                return row["segment_key"] == segment
            return row.get("department") == segment     # delivered learning events and signals
        return {table: deepcopy([r for r in self.db.rows(table) if keep(table, r)])
                for table in (EVENT_TABLE, SIGNAL_TABLE, STRATEGY_TABLE)}

    def later_plan(self, at: datetime, *, settings=None) -> dict:
        """The production planner at one trusted decision instant."""
        return composer.plan_objective(
            self.db, ORG, "Grow won revenue", metric_key=METRIC, environment_name="staging",
            settings=settings if settings is not None else self.settings,
            existing_contract=self.contract, decision_at=at)

    def view(self, at: datetime, *, settings=None) -> tuple[list[str], bool, dict[str, dict]]:
        """(step order, whether evidence ranked the plan, per-Play evidence) of a later plan."""
        plan = self.later_plan(at, settings=settings)["plan"]
        return ([s["playKey"] for s in plan["steps"]],
                plan.get("strategySelection", {}).get("evidenceUsed", False),
                {s["playKey"]: s["strategyEvidence"] for s in plan["steps"] if "strategyEvidence" in s})

    def delivered(self, org: str = ORG) -> dict[str, list[dict]]:
        """What the Play-learning path delivered for one organization, per learning channel."""
        return {table: deepcopy([r for r in self.db.rows(table) if r["org_id"] == org
                                 and (r.get("metadata") or {}).get("learning_source") == SOURCE])
                for table in LEARNING_TABLES}

    def markers(self, org: str = ORG) -> list[dict]:
        return deepcopy([r for r in self.db.rows(EVENT_TABLE)
                         if r["org_id"] == org and r.get("outcome_event") == ERASURE_EVENT])

    def untouched(self) -> dict[str, list[dict]]:
        """Everything erasure must leave alone: receipts, runs, plans, ACTIONED rows and verified decisions."""
        kept = {table: deepcopy(self.db.rows(table))
                for table in ("write_invoke_idempotency", "workflow_runs", "play_runs", "goal_plans", "goals")}
        kept["decisions"] = deepcopy([r for r in self.db.rows(EVENT_TABLE)
                                      if r.get("outcome_event") == "play_business_result"])
        return kept

    def mirror_into(self, org: str) -> dict[str, list[dict]]:
        """Another tenant holding the same delivered rows (same receipt ids), under its own row ids."""
        for table, rows in self.delivered().items():
            for row in rows:
                self.db.table(table).insert({**row, "org_id": org,
                                             "id": str(uuid5(NAMESPACE_URL, f"{org}:{row['id']}"))}).execute()
        return self.delivered(org)

    def reconcile(self, at: datetime) -> dict[str, int]:
        """The scheduled reconciliation (one complete scan: fewer rows than the limit)."""
        return measurement.recover_play_learning(self.db, org_id=ORG, limit=1000, now=at)


@pytest.fixture()
def world(monkeypatch):
    return World(monkeypatch)


M = T0 + timedelta(days=2)       # 2026-12-12T00:00Z: independent re-reads start here
LEARNING_TABLES = (EVENT_TABLE, SIGNAL_TABLE, STRATEGY_TABLE)
OTHER_ORG = uid(424242)


def _candidate(row: dict) -> str:
    return row["metadata"]["learning_candidate"]["id"]


# --------------------------------------------------------------------------- A. contradiction


@pytest.mark.parametrize("first_won", [True, False], ids=["success_then_failure", "failure_then_success"])
def test_a_contradictory_reread_of_one_receipt_keeps_the_first_decision_and_one_credit(world, first_won):
    """Production rule 1 (measurement layer): the first decision per (ACTIONED row, metric, source record) is final.

    ``measure_actioned_row`` skips a measurement whose ``decision_key`` is already in
    ``_existing_decisions`` (play_outcome_measurement.py), and the ledger's partial unique index
    ``intelligence_outcome_events_play_decision_uniq`` (mirrored by MemoryStore) refuses a second row.
    So a later re-read that contradicts the first verified result writes no second decision, emits no
    second learning signal, and a later plan still sees exactly one vote for that receipt.

    The Play that receives the outcomes is chosen so that the fifth vote visibly reorders the plan:
    five wins lift ``b`` above ``a``; five losses push ``a`` below ``b``.
    """
    play = PLAY if first_won else RIVAL
    for n in range(1, THRESHOLD):
        world.outcome(n, M + timedelta(minutes=n), won=first_won, play=play)
    assert world.view(M + timedelta(hours=1))[:2] == (NEUTRAL, False)        # four votes: below the minimum
    action, source = world.outcome(THRESHOLD, M + timedelta(minutes=THRESHOLD), won=first_won, play=play)
    learned = world.view(M + timedelta(hours=1))
    assert learned[:2] == (LEARNED, True)
    assert learned[2][play]["decidedSamples"] == THRESHOLD and learned[2][play]["winRate"] == float(first_won)
    stored, cohort = world.learning_rows(), world.learning_rows(SEGMENT)
    first, = world.decisions(action)

    # The same receipt is re-read later and the source now says the opposite.
    summary = world.measure(action, source, M + timedelta(hours=3), won=not first_won)
    assert not summary.errors and not summary.learning_pending, summary.as_dict()
    assert world.decisions(action) == [first]                                   # no second decision on this metric
    assert world.learning_rows(SEGMENT) == cohort                               # no event, signal or vote added or altered
    if first_won:
        # Every metric of the write was decided by the first read: the contradiction writes nothing at all.
        assert (summary.verified, summary.failed, summary.assisted) == (0, 0, 0), summary.as_dict()
        assert world.learning_rows() == stored
    # (failure_then_success: a metric the failed read left pending is characterized separately below.)
    vote, = world.receipt_votes(action)
    assert vote["outcome_polarity"] == ("win" if first_won else "loss")
    # Replaying the stored decision's delivery is an acknowledgement, never a second credit.
    assert deliver_verified_play_learning(world.db, ORG, first["id"], delivered_at=M + timedelta(hours=3)) == "complete"
    assert world.learning_rows(SEGMENT) == cohort
    assert world.view(M + timedelta(hours=4)) == learned                        # exactly one credit, still five votes


@pytest.mark.parametrize("first_won", [True, False], ids=["success_then_failure", "failure_then_success"])
def test_a_two_stored_opposite_decisions_on_one_receipt_cancel_out_in_later_plans(world, first_won):
    """Production rule 2 (learning layer, defence in depth): an ambiguous receipt votes for nobody.

    The measurement layer and the decision index refuse to write a second decision for the same
    decision key (test above). This case covers a contradicting verified decision that reaches the
    ledger anyway under another decision key (a legacy row, or a second source record of the same
    write): the second decision row is inserted directly because no production writer will create it.
    Everything after that insert is production code: ``deliver_verified_play_learning`` delivers it as
    its own receipt-idempotent vote, and ``_receipted_rows`` (strategy_performance_ledger.py) then
    excludes the whole receipt because it carries two (strategy, polarity) identities.

    The pinned rule is therefore neither "latest wins" nor "first wins": the stale credit is dropped
    and the contradiction is not counted either, so the receipt contributes zero votes.
    """
    play = PLAY if first_won else RIVAL
    for n in range(1, THRESHOLD):
        world.outcome(n, M + timedelta(minutes=n), won=first_won, play=play)
    action, _source = world.outcome(THRESHOLD, M + timedelta(minutes=THRESHOLD), won=first_won, play=play)
    learned = world.view(M + timedelta(hours=1))
    assert learned[:2] == (LEARNED, True) and learned[2][play]["decidedSamples"] == THRESHOLD
    first, = world.decisions(action)
    first_vote, = world.receipt_votes(action)
    assert _candidate(first_vote) in learned[2][play]["learningCandidateIds"]

    second = deepcopy(first)
    second["id"] = uid(70001)
    second["measured_at"] = (M + timedelta(hours=3)).isoformat()
    second["metadata"].update(
        verification_state="VERIFIED FAILURE" if first_won else "VERIFIED SUCCESS",
        counted_in_total=not first_won,
        decision_key=first["metadata"]["decision_key"] + "|second-read")
    world.db.table(EVENT_TABLE).insert(second).execute()
    assert deliver_verified_play_learning(world.db, ORG, second["id"],
                                          delivered_at=M + timedelta(hours=3)) == "complete"

    votes = world.receipt_votes(action)
    assert sorted(v["outcome_polarity"] for v in votes) == ["loss", "win"]     # both stored, append-only
    assert {_candidate(v) for v in votes} == {_candidate(first_vote)}          # still one candidate per receipt
    order, used, evidence = world.view(M + timedelta(hours=4))
    assert (order, used) == (NEUTRAL, False)                                   # the stale credit no longer ranks
    assert evidence[play]["decidedSamples"] == THRESHOLD - 1                   # neither vote of the receipt counts
    assert evidence[play]["winRate"] == float(first_won)                       # the four clean receipts are untouched
    assert _candidate(first_vote) not in evidence[play]["learningCandidateIds"]
    # Replays of either stored decision change nothing.
    stored = world.learning_rows()
    assert {deliver_verified_play_learning(world.db, ORG, row["id"], delivered_at=M + timedelta(hours=5))
            for row in (first, second)} == {"complete"}
    assert world.learning_rows() == stored


def test_a_pinned_rule_each_metric_of_one_receipt_is_measured_and_decided_separately(world):
    """PINNED RULE (founder decision 2026-12-18, CH-31): decisions are per metric, not per receipt.

    Each metric is measured and decided separately: the first decision per (ACTIONED row, metric,
    source record) is final for that metric only. One receipt may therefore be a failure on one
    metric and a success on another. Here a read that finds the deal lost decides ``won_revenue``
    (and the other failed metrics) as VERIFIED FAILURE and leaves ``qualified_pipeline_value``
    undecided; a later read of the same receipt decides that still-open metric as a counted
    VERIFIED SUCCESS and delivers it as a win vote next to the receipt's loss votes.

    Within any one cohort a plan reads there is exactly one vote per receipt: a plan reads exactly
    one metric cohort, the receipt has at most one vote in each, and a decided metric is never
    replaced by a later read.
    """
    action, source = world.act(1)
    first = world.measure(action, source, M, won=False)
    assert first.failed >= 1 and first.verified == 0 and first.pending >= 1, first.as_dict()
    assert {v["outcome_polarity"] for v in world.receipt_votes(action, None)} == {"loss"}
    loss, = world.receipt_votes(action)

    second = world.measure(action, source, M + timedelta(hours=3), won=True)
    assert not second.errors and second.failed == 0, second.as_dict()
    votes = world.receipt_votes(action, None)
    segments = [v["segment_key"] for v in votes]
    assert len(segments) == len(set(segments))                 # exactly one vote per receipt in every cohort
    assert world.receipt_votes(action) == [loss]               # the decided won_revenue loss is not replaced
    # The metric the first read left open is decided on its own, as a success.
    assert second.verified >= 1
    wins = [v for v in votes if v["outcome_polarity"] == "win"]
    assert [v["segment_key"] for v in wins] == ["objective:qualified_pipeline_value"]
    assert {v["outcome_polarity"] for v in votes} == {"loss", "win"}
    # A plan for either metric counts this receipt once, with that metric's own decision.
    evidence = world.view(M + timedelta(hours=4))[2]
    assert (evidence[PLAY]["decidedSamples"], evidence[PLAY]["winRate"]) == (1, 0.0)


# --------------------------------------------------------------------------- B. delayed outcome


def test_b_outcome_arriving_after_a_plan_never_reaches_that_plan_or_its_replay(world):
    """A delayed outcome is evidence only for decisions made at or after its measurement instant.

    Production rule: ``_rank_verified_cohort`` (strategy_performance_ledger.py) bounds the cohort by
    ``created_at <= decision_at``; a learning row's ``created_at`` is the verified result's
    ``measured_at`` (verified_play_learning.py). Learning delivery writes only the outcome-event,
    learning-signal and strategy tables, never a saved plan.
    """
    for n in range(1, THRESHOLD):
        world.outcome(n, M + timedelta(minutes=n), won=True)
    late_action, late_source = world.act(THRESHOLD)        # approved before the plan, not yet measured
    decided_at = M + timedelta(hours=6)
    arrives_at = decided_at + timedelta(days=1)

    earlier = world.later_plan(decided_at)["plan"]
    assert [s["playKey"] for s in earlier["steps"]] == NEUTRAL
    assert earlier["strategySelection"]["evidenceUsed"] is False
    assert earlier["strategySelection"]["decisionAt"] == decided_at.isoformat()
    saved = deepcopy(world.db.rows("goal_plans")), deepcopy(world.db.rows("goals"))
    record = deepcopy(earlier)

    summary = world.measure(late_action, late_source, arrives_at, won=True)     # the delayed outcome arrives
    assert summary.verified >= 1 and not summary.errors and not summary.learning_pending, summary.as_dict()
    vote, = world.receipt_votes(late_action)
    assert vote["created_at"] == arrives_at.isoformat() and len(world.votes()) == THRESHOLD

    # Nothing that was already decided is rewritten ...
    assert earlier == record
    assert (world.db.rows("goal_plans"), world.db.rows("goals")) == saved
    # ... a replay of that decision instant reproduces it, up to the last instant before arrival ...
    assert world.later_plan(decided_at)["plan"] == record
    just_before = world.view(arrives_at - timedelta(microseconds=1))
    assert just_before[:2] == (NEUTRAL, False) and just_before[2][PLAY]["decidedSamples"] == THRESHOLD - 1
    # ... and only a decision made once the outcome is observable uses it.
    order, used, evidence = world.view(arrives_at)
    assert (order, used) == (LEARNED, True) and evidence[PLAY]["decidedSamples"] == THRESHOLD


def _late_delivery(world, monkeypatch):
    """Four on-time votes, then a fifth result measured on time whose vote is delivered a day late."""
    for n in range(1, THRESHOLD):
        world.outcome(n, M + timedelta(minutes=n), won=True)
    action, source = world.act(THRESHOLD)
    measured_at = M + timedelta(minutes=THRESHOLD)
    decided_at, recovered_at = M + timedelta(hours=6), M + timedelta(days=1)

    real_table = world.db.table
    monkeypatch.setattr(world.db, "table", lambda name: (_ for _ in ()).throw(RuntimeError("ledger unavailable"))
                        if name == STRATEGY_TABLE else real_table(name))
    summary = world.measure(action, source, measured_at, won=True)
    monkeypatch.setattr(world.db, "table", real_table)
    assert summary.verified >= 1 and summary.learning_pending == summary.verified, summary.as_dict()
    assert world.receipt_votes(action, None) == []                           # decided, but no vote delivered yet

    record = deepcopy(world.later_plan(decided_at)["plan"])                 # the plan actually made
    assert [s["playKey"] for s in record["steps"]] == NEUTRAL and record["strategySelection"]["evidenceUsed"] is False
    saved = deepcopy(world.db.rows("goal_plans"))

    recovered = world.reconcile(recovered_at)
    assert recovered["errors"] == 0 and recovered["pending"] == 0 and recovered["complete"] == recovered["scanned"] > 0
    assert world.db.rows("goal_plans") == saved                              # no saved plan is rewritten
    assert measured_at < decided_at < recovered_at
    return action, record, measured_at, decided_at, recovered_at


def test_b_late_delivered_vote_is_not_backdated_into_earlier_decision_replays(world, monkeypatch):
    """Safety proof (replay fidelity, CH-32): replaying a past decision instant returns the plan actually made.

    The measurement is on time but its learning DELIVERY lags (the strategy ledger is unavailable
    while the decision is written; ``recover_play_learning`` completes it a day later). Production
    rule: the vote keeps ``created_at`` = the result's ``measured_at`` for attribution, and records
    the instant it was actually delivered in ``metadata.delivered_at`` (verified_play_learning.py);
    ``_rank_verified_cohort`` -> ``_available_rows`` (strategy_performance_ledger.py) admits a vote
    only to decisions made at or after that instant. So the in-between decision replays unchanged,
    the vote first counts at its delivery instant, and a later replay of the delivery never moves it.
    """
    action, record, measured_at, decided_at, recovered_at = _late_delivery(world, monkeypatch)
    vote, = world.receipt_votes(action)
    # Measurement time stays the attribution time; the delivery instant is recorded beside it.
    assert vote["created_at"] == measured_at.isoformat()
    assert vote["metadata"][DELIVERED_AT] == recovered_at.isoformat()
    # The other channels carry no delivery instant and keep the measurement time.
    event, = [r for r in world.delivered()[EVENT_TABLE] if r["metadata"]["verified_result_id"] == vote["metadata"]["verified_result_id"]]
    assert DELIVERED_AT not in event["metadata"] and event["created_at"] == measured_at.isoformat()

    # Replaying the in-between decision instant reproduces the plan that was made ...
    assert world.later_plan(decided_at)["plan"] == record
    # ... up to the last instant before the vote was delivered ...
    just_before = world.view(recovered_at - timedelta(microseconds=1))
    assert just_before[:2] == (NEUTRAL, False) and just_before[2][PLAY]["decidedSamples"] == THRESHOLD - 1
    # ... and plans decided once it is available use it.
    order, used, evidence = world.view(recovered_at)
    assert (order, used) == (LEARNED, True) and evidence[PLAY]["decidedSamples"] == THRESHOLD

    # A later reconciliation acknowledges the stored vote; its delivery instant is never moved.
    stored = world.learning_rows()
    again = world.reconcile(recovered_at + timedelta(days=1))
    assert again["errors"] == 0 and again["pending"] == 0 and again["complete"] == again["scanned"] > 0
    assert world.learning_rows() == stored
    assert world.later_plan(decided_at)["plan"] == record


def test_b_votes_stored_before_the_delivery_instant_existed_are_still_bounded_by_created_at(world, monkeypatch):
    """Compatibility: a vote without ``metadata.delivered_at`` keeps ranking by its ``created_at``.

    Rows written before the delivery instant was recorded cannot be re-dated (the ledger is
    append-only and their delivery time is unknown). They stay observable from ``created_at`` on,
    exactly as before; an unreadable delivery instant, by contrast, proves nothing and is excluded.
    """
    action, record, measured_at, decided_at, recovered_at = _late_delivery(world, monkeypatch)
    for row in world.db.tables[STRATEGY_TABLE]:            # storage-level: make every vote a legacy row
        row["metadata"].pop(DELIVERED_AT)
    assert world.view(decided_at)[:2] == (LEARNED, True)                    # legacy bound: created_at only
    before_measurement = world.view(measured_at - timedelta(microseconds=1))
    assert before_measurement[:2] == (NEUTRAL, False) and before_measurement[2][PLAY]["decidedSamples"] == THRESHOLD - 1

    late, = [row for row in world.db.tables[STRATEGY_TABLE]
             if row["segment_key"] == SEGMENT
             and row["metadata"]["governed_receipt_id"] == action["metadata"]["governed_receipt"]["receiptId"]]
    for unreadable in ("not-a-time", "2026-12-12T00:00:00", None, 0):       # garbage or no timezone: excluded
        late["metadata"][DELIVERED_AT] = unreadable
        seen = world.view(recovered_at + timedelta(days=1))
        assert seen[:2] == (NEUTRAL, False) and seen[2][PLAY]["decidedSamples"] == THRESHOLD - 1, unreadable


# --------------------------------------------------------------------------- C. revocation


REVOCATIONS = {
    "flag_turned_off": lambda w: setattr(w.settings, "objective_verified_reuse_qualification_enabled", False),
    "declared_workspace_changed": lambda w: setattr(
        w.settings, "objective_verified_reuse_qualification_environment_id", uid(9901)),
    "declared_org_changed": lambda w: setattr(w.settings, "objective_verified_reuse_qualification_org_id", uid(9902)),
    "declared_org_removed": lambda w: setattr(w.settings, "objective_verified_reuse_qualification_org_id", None),
    "not_the_test_profile": lambda w: setattr(w.settings, "app_env", "production"),
    "not_the_loopback_database": lambda w: setattr(w.settings, "supabase_url", "https://project.supabase.co"),
    "workspace_deactivated": lambda w: w.db.table("environments").update({"is_active": False}).eq("id", ENV).execute(),
}


@pytest.mark.parametrize("revocation", sorted(REVOCATIONS))
def test_c_revoked_qualification_stops_an_existing_shadow_candidate_from_influencing_later_plans(world, revocation):
    """The qualification scope is re-evaluated at every plan; an existing candidate is not a standing grant.

    Production rule: ``plan_objective`` calls ``allows_verified_reuse`` (objective_qualification_scope.py)
    before it reads any strategy evidence, and ranks without evidence when it is false. The same gate
    is re-checked in ``_shadow_play_candidate`` before a new candidate is minted. There is no separate
    consent input on the Play-learning path: this qualification scope is the only admission control.
    """
    actions = [world.outcome(n, M + timedelta(minutes=n), won=True) for n in range(1, THRESHOLD + 1)]
    candidates = sorted(_candidate(v) for v in world.votes())
    assert len(set(candidates)) == THRESHOLD
    before = world.later_plan(M + timedelta(hours=1))
    assert [s["playKey"] for s in before["plan"]["steps"]] == LEARNED and before["_strategy_evidence_complete"] is True
    assert before["plan"]["strategySelection"]["learningCandidateIds"] == candidates
    stored = world.learning_rows()

    REVOCATIONS[revocation](world)                      # on this test's own settings object / own store only

    after = world.later_plan(M + timedelta(hours=2))
    plan = after["plan"]
    assert [s["playKey"] for s in plan["steps"]] == NEUTRAL and after["_strategy_evidence_complete"] is False
    assert "strategySelection" not in plan and not any("strategyEvidence" in s for s in plan["steps"])
    assert not any(c in repr(plan) for c in candidates)                 # no candidate reference of any kind
    # Revocation is a read-time gate, not an erasure: the candidate rows are still stored.
    assert world.learning_rows() == stored

    # A receipt verified after revocation is recorded as an outcome but mints no shadow candidate.
    action, _ = world.outcome(THRESHOLD + 1, M + timedelta(hours=3), won=True)
    vote, = world.receipt_votes(action)
    assert "learning_candidate" not in vote["metadata"]
    # Replaying a pre-revocation delivery neither rewrites its row nor completes: the stored row keeps
    # its candidate marker and the replay (which would now mint none) is not acknowledged.
    first, = world.decisions(actions[0][0])
    kept = deepcopy(world.receipt_votes(actions[0][0]))
    assert deliver_verified_play_learning(world.db, ORG, first["id"]) == "pending"
    assert world.receipt_votes(actions[0][0]) == kept
    assert [s["playKey"] for s in world.later_plan(M + timedelta(hours=4))["plan"]["steps"]] == NEUTRAL


# --------------------------------------------------------------------------- D. deletion



def test_d_one_erasure_path_exists_and_is_the_only_deleter_of_play_learning_inputs():
    """Source scan: ``erase_play_learning_inputs`` is the single application path that deletes Play-learning inputs.

    The only other delete on one of the three tables is ``dialogue_evaluation_feedback.purge_feedback``,
    which is filtered to ``dialogue_evaluated`` rows and cannot remove a Play decision or its delivered
    learning. The erasure function is not wired to any route, scheduler or other caller, and no
    migration deletes from, or cascades an organization delete into, those tables. The behaviour of
    the erasure path itself is proven by the tests below.
    """
    root = Path(__file__).resolve().parents[2]
    sources = {str(path.relative_to(root)): path.read_text() for path in (root / "app").rglob("*.py")}
    deleting = sorted(name for name, text in sources.items()
                      if ".delete()" in text and any(table in text for table in LEARNING_TABLES))
    assert deleting == ["app/services/dialogue_evaluation_feedback.py", "app/services/verified_play_learning.py"]
    from app.services import dialogue_evaluation_feedback as feedback
    assert (feedback.TABLE, feedback.EVENT) == (EVENT_TABLE, "dialogue_evaluated")
    assert feedback.EVENT != measurement.PLAY_BUSINESS_RESULT_EVENT

    # Every delete in the Play-learning module is inside the erasure function, tenant- and source-scoped.
    erase = inspect.getsource(erase_play_learning_inputs)
    assert sources["app/services/verified_play_learning.py"].count(".delete()") == erase.count(".delete()") == 1
    assert 'scoped(client.table(table).delete())' in erase
    assert 'return query.eq("org_id", org_id).eq("metadata->>learning_source", SOURCE)' in erase
    # Function and tests only: nothing else in the application refers to it.
    assert [name for name, text in sources.items() if "erase_play_learning_inputs" in text] == [
        "app/services/verified_play_learning.py"]

    import re
    statements = re.split(r";\s*\n", "\n".join(
        path.read_text() for path in sorted((root.parent / "supabase" / "migrations").glob("*.sql"))))
    for table in LEARNING_TABLES:
        assert not [s for s in statements if re.search(rf"DELETE\s+FROM\s+(public\.)?{table}\b", s, re.I)], table
        ddl, = [s for s in statements if re.search(rf"CREATE TABLE IF NOT EXISTS public\.{table}\s*\(", s)]
        assert "ON DELETE" not in ddl.upper() and "REFERENCES" not in ddl.upper(), table


def _learned_world(world):
    """Five verified wins for PLAY: the plan is ranked by evidence. Returns the (action, source) pairs."""
    actions = [world.outcome(n, M + timedelta(minutes=n), won=True) for n in range(1, THRESHOLD + 1)]
    assert world.view(M + timedelta(hours=1))[:2] == (LEARNED, True)
    return actions


def test_d_erased_organization_inputs_stop_influencing_plans_and_are_not_recreated(world):
    """Safety proof (erasure, CH-33): erased Play-learning inputs are gone for the next plan and stay gone.

    Production rule (verified_play_learning.py): ``erase_play_learning_inputs`` first writes a durable
    marker in the outcome ledger, then deletes this organization's delivered rows from the strategy
    ledger, the learning-signal table and the delivered learning events. ``deliver_verified_play_learning``
    refuses (``ineligible``) every decision measured up to the marker's instant, so neither the
    scheduled reconciliation nor a re-measurement re-creates a removed vote. Receipts, runs, plans,
    ACTIONED rows and verified decisions are not learning inputs and are not touched. The erasure is
    not a standing opt-out: a receipt measured after it is learned from normally.
    """
    actions = _learned_world(world)
    delivered, kept = world.delivered(), world.untouched()
    assert all(len(rows) >= THRESHOLD for rows in delivered.values())
    erased_at = M + timedelta(hours=2)

    result = erase_play_learning_inputs(world.db, ORG, now=erased_at, actor_id="operator-1", reason="deletion request")

    assert result["scope"] == "org" and result["marker_created"] is True
    assert result["removed"] == {table: len(rows) for table, rows in delivered.items()}
    assert result["removed_total"] == sum(len(rows) for rows in delivered.values())
    assert world.delivered() == {table: [] for table in LEARNING_TABLES}
    assert world.untouched() == kept
    marker, = world.markers()
    assert marker["metadata"] == {"erasure_scope": "org", "erased_through": erased_at.isoformat(),
                                  "actor_id": "operator-1", "reason": "deletion request"}

    # The very next plan is not influenced by the erased inputs ...
    order, used, evidence = world.view(M + timedelta(hours=3))
    assert (order, used) == (NEUTRAL, False) and evidence[PLAY]["decidedSamples"] == 0
    # ... reconciliation re-delivers nothing from the retained verified decisions ...
    recovered = world.reconcile(M + timedelta(hours=4))
    assert recovered["scanned"] > 0 and recovered["ineligible"] == recovered["scanned"]
    assert (recovered["complete"], recovered["pending"], recovered["errors"]) == (0, 0, 0)
    # ... nor does a re-measurement or a direct replay of a stored decision ...
    again = world.measure(*actions[0], M + timedelta(hours=5), won=True)
    assert (again.verified, again.failed, again.errors, again.learning_pending) == (0, 0, 0, 0), again.as_dict()
    first, = world.decisions(actions[0][0])
    assert deliver_verified_play_learning(world.db, ORG, first["id"], delivered_at=M + timedelta(hours=5)) == "ineligible"
    assert world.delivered() == {table: [] for table in LEARNING_TABLES} and world.untouched() == kept
    assert world.view(M + timedelta(hours=6))[:2] == (NEUTRAL, False)

    # A receipt verified after the erasure is new input and is learned from.
    action, _ = world.outcome(THRESHOLD + 1, M + timedelta(hours=7), won=True)
    vote, = world.receipt_votes(action)
    assert world.votes() == [vote]
    assert world.view(M + timedelta(hours=8))[2][PLAY]["decidedSamples"] == 1
    # A stale retry must never repeat an organization-wide delete or advance its cutoff.
    before_retry = world.delivered()
    assert deliver_verified_play_learning(world.db, ORG, first["id"], delivered_at=M + timedelta(hours=9)) == "ineligible"
    assert world.delivered() == before_retry
    with pytest.raises(ValueError, match="play_learning_erasure_unverified"):
        erase_play_learning_inputs(world.db, ORG, _reconcile_result_id=vote["metadata"]["verified_result_id"])
    assert world.delivered() == before_retry and len(world.markers()) == 1


def test_d_erasing_one_receipt_removes_only_that_receipt_and_keeps_it_removed(world):
    """Safety proof (erasure, CH-33): the optional receipt argument narrows the erasure to one receipt.

    Every delivered row of that receipt goes (all metric cohorts and all three channels); every other
    receipt's rows are identical afterwards. The receipt's marker is permanent: reconciliation does
    not re-create its votes.
    """
    actions = _learned_world(world)
    action = actions[-1][0]
    receipt = action["metadata"]["governed_receipt"]["receiptId"]
    decision_ids = {r["id"] for r in world.db.rows(EVENT_TABLE)
                    if (r.get("metadata") or {}).get("verified_from_actioned_outcome_id") == action["id"]}

    def of_receipt(row):
        return row["metadata"].get("verified_result_id") in decision_ids

    before, kept = world.delivered(), world.untouched()
    assert all(any(of_receipt(r) for r in rows) and not all(of_receipt(r) for r in rows) for rows in before.values())

    result = erase_play_learning_inputs(world.db, ORG, receipt_id=receipt, now=M + timedelta(hours=2))

    assert (result["scope"], result["receipt_id"], result["marker_created"]) == ("receipt", receipt, True)
    assert result["removed"] == {table: sum(of_receipt(r) for r in rows) for table, rows in before.items()}
    assert world.delivered() == {table: [r for r in rows if not of_receipt(r)] for table, rows in before.items()}
    assert world.receipt_votes(action, None) == [] and world.untouched() == kept
    marker, = world.markers()
    assert marker["metadata"]["erasure_scope"] == "receipt" and marker["metadata"]["governed_receipt_id"] == receipt

    order, used, evidence = world.view(M + timedelta(hours=3))
    assert (order, used) == (NEUTRAL, False) and evidence[PLAY]["decidedSamples"] == THRESHOLD - 1
    after = world.delivered()
    recovered = world.reconcile(M + timedelta(hours=4))
    assert (recovered["pending"], recovered["errors"]) == (0, 0)
    assert recovered["ineligible"] >= len(decision_ids) and recovered["complete"] > 0   # the others are acknowledged
    assert world.delivered() == after and world.receipt_votes(action, None) == []
    assert world.view(M + timedelta(hours=5))[2][PLAY]["decidedSamples"] == THRESHOLD - 1


@pytest.mark.parametrize("scope", ["org", "receipt"])
def test_d_erasure_never_touches_another_organization(world, scope):
    """Tenant safety: another organization's delivered rows, even for the same receipt id, are untouched."""
    actions = _learned_world(world)
    receipt = actions[-1][0]["metadata"]["governed_receipt"]["receiptId"]
    foreign = world.mirror_into(OTHER_ORG)
    assert all(len(rows) >= THRESHOLD for rows in foreign.values())
    assert any(r["metadata"].get("governed_receipt_id") == receipt for r in foreign[STRATEGY_TABLE])

    result = erase_play_learning_inputs(world.db, ORG, receipt_id=receipt if scope == "receipt" else None,
                                        now=M + timedelta(hours=2))

    assert result["org_id"] == ORG and result["removed_total"] > 0
    assert world.delivered(OTHER_ORG) == foreign and world.markers(OTHER_ORG) == []
    # The marker is tenant-scoped too: it does not stop the other organization's deliveries.
    assert vpl._erased(world.db, OTHER_ORG, receipt, M.isoformat()) is False
    assert vpl._erased(world.db, ORG, receipt, M.isoformat()) is True
    # And erasing the other organization removes exactly its rows, nothing of this one.
    mine = world.delivered()
    other = erase_play_learning_inputs(world.db, OTHER_ORG, now=M + timedelta(hours=3))
    assert other["removed"] == {table: len(rows) for table, rows in foreign.items()}
    assert world.delivered() == mine and world.delivered(OTHER_ORG) == {table: [] for table in LEARNING_TABLES}


@pytest.mark.parametrize("scope", ["org", "receipt"])
def test_d_second_erasure_call_is_a_no_op(world, scope):
    """Idempotence: repeating an erasure removes nothing, reports zero counts and changes no stored row."""
    actions = _learned_world(world)
    receipt = actions[-1][0]["metadata"]["governed_receipt"]["receiptId"] if scope == "receipt" else None
    at = M + timedelta(hours=2)
    first = erase_play_learning_inputs(world.db, ORG, receipt_id=receipt, now=at)
    assert first["removed_total"] > 0 and first["marker_created"] is True
    stored = {table: deepcopy(world.db.rows(table)) for table in world.db.tables}

    second = erase_play_learning_inputs(world.db, ORG, receipt_id=receipt, now=at)

    assert second == {**first, "removed": {table: 0 for table in LEARNING_TABLES}, "removed_total": 0,
                      "marker_created": False}
    assert {table: world.db.rows(table) for table in world.db.tables} == stored
    # A repeat at a later instant still removes nothing. For one receipt it changes nothing at all;
    # for the organization it only records the later cutoff (one more marker row).
    later = erase_play_learning_inputs(world.db, ORG, receipt_id=receipt, now=at + timedelta(hours=1))
    assert later["removed_total"] == 0 and later["marker_created"] is (scope == "org")
    assert world.delivered() == {table: [r for r in rows if r["org_id"] == ORG
                                         and (r.get("metadata") or {}).get("learning_source") == SOURCE]
                                 for table, rows in stored.items() if table in LEARNING_TABLES}
    assert len(world.markers()) == (2 if scope == "org" else 1)


@pytest.mark.parametrize("bad", [
    {"org_id": ""}, {"org_id": None}, {"org_id": " " + ORG}, {"receipt_id": ""}, {"receipt_id": 7},
    {"now": datetime(2026, 12, 12)}])
def test_d_erasure_refuses_an_unscoped_or_untimed_request_and_removes_nothing(world, bad):
    """Fail closed: no organization, a malformed receipt or a clock without a timezone erases nothing."""
    _learned_world(world)
    stored = {table: deepcopy(world.db.rows(table)) for table in world.db.tables}
    arguments = {"org_id": ORG, "receipt_id": None, "now": M + timedelta(hours=2), **bad}
    with pytest.raises(ValueError):
        erase_play_learning_inputs(world.db, arguments.pop("org_id"), **arguments)
    assert {table: world.db.rows(table) for table in world.db.tables} == stored


def test_d_unreadable_erasure_marker_delivers_nothing(world, monkeypatch):
    """Fail closed: when the erasure markers cannot be read, a decision is left pending, never delivered."""
    actions = _learned_world(world)
    erase_play_learning_inputs(world.db, ORG, now=M + timedelta(hours=2))
    real_table = world.db.table

    class Unreadable:
        def __getattr__(self, _name):
            return lambda *_a, **_k: self

        def execute(self):
            raise RuntimeError("ledger unavailable")

    seen = []

    def table(name):
        query = real_table(name)
        real_eq = query.eq

        def eq(column, value):
            if (column, value) == ("outcome_event", ERASURE_EVENT):
                seen.append(name)
                return Unreadable()
            return real_eq(column, value)
        query.eq = eq
        return query
    monkeypatch.setattr(world.db, "table", table)
    recovered = world.reconcile(M + timedelta(hours=3))
    assert seen and recovered["scanned"] > 0 and recovered["pending"] == recovered["errors"] == recovered["scanned"]
    assert recovered["complete"] == 0
    monkeypatch.setattr(world.db, "table", real_table)
    assert world.delivered() == {table: [] for table in LEARNING_TABLES}
    assert world.decisions(actions[0][0])
