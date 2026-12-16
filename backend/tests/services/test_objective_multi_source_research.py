"""Source discovery and separation: no inferred conversion rate or target lift."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from uuid import UUID

from app.services.objective_multi_source_research import select_diagnostic_runs, reconcile_context

ORG, WORKSPACE, CRM, GA, NEW = (str(UUID(int=i)) for i in range(1, 6))
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)
RUNS = {"crm": CRM, "analytics": GA}

def row(rid, action, **changes):
    return {"id": rid, "org_id": ORG, "environment_id": WORKSPACE, "environment": "synthetic",
            "run_type": "execute", "status": "completed", "completed_at": "2026-12-15T00:00:00Z",
            "definition_snapshot": {"steps": [{"type": "invoke_tool", "config": {"action": action}}]}} | changes

ASSESSMENT = {"org_id": ORG, "environment": "synthetic", "source_runs": RUNS, "evidence": [
    {"source": "hubspot", "run_id": CRM, "metric": "deals_record_count", "value": 10,
     "scope": "complete_persisted_deal_census", "observed_at": "2026-12-15T00:00:00Z"},
    {"source": "google_analytics", "run_id": GA, "metric": "sessions", "rows_observed": 7,
     "scope": "daily_rows_no_cross_system_attribution", "date_range": {"start": "2026-12-08", "end": "2026-12-14"}}]}
PROPOSAL = {"environmentId": WORKSPACE, "status": "proposal", "evidenceFingerprint": "a" * 64, "target": {"value": "100"}}


class ResearchContextTests(unittest.TestCase):
    def test_recent_canonical_candidate_discovery(self):
        rows = [row(CRM, "hubspot.deals.search"), row(GA, "analytics.reports.run"),
                row(NEW, "hubspot.deals.search", completed_at="2026-12-15T10:00:00Z")]
        self.assertEqual(select_diagnostic_runs(rows, org=ORG, workspace=WORKSPACE, environment="synthetic", now=NOW),
                         {"crm": NEW, "analytics": GA})

    def test_discovery_filters_workspace_and_run_shape(self):
        for changes in [{"org_id": WORKSPACE}, {"environment_id": ORG}, {"environment": "production"},
                        {"run_type": "dry_run"}, {"status": "failed"}, {"completed_at": "2026-12-01T00:00:00Z"},
                        {"completed_at": "2026-12-17T00:00:00Z"}, {"definition_snapshot": {"steps": [{"type": "write"}]}}]:
            with self.subTest(changes=changes):
                result = select_diagnostic_runs([row(CRM, "hubspot.deals.search", **changes), row(GA, "analytics.reports.run")],
                    org=ORG, workspace=WORKSPACE, environment="synthetic", now=NOW)
                self.assertEqual(result, {"analytics": GA})
        self.assertEqual(select_diagnostic_runs([row(CRM, "hubspot.deals.search")] * 21,
                         org=ORG, workspace=WORKSPACE, environment="synthetic", now=NOW), {})

    def test_separate_context_not_causal(self):
        original = deepcopy(PROPOSAL)
        result = reconcile_context(ASSESSMENT, org=ORG, workspace=WORKSPACE, environment="synthetic",
                                   runs=RUNS, proposal=original)
        self.assertEqual(result["status"], "observational_context")
        self.assertEqual(result["confidence"], "observational_only")
        self.assertIsNone(result["crossSourceConversionRate"])
        self.assertIsNone(result["attributedRevenue"])
        self.assertFalse(result["executionAuthorized"])
        self.assertFalse(result["numericTargetAdjusted"])
        self.assertEqual(original, PROPOSAL)
        self.assertEqual(result["sources"]["crm"]["value"], 10)

    def test_reject_scope_mismatch_duplicate_missing_and_malformed_evidence(self):
        for assessment in [ASSESSMENT | {"org_id": WORKSPACE}, ASSESSMENT | {"source_runs": {"crm": GA, "analytics": CRM}},
                           ASSESSMENT | {"evidence": ASSESSMENT["evidence"][:1]},
                           ASSESSMENT | {"evidence": ASSESSMENT["evidence"] * 2},
                           ASSESSMENT | {"evidence": [ASSESSMENT["evidence"][0] | {"value": True}, ASSESSMENT["evidence"][1]]}]:
            with self.subTest(assessment=assessment):
                result = reconcile_context(assessment, org=ORG, workspace=WORKSPACE, environment="synthetic",
                                           runs=RUNS, proposal=PROPOSAL)
                self.assertEqual(result["status"], "unknown")
                self.assertFalse(result["executionAuthorized"])
