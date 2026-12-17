"""The completion decision is scoped, evidence-based and time-aware."""
from copy import deepcopy
from datetime import datetime, timezone
from unittest import TestCase

from app.services.objective_completion import (
    CLOSED_OR_MET, agreed_dated_target, dated_completion_lifecycle, validated_dated_outcome,
)


def clock(day):
    return datetime.fromisoformat(day).replace(tzinfo=timezone.utc)


def example():
    target = {"value": 30, "period": "month", "window": {
        "kind": "dated", "timezone": "UTC", "period": "month",
        "start": "2026-04-01", "end": "2026-04-30"}}
    contract = {"metricKey": "opportunities_created", "unit": "count", "direction": "increase",
                "definitionSource": "platform", "definitionConfirmed": True,
                "environmentId": "workspace-a", "target": target}
    goal = {"id": "goal-a", "org_id": "org-a", "status": "active",
            "success_metrics": {"contract": contract}, "plan": {"id": "revision-a"}}
    evidence = {"basis": "receipted_objective_contribution", "metricKey": contract["metricKey"],
                "environmentId": "workspace-a", "windowStart": "2026-04-01",
                "windowEnd": "2026-04-30", "currency": None, "target": 30,
                "expected": 10, "measured": 2, "status": "behind",
                "evidenceFingerprint": "a"*64, "evidenceCount": 2}
    progress = {"objectiveId": "goal-a", "revisionId": "revision-a", "metricKey": contract["metricKey"],
                "target": 30, "period": "month", "current": 2, "currentStatus": "verified",
                "measurementScope": "receipted_objective_contribution", "datedOutcome": evidence}
    return goal, progress, contract


class CompletionTests(TestCase):
    def status(self, goal, progress, day="2026-04-10"):
        result = dated_completion_lifecycle(goal, progress, now=clock(day))
        self.assertIs(result["executionAuthorized"], False)
        self.assertIs(result["targetChangedAutomatically"], False)
        return result["status"]

    def test_below_pace_is_verified_and_not_terminal(self):
        goal, progress, _ = example()
        self.assertEqual(self.status(goal, progress), "verified_behind_pace")
        self.assertNotIn(self.status(goal, progress), CLOSED_OR_MET)

    def test_met_target_stops_further_dispatch(self):
        goal, p, _ = example()
        p["current"] = p["datedOutcome"]["measured"] = 30
        p["datedOutcome"]["status"] = "met"
        self.assertIn(self.status(goal, p), CLOSED_OR_MET)
        self.assertEqual(self.status(goal, p), "verified_target_met")

    def test_closed_window_is_review_not_failure_from_contribution_shortfall(self):
        goal, p, _ = example()
        p["datedOutcome"].update(expected=30, status="missed")
        self.assertEqual(self.status(goal, p, "2026-05-01"), "window_closed_review_required")

    def test_closed_target_met(self):
        goal, p, _ = example()
        p["current"] = p["datedOutcome"]["measured"] = 30
        p["datedOutcome"].update(expected=30, status="met")
        self.assertEqual(self.status(goal, p, "2026-05-01"), "window_closed_target_met")

    def test_confirmed_target_closes_even_when_evidence_unavailable(self):
        goal, _, _ = example()
        self.assertEqual(self.status(goal, None, "2026-05-01"), "window_closed_review_required")

    def test_unknown_target_never_completes(self):
        goal, p, c = example()
        c["target"]["value"] = None
        self.assertEqual(self.status(goal, p, "2026-05-01"), "target_not_established")
        self.assertIsNone(agreed_dated_target(c, "workspace-a"))

    def test_unconfirmed_or_invalid_target_is_not_certified(self):
        for k, v in (("definitionConfirmed", False), ("targetConfirmationRequired", True),
                     ("constraints", {"audience":"unknown"}), ("environmentId", None), ("direction", "decrease")):
            with self.subTest(k=k):
                goal, p, c = example()
                c[k] = v
                self.assertEqual(self.status(goal, p), "target_confirmation_or_scope_required")

    def test_foreign_or_stale_packet_never_verifies(self):
        for key, bad in (("objectiveId","other"), ("revisionId","old"), ("metricKey","other"),
                         ("measurementScope","workspace"), ("target",31), ("current",True)):
            with self.subTest(key=key):
                goal, p, _ = example()
                p[key] = bad
                self.assertEqual(self.status(goal, p), "monitoring_evidence_unavailable")

    def test_forged_expected_pace_or_wrong_currency_rejected(self):
        for key, bad in (("expected",1), ("status","met"), ("currency","USD"), ("environmentId","other"),
                         ("evidenceCount",True), ("evidenceFingerprint","not-proof"), ("windowEnd","2026-05-01"),
                         ("target",True), ("measured",-1)):
            with self.subTest(key=key):
                goal, p, _ = example()
                p["datedOutcome"][key] = bad
                self.assertEqual(self.status(goal,p), "monitoring_evidence_unavailable")

    def test_prior_verified_terminal_survives_failed_read(self):
        goal, _, c = example()
        goal["plan"]["estimated_impact"] = {"datedVerdict": {"verdict":"succeeded",
            "scope":"receipted_objective_contribution", "window": deepcopy(c["target"]["window"]),
            "target":30, "currency":None, "evidenceFingerprint":"b"*64}}
        self.assertEqual(self.status(goal,None,"2026-05-01"),"window_closed_prior_verified_target_met")
        c["target"]["value"] = 40
        self.assertEqual(self.status(goal,None,"2026-05-01"),"window_closed_review_required")

    def test_future_window_does_not_invent_pace(self):
        goal, p, _ = example()
        self.assertEqual(self.status(goal,p,"2026-03-31"),"confirmed_not_started")

    def test_exact_workspace_is_required(self):
        _, p, c = example()
        self.assertIsNone(validated_dated_outcome(p,c,"workspace-b",objective_id="goal-a",
            revision_id="revision-a",now=clock("2026-04-10")))
