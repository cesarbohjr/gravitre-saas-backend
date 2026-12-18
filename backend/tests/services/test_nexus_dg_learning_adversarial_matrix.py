"""NEXUS-DG-001 adversarial matrix on the Play-learning path (M1 Gate 4).

Covers the cases the Gate 4 assessment found missing: contradictory outcomes on
one receipt (A), delayed outcomes (B), revocation after a shadow candidate
exists (C) and deletion (D).

What runs for real (unchanged production code):

* ``play_outcome_measurement.measure_actioned_row`` (decision write, claim and
  decision uniqueness, ``_emit_learning``) and ``recover_play_learning``;
* ``verified_play_learning.deliver_verified_play_learning`` (all three channels);
* ``strategy_performance_ledger.StrategyPerformanceLedger`` (``_shadow_play_candidate``,
  ``rank_strategies`` -> ``_rank_verified_cohort`` -> ``_receipted_rows``);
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

A test named ``test_recorded_gap_*`` pins CURRENT behaviour that is NOT the
safe behaviour. It is a record of a gap, not an endorsement; its docstring says
how it must change when the gap is closed.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services import strategy_performance_ledger as spl
from app.services.verified_play_learning import (
    EVENT_TABLE, SIGNAL_TABLE, STRATEGY_TABLE, deliver_verified_play_learning,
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

    def remove(self, table: str, keep) -> None:
        """Storage-level removal. NOT a production path: the application has no delete for these tables."""
        self.db.tables[table][:] = [row for row in self.db.tables.get(table, []) if keep(row)]


@pytest.fixture()
def world(monkeypatch):
    return World(monkeypatch)


M = T0 + timedelta(days=2)       # 2026-12-12T00:00Z: independent re-reads start here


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
    assert deliver_verified_play_learning(world.db, ORG, first["id"]) == "complete"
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
    assert deliver_verified_play_learning(world.db, ORG, second["id"]) == "complete"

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
    assert {deliver_verified_play_learning(world.db, ORG, row["id"]) for row in (first, second)} == {"complete"}
    assert world.learning_rows() == stored


def test_recorded_gap_a_failed_read_leaves_a_metric_open_that_a_later_opposite_read_credits_as_a_win(world):
    """RECORDED GAP / owner judgment (cross-metric contradiction on one receipt). Not an endorsement.

    "First decision is final" holds per (ACTIONED row, metric, source record), not per receipt. A read
    that finds the deal lost decides ``won_revenue`` (and the other failed metrics) as VERIFIED FAILURE
    but leaves ``qualified_pipeline_value`` undecided (``pending``). When the same receipt is re-read
    later and the source now says the opposite, that still-open metric is decided as a counted
    VERIFIED SUCCESS and delivered as a WIN vote for the same Play, next to the receipt's LOSS votes.

    Safe part, asserted: within any one metric cohort (the planner reads exactly one) the receipt
    still has at most one vote, and the ``won_revenue`` loss is not replaced.

    Gap, asserted last: one receipt ends up with opposite polarities across metric cohorts, i.e. the
    learner holds both "this write failed" and "this write succeeded". If the intended rule becomes
    "one terminal polarity per receipt" (or "a failed read closes every metric of the write"), the
    final assertions must be inverted to: no win vote exists for this receipt.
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
    assert len(segments) == len(set(segments))                 # still at most one vote per metric cohort
    assert world.receipt_votes(action) == [loss]               # the planner's won_revenue cohort keeps its one loss
    # RECORDED GAP: the later, opposite read credited the metric the failed read left open.
    assert second.verified >= 1
    wins = [v for v in votes if v["outcome_polarity"] == "win"]
    assert [v["segment_key"] for v in wins] == ["objective:qualified_pipeline_value"]
    assert {v["outcome_polarity"] for v in votes} == {"loss", "win"}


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


def test_recorded_gap_b_late_delivered_learning_is_backdated_into_earlier_decision_replays(world, monkeypatch):
    """RECORDED GAP (replay fidelity). Not an endorsement of the behaviour asserted at the end.

    When the measurement is on time but its learning DELIVERY lags (here: the strategy ledger is
    unavailable while the decision is written, and ``recover_play_learning`` completes it later), the
    recovered vote is written with ``created_at`` = the result's ``measured_at`` ("all channels retain
    the original event time", verified_play_learning.py). The strategy ledger has no separate
    availability/ingestion instant, and ``_rank_verified_cohort`` bounds only on ``created_at``.

    Safe parts, asserted first: the plan made in between used only the four available votes, its
    record and the saved plans are never rewritten, and plans made after recovery use five votes.

    The gap, asserted last: a later REPLAY of the in-between decision instant now sees five votes and
    returns a different plan than the one actually made, i.e. a chronological replay or holdout "as of
    decision_at" is not reproducible across a delivery lag. When the ledger gains an availability
    bound (or the replay is otherwise made faithful), invert the final assertions to
    ``replay == record``.
    """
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

    recovered = measurement.recover_play_learning(world.db, org_id=ORG, limit=100, now=recovered_at)
    assert recovered["errors"] == 0 and recovered["pending"] == 0 and recovered["complete"] == recovered["scanned"] > 0
    vote, = world.receipt_votes(action)
    assert world.db.rows("goal_plans") == saved                              # no saved plan is rewritten
    assert world.view(recovered_at)[:2] == (LEARNED, True)                   # later plans may use it

    # RECORDED GAP: the vote is dated at measurement time, before the in-between decision ...
    assert vote["created_at"] == measured_at.isoformat() and measured_at < decided_at < recovered_at
    # ... so replaying that decision instant no longer reproduces the plan that was made.
    replay = world.later_plan(decided_at)["plan"]
    assert replay != record
    assert [s["playKey"] for s in replay["steps"]] == LEARNED and replay["strategySelection"]["evidenceUsed"] is True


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


