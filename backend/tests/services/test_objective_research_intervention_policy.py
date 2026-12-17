"""Offline advisory selection and historical-claim hold."""
import unittest
from uuid import UUID

from app.services.objective_intervention_policy import intervention_review, prior_play_blocker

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
