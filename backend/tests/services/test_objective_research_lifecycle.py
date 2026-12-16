"""Offline lifecycle contracts; connector and RPC integration use explicit fixtures."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import MagicMock, patch
from uuid import UUID
import sys
import unittest

from app.services.objective_research_confirmation import ResearchConfirmationBlocked, prepare_confirmed_contract
from app.services.objective_research_lifecycle import (
    refresh_grant, refresh_due, refresh_draft_research, refresh_due_drafts,
    research_lifecycle, new_dispatch_blocker, normalize_refresh_proposal,
)

ORG, WORKSPACE, ACTOR, GOAL, REV, NEW = (str(UUID(int=i)) for i in range(1, 7))
NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
FP = "a" * 64
CONTRACT = {"metricKey": "won_revenue", "unit": "currency", "direction": "increase",
    "definitionSource": "platform", "environmentId": WORKSPACE, "sourceSystem": "hubspot",
    "verificationRecipe": "crm-deal-progress", "targetConfirmationRequired": True, "target": {
        "value": None, "requested": None, "relative": False, "window": {
            "kind": "dated", "timezone": "UTC", "start": "2027-01-01", "end": "2027-01-31"}}}
PROPOSAL = {"status": "proposal", "metricKey": "won_revenue", "currency": "USD", "environmentId": WORKSPACE,
    "sourceSystem": "hubspot", "measurementRecipe": "crm-deal-progress", "evidenceFingerprint": FP,
    "requiresConfirmation": True, "executionAuthorized": False, "notAForecast": True,
    "baseline": {"endExclusive": "2026-12-16", "value": "50"}, "referencePeriod": {"value": "100"},
    "basis": "complete_observed_crm_census_not_objective_attribution", "method": "recover_previously_observed_level",
    "target": {"value": "100", "start": "2027-01-01", "endExclusive": "2027-02-01"}}
GRANT = {"orgId": ORG, "environmentId": WORKSPACE, "environmentName": "synthetic", "actorId": ACTOR,
    "objectiveId": GOAL, "readOnly": True, "issuedAt": (NOW-timedelta(days=2)).isoformat(),
    "expiresAt": (NOW+timedelta(days=5)).isoformat()}


def draft(*, grant=True):
    return {"id": GOAL, "org_id": ORG, "status": "draft", "success_metrics": {"contract": deepcopy(CONTRACT)},
            "plan": {"id": REV, "proposed_steps": [], "estimated_impact": {"environmentId": WORKSPACE, "revision": 1,
                "targetResearch": deepcopy(PROPOSAL), "researchRefresh": {"grant": deepcopy(GRANT) if grant else None,
                    "lastCheckedDay": "2026-12-15"}}}}


def confirmed():
    c = prepare_confirmed_contract(deepcopy(CONTRACT), PROPOSAL, PROPOSAL, actor=ACTOR,
                                   workspace=WORKSPACE, selection=FP, now=NOW)
    receipt = {"actorId": ACTOR, "environmentId": WORKSPACE, "revisionId": NEW, "parentRevisionId": REV,
               "target": c["target"], "evidenceFingerprint": FP, "executionAuthorized": False}
    c["targetConfirmation"] = receipt
    return {"id": GOAL, "org_id": ORG, "status": "active", "success_metrics": {"contract": c},
        "plan": {"id": NEW, "estimated_impact": {"environmentId": WORKSPACE, "revision": 2,
                                                 "targetConfirmation": deepcopy(receipt)}}}


def progress(*, measured=5, status="behind", expected=100*2/31):
    return {"objectiveId": GOAL, "revisionId": NEW, "current": measured, "currentStatus": "verified",
            "measurementScope": "receipted_objective_contribution", "datedOutcome": {"status": status,
                "basis": "receipted_objective_contribution", "environmentId": WORKSPACE, "metricKey": "won_revenue",
                "windowStart": "2027-01-01", "windowEnd": "2027-01-31", "currency": "USD", "target": 100,
                "measured": measured, "expected": expected, "evidenceCount": 1, "evidenceFingerprint": FP}}


class LifecycleTests(unittest.TestCase):
    def grant(self, goal, now=NOW):
        return refresh_grant(goal, org=ORG, workspace=WORKSPACE, environment="synthetic", now=now)

    def due(self, goal, now=NOW):
        return refresh_due(goal, org=ORG, workspace=WORKSPACE, environment="synthetic", now=now)

    def test_daily_consent_is_expiring_scope_bound_and_not_replayed(self):
        goal = draft()
        self.assertEqual(self.grant(goal), ACTOR)
        self.assertEqual(self.due(goal), ACTOR)
        self.assertIsNone(self.grant(goal, NOW + timedelta(days=5)))
        self.assertIsNone(self.grant(draft(grant=False)))
        for field, value in [("orgId", WORKSPACE), ("environmentId", ORG), ("environmentName", "production"),
                             ("actorId", "bot"), ("objectiveId", REV), ("readOnly", False),
                             ("expiresAt", (NOW+timedelta(days=6)).isoformat())]:
            with self.subTest(field=field):
                altered = draft()
                altered["plan"]["estimated_impact"]["researchRefresh"]["grant"][field] = value
                self.assertIsNone(self.due(altered))
        goal["plan"]["estimated_impact"]["researchRefresh"]["lastCheckedDay"] = "2026-12-16"
        self.assertIsNone(self.due(goal))
        self.assertIsNone(self.due(confirmed()))

    def test_stale_and_unknown_do_not_establish_target(self):
        goal = draft()
        self.assertEqual(research_lifecycle(goal, {}, now=NOW)["status"], "awaiting_target_confirmation")
        self.assertEqual(research_lifecycle(goal, {}, now=NOW+timedelta(days=1))["status"], "research_refresh_required")
        self.assertNotIn("targetProposal", research_lifecycle(goal, {}, now=NOW+timedelta(days=1)))
        self.assertEqual(research_lifecycle(goal, {}, now=datetime(2027, 1, 2, tzinfo=timezone.utc))["status"], "target_window_elapsed")
        self.assertEqual(normalize_refresh_proposal(CONTRACT, PROPOSAL, actor=ACTOR, workspace=WORKSPACE, now=NOW), PROPOSAL)
        for fresh in (None, PROPOSAL | {"executionAuthorized": True}, PROPOSAL | {"baseline": {"endExclusive": "2026-12-15"}}):
            normalized = normalize_refresh_proposal(CONTRACT, fresh, actor=ACTOR, workspace=WORKSPACE, now=NOW)
            self.assertEqual(normalized["status"], "unknown")
            self.assertNotIn("target", normalized)
        self.assertIsNone(goal["success_metrics"]["contract"]["target"]["value"])

    def test_confirmed_lifecycle_is_receipt_scoped_and_closes(self):
        goal = confirmed()
        now = datetime(2027, 1, 2, tzinfo=timezone.utc)
        self.assertEqual(research_lifecycle(goal, {}, now=NOW)["status"], "confirmed_not_started")
        self.assertEqual(research_lifecycle(goal, progress(), now=now)["status"], "verified_behind_pace")
        met = progress(measured=100, status="met")
        self.assertEqual(research_lifecycle(goal, met, now=now)["status"], "verified_target_met")
        self.assertIsNotNone(new_dispatch_blocker(goal, now=now, progress=met))
        self.assertIsNone(new_dispatch_blocker(goal, now=now, progress=progress()))
        closed = datetime(2027, 2, 1, tzinfo=timezone.utc)
        self.assertEqual(research_lifecycle(goal, {}, now=closed)["status"], "window_closed_review_required")
        self.assertIsNotNone(new_dispatch_blocker(goal, now=closed))
        self.assertEqual(research_lifecycle(goal, progress(measured=100,status="met",expected=100), now=closed)["status"],
                         "window_closed_target_met")
        for alteration in [{"revisionId": REV}, {"objectiveId": REV}, {"currentStatus": "unknown"},
                           {"datedOutcome": met["datedOutcome"] | {"environmentId": ORG}},
                           {"datedOutcome": met["datedOutcome"] | {"expected": 100}}]:
            self.assertEqual(research_lifecycle(goal, met | alteration, now=now)["status"], "monitoring_evidence_unavailable")
        goal["plan"]["estimated_impact"]["datedVerdict"] = {"verdict": "succeeded",
            "scope": "receipted_objective_contribution", "window": goal["success_metrics"]["contract"]["target"]["window"],
            "target": 100, "currency": "USD", "evidenceFingerprint": FP}
        retained = research_lifecycle(goal, {}, now=closed)
        self.assertEqual(retained["status"], "window_closed_prior_verified_target_met")
        self.assertTrue(retained["currentEvidenceUnavailable"])
        self.assertIsNotNone(new_dispatch_blocker(goal, now=closed))
        self.assertEqual(goal["success_metrics"]["contract"]["target"]["value"], 100)
        self.assertIsNone(new_dispatch_blocker({"success_metrics": {"contract": {}}}, now=closed))

    def test_refresh_requires_current_scope_replay_has_no_reads_and_stop_never_reads(self):
        settings = NS(objective_source_research_qualification_enabled=True,
            objective_source_research_org_id=ORG, objective_source_research_environment_id=WORKSPACE,
            supabase_url="http://127.0.0.1:54321", app_env="test")
        client = MagicMock()
        stored = draft()
        role, read = MagicMock(return_value="admin"), MagicMock(return_value=PROPOSAL)
        modules = {}
        def fixture(name, **attrs):
            mod = ModuleType(name)
            mod.__dict__.update(attrs)
            modules[name] = mod
        fixture("app.services.objective_capability_composer", load_objective=lambda *a: stored)
        fixture("app.services.objective_execution_scope", objective_environment_id=lambda *a: WORKSPACE)
        fixture("app.services.objective_continuation", current_execution_role=role)
        fixture("app.services.objective_governed_research", research_objective=read)
        fixture("app.services.objective_multi_source_research", discover_research_context=lambda *a, **k: {"status": "unknown"})
        client.rpc.return_value.execute.return_value.data = {"objectiveId": GOAL, "revisionId": NEW,
                                                            "status": "refreshed", "executionAuthorized": False}
        def call(mode="scheduled", revision=REV):
            return refresh_draft_research(client, settings, org=ORG, workspace=WORKSPACE, environment="synthetic",
                actor=ACTOR, objective=GOAL, revision=revision, mode=mode, now=NOW)
        with patch.dict(sys.modules, modules):
            role.return_value = "viewer"
            with self.assertRaises(ResearchConfirmationBlocked):
                call()
            read.assert_not_called()
            role.return_value = "admin"
            self.assertEqual(call()["status"], "refreshed")
            read.assert_called_once()
            args = client.rpc.call_args.args
            self.assertEqual(args[0], "append_objective_research_refresh")
            self.assertEqual(args[1]["p_expected_metrics"], stored["success_metrics"])
            self.assertEqual(args[1]["p_research"]["status"], "proposal")
            stored["plan"]["id"] = NEW
            stored["plan"]["estimated_impact"].update(predecessorId=REV)
            stored["plan"]["estimated_impact"]["researchRefresh"].update(actorId=ACTOR, mode="scheduled", changedDay="2026-12-16")
            self.assertEqual(call()["status"], "replayed")
            read.assert_called_once()
            client.rpc.return_value.execute.return_value.data["status"] = "stopped"
            self.assertEqual(call("stop_daily", NEW)["status"], "stopped")
            read.assert_called_once()
            self.assertIsNone(client.rpc.call_args.args[1]["p_research"])
            self.assertEqual(client.rpc.call_count, 2)

    def test_disabled_scheduler_does_not_query(self):
        client = MagicMock()
        self.assertEqual(refresh_due_drafts(client, NS(), org=ORG, now=NOW), {"scanned": 0, "refreshed": 0})
        client.table.assert_not_called()


if __name__ == "__main__":
    unittest.main()