LEARNING_TABLES = (EVENT_TABLE, SIGNAL_TABLE, STRATEGY_TABLE)


def test_recorded_gap_d_no_application_erasure_path_exists_for_play_learning_inputs():
    """RECORDED GAP (consent/deletion). There is nothing to prove "deleted input stops influencing" against.

    A source scan, not a behaviour proof: no module under ``app/`` deletes from the strategy ledger or
    the learning-signal table, and the only delete on the outcome-event table is
    ``dialogue_evaluation_feedback.purge_feedback``, which is filtered to ``dialogue_evaluated`` rows
    and therefore cannot remove a ``play_business_result`` decision or its delivered learning. No
    migration deletes from, or cascades an organization delete into, those three tables.

    This test fails as soon as an erasure path is added. At that point replace it with a behavioural
    proof that the erased input stops influencing later plans AND is not restored by
    ``recover_play_learning`` (see the next test).
    """
    root = Path(__file__).resolve().parents[2]
    deleting = sorted(
        str(path.relative_to(root)) for path in (root / "app").rglob("*.py")
        if ".delete()" in (text := path.read_text()) and any(table in text for table in LEARNING_TABLES))
    assert deleting == ["app/services/dialogue_evaluation_feedback.py"]
    from app.services import dialogue_evaluation_feedback as feedback
    assert (feedback.TABLE, feedback.EVENT) == (EVENT_TABLE, "dialogue_evaluated")
    assert feedback.EVENT != measurement.PLAY_BUSINESS_RESULT_EVENT

    import re
    statements = re.split(r";\s*\n", "\n".join(
        path.read_text() for path in sorted((root.parent / "supabase" / "migrations").glob("*.sql"))))
    for table in LEARNING_TABLES:
        assert not [s for s in statements if re.search(rf"DELETE\s+FROM\s+(public\.)?{table}\b", s, re.I)], table
        ddl, = [s for s in statements if re.search(rf"CREATE TABLE IF NOT EXISTS public\.{table}\s*\(", s)]
        assert "ON DELETE" not in ddl.upper() and "REFERENCES" not in ddl.upper(), table


def test_recorded_gap_d_removed_learning_row_is_restored_by_reconciliation_while_its_outcome_remains(world):
    """RECORDED GAP (consent/deletion). Characterizes what an erasure path would have to handle.

    The removal below is done directly in the store because the application has no delete for these
    tables (previous test); it stands for an operator-level row deletion, not a product feature.

    Safe part: ranking reads the ledger live (no cached aggregate), so a removed vote stops influencing
    the very next plan.

    The gap: the vote is derived state. ``recover_play_learning`` (the scheduled reconciliation)
    re-delivers every stored verified decision and "repairs only missing channels", so the removed
    vote comes back and influences later plans again for as long as the verified outcome row exists.
    Only removing the source decision as well makes the removal stick. When a real erasure path
    exists, this test must become: erase through that path, run reconciliation, assert the input
    stays gone.
    """
    for n in range(1, THRESHOLD):
        world.outcome(n, M + timedelta(minutes=n), won=True)
    action, _ = world.outcome(THRESHOLD, M + timedelta(minutes=THRESHOLD), won=True)
    assert world.view(M + timedelta(hours=1))[:2] == (LEARNED, True)
    receipt = action["metadata"]["governed_receipt"]["receiptId"]
    decision, = world.decisions(action)

    def is_derived(row):
        return (row.get("metadata") or {}).get("verified_result_id") == decision["id"]

    world.remove(STRATEGY_TABLE, lambda row: not is_derived(row))
    order, used, evidence = world.view(M + timedelta(hours=2))
    assert (order, used) == (NEUTRAL, False) and evidence[PLAY]["decidedSamples"] == THRESHOLD - 1

    # RECORDED GAP: reconciliation restores the removed vote from the retained outcome decision.
    recovered = measurement.recover_play_learning(world.db, org_id=ORG, limit=100, now=M + timedelta(hours=3))
    assert recovered["errors"] == 0 and recovered["pending"] == 0 and recovered["complete"] == recovered["scanned"] > 0
    restored, = world.receipt_votes(action)
    assert restored["metadata"]["governed_receipt_id"] == receipt
    assert world.view(M + timedelta(hours=4))[:2] == (LEARNED, True)

    # Removing the source decision together with everything derived from it does stick.
    for table in LEARNING_TABLES:
        world.remove(table, lambda row: not is_derived(row) and row["id"] != decision["id"])
    recovered = measurement.recover_play_learning(world.db, org_id=ORG, limit=100, now=M + timedelta(hours=5))
    assert recovered["errors"] == 0 and recovered["pending"] == 0 and recovered["complete"] == recovered["scanned"] > 0
    assert world.receipt_votes(action) == []
    order, used, evidence = world.view(M + timedelta(hours=6))
    assert (order, used) == (NEUTRAL, False) and evidence[PLAY]["decidedSamples"] == THRESHOLD - 1
