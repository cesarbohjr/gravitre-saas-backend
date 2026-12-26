"""Offline adapter control-flow probes using fixture Core boundaries."""
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace as NS
import sys
import unittest
from unittest.mock import MagicMock, patch

from app.services.objective_governed_research import research_objective
from app.services.objective_research_evidence import qualification_enabled

ORG = "11111111-1111-4111-8111-111111111111"
WORKSPACE = "22222222-2222-4222-8222-222222222222"
ACTOR = "33333333-3333-4333-8333-333333333333"
CONNECTOR = "44444444-4444-4444-8444-444444444444"
CONTRACT = {"metricKey": "won_revenue", "unit": "currency", "direction": "increase",
            "definitionSource": "platform", "environmentId": WORKSPACE, "sourceSystem": "hubspot",
            "verificationRecipe": "crm-deal-progress", "target": {"value": None, "window": {
                "kind": "dated", "timezone": "UTC", "start": "2027-01-01", "end": "2027-01-31"}}}


class AdapterTests(unittest.TestCase):
    def run_probe(self, *, read_failure=False, role_revoked=False, wrong_account=False, truncated=False, capped=False, defect=None, seconds_per_read=0, cohort_size=2, approval_lost=False, empty=False):
        settings = NS(app_env="test", supabase_url="http://127.0.0.1:54321",
                      objective_source_research_qualification_enabled=True,
                      objective_source_research_org_id=ORG, objective_source_research_environment_id=WORKSPACE)
        self.assertTrue(qualification_enabled(settings, ORG, WORKSPACE, "synthetic"))
        connector = {"id": CONNECTOR, "org_id": ORG, "environment": "synthetic", "type": "hubspot",
                     "status": "connected", "config": {"portal_id": "account"}}
        client = MagicMock()
        q = client.table.return_value
        for method in ("select", "eq", "in_", "is_", "limit"):
            getattr(q, method).return_value = q
        q.execute.return_value.data = [connector]
        recipe = NS(key="crm-deal-progress", source_system="hubspot", record_type="deal",
                    read_action="hubspot.deals.get", contributions=[NS(metric_key="won_revenue")],
                    baseline_read=None, measure_window_days=120)
        calls = []
        clock = [0.0]
        def read(ctx, action, params):
            self.assertEqual(ctx.actor_id, ACTOR)
            self.assertEqual(ctx.environment_name, "synthetic")
            self.assertEqual(params["connector_id"], CONNECTOR)
            calls.append(action)
            clock[0] += seconds_per_read
            if action.endswith(".list") and empty:
                data = {"results": [], "total": 0, "truncated": truncated,
                        "coverage": {"complete": not truncated, "returned": 0, "total_reported": 0}}
            elif action.endswith(".list") and capped:
                data = {"results": [{"id": str(x)} for x in range(20)], "total": 91,
                        "truncated": True, "coverage": {"complete": False, "returned": 20, "total_reported": 91}}
            elif action.endswith(".search"):
                self.assertEqual(params["limit"], 20)
                self.assertEqual(params["max_records"], 20)
                groups = params["filter_groups"]
                for group in groups:
                    self.assertEqual(group["filters"][0], {"propertyName": "hs_is_closed_won", "operator": "EQ", "value": "true"})
                invalid = len(groups) == 2
                if invalid:
                    self.assertEqual(groups[0]["filters"][1]["operator"], "NOT_HAS_PROPERTY")
                    self.assertEqual(groups[1]["filters"][1]["operator"], "GTE")
                    records = [{"id": "invalid"}] if defect == "invalid_date" else []
                else:
                    self.assertEqual([f["operator"] for f in groups[0]["filters"]], ["EQ", "GTE", "LT"])
                    self.assertEqual(groups[0]["filters"][1]["value"], str(int(datetime(2026,10,15,tzinfo=timezone.utc).timestamp()*1000)))
                    records = [{"id": str(i), "properties": {"hs_is_closed_won": "true",
                                "closedate": "2026-11-01" if i % 2 else "2026-12-01"}}
                               for i in range(1, cohort_size + 1)]
                    if defect == "foreign_date": records[1]["properties"]["closedate"] = "2027-01-01"
                    if defect == "wrong_marker": records[1]["properties"]["hs_is_closed_won"] = "false"
                    if defect == "duplicate": records[1]["id"] = "1"
                    if defect == "changed_cohort" and calls.count("hubspot.deals.search") == 4:
                        records.pop()
                data = {"results": records, "total": len(records), "truncated": defect == "search_truncated" and not invalid,
                        "coverage": {"complete": not (defect == "search_truncated" and not invalid),
                                     "returned": len(records), "total_reported": len(records)}}
            elif action.endswith(".list"):
                data = {"results": [{"id": "1"}, {"id": "2"}], "total": 2, "truncated": truncated,
                        "coverage": {"complete": not truncated, "returned": 2, "total_reported": 2}}
            else:
                rid = params["deal_id"]
                data = {"evidence": {"system": "hubspot", "record_type": "deal", "record_id": rid,
                                     "stage_outcome": "won", "closedate": "2026-11-01" if int(rid) % 2 else (
                                         "2026-12-02" if defect == "changed_date" else "2026-12-01")}}
            return NS(data=data, success=not (read_failure and action.endswith(".get")), connector_id=CONNECTOR)
        def source(client, org, *, connector_id, record_type, data):
            return {"connector_id": CONNECTOR, "environment": "synthetic",
                    "account": "different" if wrong_account else "account",
                    "record_id": data["evidence"]["record_id"]}
        def decision(contribution, record, direction):
            first = int(record["current"]["evidence"]["record_id"]) % 2 == 1
            return NS(decision="success", effective_date="2026-11-01" if first else ("2026-12-02" if defect == "changed_date" else "2026-12-01"),
                      value=100 if first else 50, currency=None if defect == "missing_currency" else "USD")
        modules = {}
        def fixture(name, **attrs):
            mod = ModuleType(name)
            mod.__dict__.update(attrs)
            modules[name] = mod
        fixture("app.services.objective_execution_scope", active_environment_id=lambda *a: WORKSPACE)
        fixture("app.services.objective_continuation", current_execution_role=lambda *a: None if role_revoked and calls else "owner")
        fixture("app.services.sealed_read_execution", attributable_read_actor_id=lambda a: a, invoke_compiled_read=read)
        fixture("app.services.tool_types", ToolContext=NS)
        fixture("app.services.approved_measurement_source", connector_account=lambda c: "account", observed_read_source=source)
        fixture("app.connectors.repository", get_connector=lambda *a, **k: connector, ACTIVE_CONNECTOR_STATUSES={"connected"})
        fixture("app.connectors.action_catalog.registry", get_action_spec=lambda a: NS(kind="read", requires_approval=False, destructive=False))
        fixture("app.outcome_packs.registry", get_recipe=lambda k: (None, recipe))
        fixture("app.services.play_outcome_measurement", evaluate_contribution=decision, measurement_windows=lambda *a: {},
                read_params=lambda recipe, rid, windows, baseline: {"deal_id": rid, "include_evidence": True})
        with patch.dict(sys.modules, modules), patch("app.services.objective_governed_research.monotonic", side_effect=lambda: clock[0]):
            result = research_objective(client, ORG, CONTRACT, "synthetic", settings, ACTOR,
                                        now=datetime(2026, 12, 16, tzinfo=timezone.utc),
                                        authorization_check=lambda: not approval_lost or not calls)
        return result, calls

    def test_reads_only_canonical_list_and_get(self):
        result, calls = self.run_probe()
        self.assertEqual(result["status"], "proposal")
        self.assertFalse(result["executionAuthorized"])
        self.assertEqual(calls, ["hubspot.deals.list", "hubspot.deals.get", "hubspot.deals.get"])

    def test_run_authorization_fence_stops_reads_after_revocation(self):
        result, calls = self.run_probe(approval_lost=True)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["reason"], "research_scope_changed")
        self.assertNotIn("target", result)
        self.assertEqual(calls, ["hubspot.deals.list"])

    def test_scope_or_read_failure_interrupts_research(self):
        for defect in ("read_failure", "role_revoked", "wrong_account", "truncated"):
            with self.subTest(defect=defect):
                result, calls = self.run_probe(**{defect: True})
                self.assertEqual(result["status"], "unknown")
                self.assertNotIn("target", result)
                self.assertLess(len(calls), 3)


    def test_empty_source_is_named_only_when_the_census_is_complete(self):
        result, calls = self.run_probe(empty=True)
        self.assertEqual((result["status"], result["reason"]), ("unknown", "source_has_no_records"))
        self.assertNotIn("target", result)
        self.assertEqual(calls, ["hubspot.deals.list"])
        result, _ = self.run_probe(empty=True, truncated=True)
        self.assertNotEqual(result["reason"], "source_has_no_records")

    def test_explicit_cap_recovers_bounded_won_cohort(self):
        result, calls = self.run_probe(capped=True)
        self.assertEqual(result["status"], "proposal")
        self.assertEqual(result["target"]["value"], "100")
        self.assertEqual(result["sourceCensusScope"], "provider_won_marker_two_historical_windows")
        self.assertFalse(result["executionAuthorized"])
        self.assertEqual(calls, ["hubspot.deals.list", "hubspot.deals.search", "hubspot.deals.search",
                                 "hubspot.deals.get", "hubspot.deals.get", "hubspot.deals.search", "hubspot.deals.search"])

    def test_filtered_census_refuses_unsafe_or_changed_provider_evidence(self):
        for defect in ("invalid_date", "foreign_date", "wrong_marker", "duplicate", "search_truncated",
                       "missing_currency", "changed_date", "changed_cohort"):
            with self.subTest(defect=defect):
                result, calls = self.run_probe(capped=True, defect=defect)
                self.assertEqual(result["status"], "unknown")
                self.assertNotIn("target", result)
                self.assertFalse(result["executionAuthorized"])

    def test_malformed_truncation_is_not_a_fallback_license(self):
        result, calls = self.run_probe(truncated=True)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(calls, ["hubspot.deals.list"])


    def test_capped_scope_uses_bounded_additional_time_and_retains_all_authority_checks(self):
        result, calls = self.run_probe(capped=True, seconds_per_read=2)
        self.assertEqual(result["status"], "proposal")
        self.assertEqual(len(calls), 7)
        result, calls = self.run_probe(capped=True, seconds_per_read=6)
        self.assertEqual(result["reason"], "source_research_deadline_exceeded")
        self.assertNotIn("target", result)
        self.assertEqual(len(calls), 3)
        result, calls = self.run_probe(seconds_per_read=4)
        self.assertEqual(result["reason"], "source_research_deadline_exceeded")
        self.assertEqual(len(calls), 2)

    def test_full_capped_cohort_budget_covers_audited_source_and_stability_reads(self):
        for count in (10, 20):
            with self.subTest(count=count):
                result, calls = self.run_probe(capped=True, cohort_size=count, seconds_per_read=2.4)
                self.assertEqual(result["status"], "proposal")
                self.assertEqual(result["target"]["value"], str(count // 2 * 100))
                self.assertEqual(len(calls), count + 5)
                self.assertEqual(calls.count("hubspot.deals.search"), 4)
                self.assertFalse(result["executionAuthorized"])
        result, calls = self.run_probe(capped=True, cohort_size=20, seconds_per_read=4)
        self.assertEqual(result["reason"], "source_research_deadline_exceeded")
        self.assertLess(len(calls), 25)
        self.assertNotIn("target", result)

    def test_missing_currency_is_distinct_from_changed_record_or_transport_failure(self):
        result, _ = self.run_probe(capped=True, defect="missing_currency")
        self.assertEqual(result["reason"], "currency_or_amount_unverified")
        result, _ = self.run_probe(capped=True, defect="changed_date")
        self.assertEqual(result["reason"], "filtered_census_record_changed")
        result, _ = self.run_probe(capped=True, read_failure=True)
        self.assertEqual(result["reason"], "source_record_read_failed")
