"""Offline evidence reducer tests; no provider, database, or model calls."""
from copy import deepcopy
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
import unittest

from app.services.objective_research_evidence import (
    Observation, complete_census, qualification_enabled, recovery_proposal, strategic_candidates,
)
from app.services.objective_governed_research import research_objective

ORG = "11111111-1111-4111-8111-111111111111"
WORKSPACE = "22222222-2222-4222-8222-222222222222"
CONTRACT = {"metricKey": "won_revenue", "unit": "currency", "direction": "increase",
            "definitionSource": "platform", "environmentId": WORKSPACE, "sourceSystem": "hubspot",
            "verificationRecipe": "crm-deal-progress",
            "target": {"value": None, "window": {"kind": "dated", "timezone": "UTC",
                                                 "start": "2027-01-01", "end": "2027-01-31"}}}
ROWS = [Observation("1", "connector", "account", "won", "success", "2026-11-01", 100, "USD"),
        Observation("2", "connector", "account", "won", "success", "2026-12-01", 50, "USD")]


def proposal(**changes):
    return recovery_proposal(**({"contract": deepcopy(CONTRACT), "org": ORG, "workspace": WORKSPACE,
                                 "connector": "connector", "account": "account",
                                 "recipe": "crm-deal-progress", "source": "hubspot",
                                 "observations": deepcopy(ROWS), "complete": True,
                                 "as_of": date(2026, 12, 16)} | changes))


class EvidenceTests(unittest.TestCase):
    def test_recovery_not_forecast_or_approval(self):
        contract = deepcopy(CONTRACT)
        result = proposal(contract=contract)
        self.assertEqual(result["status"], "proposal")
        self.assertEqual(result["target"]["value"], "100")
        self.assertEqual(result["baseline"]["value"], "50")
        self.assertEqual(result["baseline"]["start"], "2026-11-15")
        self.assertEqual(result["referencePeriod"]["start"], "2026-10-15")
        self.assertEqual(result["target"]["endExclusive"], "2027-02-01")
        self.assertTrue(result["requiresConfirmation"])
        self.assertTrue(result["notAForecast"])
        self.assertFalse(result["executionAuthorized"])
        self.assertEqual(contract, CONTRACT)

    def test_order_independent_and_evidence_sensitive(self):
        self.assertEqual(proposal(), proposal(observations=ROWS[::-1]))
        self.assertNotEqual(proposal()["evidenceFingerprint"],
                            proposal(observations=[replace(ROWS[0], record_id="3"), ROWS[1]])["evidenceFingerprint"])

    def test_fails_closed_on_data_defects(self):
        for changes in [
            {"complete": False}, {"observations": []}, {"observations": [ROWS[0]]},
            {"observations": [*ROWS, ROWS[0]]}, {"observations": ROWS * 11},
            *({"observations": [ROWS[0], replace(ROWS[1], **defect)]} for defect in [
                {"account": "wrong"}, {"connector_id": "wrong"}, {"currency": "CAD"},
                {"currency": None}, {"day": None}, {"day": "2027-01-01"},
                {"amount": float("nan")}, {"amount": True}, {"amount": "1E-999999999"},
                {"amount": -1}, {"amount": 100}, {"decision": "undecided"},
                {"state": "open"}, {"state": "unknown"},
            ]),
        ]:
            with self.subTest(changes=changes):
                result = proposal(**changes)
                self.assertEqual(result["status"], "unknown")
                self.assertNotIn("target", result)
                self.assertFalse(result["executionAuthorized"])

    def test_contract_guards(self):
        for changes in [{"definitionSource": "org"}, {"environmentId": ORG}, {"metricKey": "deals_won"},
                        {"constraints": {"audience": "enterprise"}}, {"direction": "decrease"}]:
            with self.subTest(changes=changes):
                self.assertEqual(proposal(contract=CONTRACT | changes)["status"], "unknown")
        for changes in [{"value": 20}, {"requested": 20}, {"relative": 0.2}, {"currency": "CAD"},
                        {"window": {"kind": "rolling"}}, {"window": CONTRACT["target"]["window"] | {"start": "2026-12-01"}}]:
            with self.subTest(changes=changes):
                self.assertEqual(proposal(contract=CONTRACT | {"target": CONTRACT["target"] | changes})["status"], "unknown")

    def test_census_coverage(self):
        good = {"results": [{"id": "1"}], "total": 1, "truncated": False,
                "coverage": {"complete": True, "returned": 1, "total_reported": 1}}
        self.assertEqual(complete_census(good), good["results"])
        for changes in [{"total": 2}, {"truncated": True}, {"next": "cursor"}, {"has_more": 0},
                        {"paging": {"next": {}}}, {"coverage": {"complete": True, "returned": 1}},
                        {"coverage": good["coverage"] | {"total_reported": None}},
                        {"coverage": good["coverage"] | {"complete": False}},
                        {"results": [{"id": "1"}] * 21}]:
            with self.subTest(changes=changes):
                self.assertIsNone(complete_census(good | changes))

    def test_qualification_scope(self):
        settings = dict(objective_source_research_qualification_enabled=True, app_env="test",
                        objective_source_research_org_id=ORG, objective_source_research_environment_id=WORKSPACE,
                        supabase_url="http://127.0.0.1:54321")
        self.assertTrue(qualification_enabled(SimpleNamespace(**settings), ORG, WORKSPACE, "synthetic"))
        self.assertFalse(qualification_enabled(SimpleNamespace(**settings), ORG, WORKSPACE, "production"))
        self.assertFalse(qualification_enabled(SimpleNamespace(**settings), ORG, ORG, "synthetic"))
        for changes in [{"app_env": "production"}, {"objective_source_research_qualification_enabled": False},
                        {"supabase_url": "https://prod.example"}, {"supabase_url": "http://127.0.0.1:54321/path"},
                        {"supabase_url": "http://localhost:54321"}, {"supabase_url": "http://127.0.0.1:54321.evil"}]:
            with self.subTest(changes=changes):
                self.assertFalse(qualification_enabled(SimpleNamespace(**(settings | changes)), ORG, WORKSPACE, "staging"))

    def test_disabled_adapter_no_dependencies_or_source_reads(self):
        self.assertIsNone(research_objective(None, ORG, CONTRACT, "production", None, "actor", now=None))

    def test_advisory_candidates_do_not_reorder_or_authorize(self):
        steps = [{"playKey": "qualified", "movesPrimary": True, "status": "ready", "capabilityVendors": {"crm": "hubspot"}},
                 {"playKey": "blocked", "movesPrimary": True, "status": "blocked", "capabilityVendors": {"crm": "hubspot"}},
                 {"playKey": "other", "movesPrimary": True, "status": "ready", "capabilityVendors": {"crm": "other"}}]
        plan = {"steps": steps}
        before = deepcopy(plan)
        self.assertEqual(strategic_candidates(proposal(), plan),
                         [{"playKey": "qualified", "requiresNormalGovernance": True, "executionAuthorized": False}])
        self.assertEqual(plan, before)
        self.assertEqual(strategic_candidates({"status": "unknown"}, plan), [])


if __name__ == "__main__":
    unittest.main()



class ResearchConfirmationGateTests(unittest.TestCase):
    def test_qualified_unknown_and_proposal_require_confirmation(self):
        from app.services.objective_research_evidence import requires_research_confirmation
        for status in ("unknown", "proposal"):
            self.assertTrue(requires_research_confirmation({"status": status}))
        self.assertFalse(requires_research_confirmation(None))
        self.assertFalse(requires_research_confirmation({"status": "unrelated"}))
