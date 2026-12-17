"""Offline advisory selection and historical-claim hold."""
import unittest
from uuid import UUID
from types import SimpleNamespace
from copy import deepcopy

from app.services.objective_intervention_policy import intervention_review, prior_play_blocker, history_for_objective

ORG, ENV, GOAL, RUN, REV = (str(UUID(int=i)) for i in range(1, 6))


def row(status="running"):
    return {"id": RUN, "org_id": ORG, "play_key": "existing", "status": status, "workflow_run_ids": [],
            "metadata": {"objective_id": GOAL, "objective_execution": {"version": 1, "environment_id": ENV, "revision": REV}}}


class InterventionPolicyTests(unittest.TestCase):
    def test_historical_claim_blocks_same_play_even_if_failed_or_completed(self):
        for status in ("failed", "running", "completed", "awaiting_approval", "cancelled"):
            self.assertIsNotNone(prior_play_blocker([row(status)], org=ORG, objective=GOAL, workspace=ENV, play_key="existing"))
            self.assertIsNone(prior_play_blocker([row(status)], org=ORG, objective=GOAL, workspace=ENV, play_key="new"))

    def test_unavailable_or_foreign_history_fails_closed(self):
        for rows in (None, [row() | {"org_id": ENV}], [row(), row()], [row()] * 101):
            self.assertIsNotNone(prior_play_blocker(rows, org=ORG, objective=GOAL, workspace=ENV, play_key="new"))

    def test_only_canonical_verified_retirement_can_free_the_alternative(self):
        workflow, origin, result, confirmed = (str(UUID(int=i)) for i in range(6,10))
        marker = {"version": 1, "objectiveId": GOAL, "environmentId": ENV, "parentRevisionId": REV,
                  "originRunId": origin, "originVerifiedResultId": result, "runId": workflow,
                  "playRunId": RUN, "executionAuthorized": False, "providerEffect": False}
        old = row("cancelled") | {"workflow_run_ids": [workflow]}
        old["metadata"]["objective_unstarted_supersession"] = marker
        audit = {"resource_id": workflow, "metadata": marker}
        terminal = {"id": workflow, "org_id": ORG, "environment_id": ENV, "status": "cancelled",
                    "approval_status": "pending_approval", "parameters": {
                        "terminal_outcome_version": 2, "objective_unstarted_supersession": marker,
                        "play": {"objective_id": GOAL, "run_id": RUN, "key": "existing"}}}
        receipt = {"revisionId": confirmed, "parentRevisionId": REV, "objectiveId": GOAL,
                   "environmentId": ENV, "runId": origin, "originVerifiedResultId": result,
                   "executionAuthorized": False}

        class Query:
            def __init__(self, data): self.data=data
            def select(self, *_): return self
            def eq(self, *_): return self
            def in_(self, *_): return self
            def limit(self, *_): return self
            def execute(self): return SimpleNamespace(data=deepcopy(self.data))
        def load(note, workflow_row):
            tables = {"play_runs": [old], "workflow_runs": [workflow_row], "audit_events": note}
            return history_for_objective(SimpleNamespace(table=lambda t: Query(tables[t])), org=ORG, objective=GOAL)
        def blocked(rows, confirmation=receipt):
            return prior_play_blocker(rows, org=ORG, objective=GOAL, workspace=ENV,
                                      play_key="existing", confirmation=confirmation)
        self.assertIsNotNone(blocked([old]))  # metadata alone cannot free a claim
        self.assertIsNotNone(blocked(load([], terminal)))
        self.assertIsNotNone(blocked(load([audit], terminal | {"status": "running"})))
        self.assertIsNotNone(blocked(load([audit], terminal), receipt | {"runId": workflow}))
        self.assertIsNotNone(blocked(load([audit], terminal), None))
        self.assertIsNone(blocked(load([audit], terminal)))
        # The fresh slot is still recommendation-only; review retains all existing policy gates.
        goal = {"id": GOAL, "success_metrics": {"contract": {"environmentId": ENV, "targetConfirmation": receipt}},
                "plan": {"proposed_steps": [{"playKey": "existing", "status":"ready", "movesPrimary": True}]}}
        review=intervention_review(goal, {"status":"verified_behind_pace"}, load([audit], terminal), org=ORG)
        self.assertEqual(review["candidatePlayKeys"], ["existing"])
        self.assertFalse(review["executionAuthorized"])

    def test_review_never_resubmits_unresolved_or_claimed_play(self):
        goal = {"id": GOAL, "success_metrics": {"contract": {"environmentId": ENV}},
                "plan": {"proposed_steps": [{"playKey": k,"status": "ready","movesPrimary": True}
                                             for k in ("existing","new")]}}
        for status in ("running", "failed", "awaiting_approval"):
            result = intervention_review(goal, {"status": "verified_behind_pace"}, [row(status)], org=ORG)
            self.assertEqual(result["recoveryRunIds"], [RUN])
            self.assertEqual(result["candidatePlayKeys"], [])
            self.assertFalse(result["executionAuthorized"])
        result = intervention_review(goal, {"status": "verified_behind_pace"}, [row("completed")], org=ORG)
        self.assertEqual(result["candidatePlayKeys"], ["new"])
        self.assertEqual(result["targetAdaptation"], "explicit_member_review_required")
        self.assertFalse(result["targetChangedAutomatically"])
        result = intervention_review(goal, {"status": "window_closed_review_required"}, [], org=ORG)
        self.assertEqual(result["candidatePlayKeys"], [])


if __name__ == "__main__":
    unittest.main()
