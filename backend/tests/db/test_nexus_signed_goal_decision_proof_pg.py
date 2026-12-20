"""NEXUS-DG-001 joined proof (Nexus): signed Goal -> approval -> receipt -> verified outcome -> decision.

Reuses CesarJr's ReviewProbe and the signed installed SLA Rescue fixture unchanged, and adds:

* the safe fallback, asserted: the Goal contract measures through the registered Freshservice
  recipe, while this fixture writes and verifies through the stand-in ``proof_sdk`` vendor. The
  verified result is credited once but isn't counted as Goal progress, so the scheduled replan
  must abstain (``progress_unknown``) and save no successor, now and on replay;
* refusal controls: consent revoked before registration, a recommendation that no longer matches
  its attestation, and erasure of the receipt's learning. Each keeps the single credit and never
  attributes a recommendation or a vote it can't prove.

A real-Freshservice arm that must save a successor is the next step (ledger, NEXUS-DG-001).
"""
from types import SimpleNamespace

import pytest

from tests.db import test_installed_sla_rescue_pg as installed
from tests.db.pg_harness import requires_pg
from tests.db.test_installed_sla_recommendation_pg import REGISTER, ReviewProbe
from tests.db.test_installed_sla_rescue_pg import ORG, pack_definition  # noqa: F401  (autouse fixture)
from tests.db.test_nexus_dg_play_learning_erasure_pg import LEARNING_TABLES, _ErasingQuery

pytestmark = requires_pg
DATED_GOAL = {"statement": "Rescue 10 tickets this year", "metricKey": "tickets_rescued",
              "definitionConfirmed": True, "target": 10}


def _plans(db):
    return db.execute("SELECT id::text FROM goal_plans ORDER BY id").fetchall()


def _votes(db):
    return db.execute("SELECT id, metadata FROM strategy_performance_records ORDER BY id").fetchall()


class DecisionProbe(ReviewProbe):
    """The observed reviewer, plus the control named by ``arm``."""

    def __init__(self, arm):
        super().__init__(True)
        self.arm = arm

    def install(self, app, db):
        super().install(app, db)
        if self.arm == "revoked":
            # The member withdraws exact-learning consent before the pending step registers.
            db.execute("UPDATE nexus_exact_learning_consent SET revoked_at=now() WHERE grant_id=%s", (self.grant,))

    def pending(self, db, run, goal, revision, snapshot):
        if self.arm != "revoked":
            super().pending(db, run, goal, revision, snapshot)
        else:
            self.goal, self.revision = goal, revision
            assert len(self.targets) == 1
            registered = [value for name, value in self.executed if name == REGISTER]
            assert registered == ["unconsented"], self.executed
            # The planner's canonical handoff still exists; no consent is pinned to it.
            self.unconsented = db.execute("SELECT observed_model_call_id::text, observed_recommendation_id "
                                          "FROM core_planner_step_handoffs").fetchall()
            assert len(self.unconsented) == 1, self.unconsented
            assert db.execute("SELECT count(*) FROM nexus_step_consent_pins").fetchone() == (0,)
        if self.arm == "tampered":
            # The stored observation no longer matches the attested model call.
            assert db.execute("UPDATE core_planner_step_handoffs SET observed_recommendation_id='tampered'"
                              ).rowcount == 1
        if self.arm in {"revoked", "tampered"}:
            # From here the base assertions are the unproven-recommendation ones:
            # no recommendation on ACTIONED, VERIFIED or the vote; policy default read.
            self.expected, self.observed = None, False

    def measured(self, client, action, verified, receipt, http, headers, settings):
        from app.services.objective_capability_composer import (
            objective_progress,
            replan_below_target,
        )
        from app.services.verified_play_learning import (
            deliver_verified_play_learning,
            erase_play_learning_inputs,
        )

        db = client.db
        plans = _plans(db)
        assert len(plans) == 1
        # Base: one credit, one vote bound to the receipt and proven revision, the scheduled
        # tick, idempotent delivery and a replay tick with no change.
        super().measured(client, action, verified, receipt, http, headers, settings)

        def credit():
            return objective_progress(client, ORG, self.goal)["attributedToObjective"]

        # Safe fallback, asserted rather than tolerated.
        assert self.successors == 0 and _plans(db) == plans
        for _ in range(2):
            below = replan_below_target(client, ORG, self.goal, settings=settings, trigger="schedule")
            assert below["outcome"] == "progress_unknown" and below["revisionId"] == self.revision, below
        progress = objective_progress(client, ORG, self.goal)
        assert progress["metricKey"] == "tickets_rescued" and progress["remaining"] is None
        assert credit() == {installed.METRIC: 1.0}
        votes = _votes(db)
        assert len(votes) == 1 and votes[0][1].get("verified_recommendation_id") == self.expected

        if self.arm == "erased":
            # The shared adapter has no DELETE or nested JSON paths; reuse the erasure test's query.
            eraser = SimpleNamespace(db=db, table=lambda name: _ErasingQuery(db, name), rpc=client.rpc)
            erased = erase_play_learning_inputs(eraser, ORG, receipt_id=receipt, reason="member_request")
            assert erased, erased
            assert _votes(db) == []
            # Redelivery and later ticks never restore the erased vote or add a decision.
            sweeping = SimpleNamespace(db=db, rpc=client.rpc, table=lambda name: (
                _ErasingQuery(db, name) if name in LEARNING_TABLES else client.table(name)))
            deliver_verified_play_learning(sweeping, ORG, verified["id"])
            assert _votes(db) == []
            below = replan_below_target(client, ORG, self.goal, settings=settings, trigger="schedule")
            assert below["outcome"] == "progress_unknown"
            # The independently verified outcome itself is a record, not learning: credit stays once.
            assert credit() == {installed.METRIC: 1.0} and _plans(db) == plans
        else:
            assert deliver_verified_play_learning(client, ORG, verified["id"]) == "complete"
            assert _votes(db) == votes and _plans(db) == plans and credit() == {installed.METRIC: 1.0}
        self.checked = True


REVOKED_DEFECT = pytest.mark.xfail(strict=True, reason=(
    "Consent boundary defect (ledger, NEXUS-DG-001): with consent revoked before registration, "
    "register_nexus_observed_handoff returns 'unconsented' and pins nothing, yet "
    "observed_recommendation_for_receipt still attributes the attested recommendation, because it "
    "doesn't require nexus_step_consent_pins. Strict: this test must fail until that is fixed."))


@pytest.mark.parametrize("arm", ["attested", pytest.param("revoked", marks=REVOKED_DEFECT), "tampered", "erased"])
def test_signed_goal_outcome_reaches_decision_or_safe_fallback(monkeypatch, arm):
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = DecisionProbe(arm)
    installed.run_installed_sla_rescue(monkeypatch, interrupt=True, triggered=True, restart=False,
                                       review_probe=probe, dated_goal=DATED_GOAL)
    assert probe.checked
