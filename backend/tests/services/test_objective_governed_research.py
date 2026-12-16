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
    def run_probe(self, *, read_failure=False, role_revoked=False, wrong_account=False, truncated=False):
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
        def read(ctx, action, params):
            self.assertEqual(ctx.actor_id, ACTOR)
            self.assertEqual(ctx.environment_name, "synthetic")
            self.assertEqual(params["connector_id"], CONNECTOR)
            calls.append(action)
            if action.endswith(".list"):
                data = {"results": [{"id": "1"}, {"id": "2"}], "total": 2, "truncated": truncated,
                        "coverage": {"complete": not truncated, "returned": 2, "total_reported": 2}}
            else:
                rid = params["deal_id"]
                data = {"evidence": {"system": "hubspot", "record_type": "deal", "record_id": rid,
                                     "stage_outcome": "won"}}
            return NS(data=data, success=not (read_failure and action.endswith(".get")), connector_id=CONNECTOR)
        def source(client, org, *, connector_id, record_type, data):
            return {"connector_id": CONNECTOR, "environment": "synthetic",
                    "account": "different" if wrong_account else "account",
                    "record_id": data["evidence"]["record_id"]}
        def decision(contribution, record, direction):
            first = record["current"]["evidence"]["record_id"] == "1"
            return NS(decision="success", effective_date="2026-11-01" if first else "2026-12-01",
                      value=100 if first else 50, currency="USD")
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
        with patch.dict(sys.modules, modules):
            result = research_objective(client, ORG, CONTRACT, "synthetic", settings, ACTOR,
                                        now=datetime(2026, 12, 16, tzinfo=timezone.utc))
        return result, calls

    def test_reads_only_canonical_list_and_get(self):
        result, calls = self.run_probe()
        self.assertEqual(result["status"], "proposal")
        self.assertFalse(result["executionAuthorized"])
        self.assertEqual(calls, ["hubspot.deals.list", "hubspot.deals.get", "hubspot.deals.get"])

    def test_scope_or_read_failure_interrupts_research(self):
        for defect in ("read_failure", "role_revoked", "wrong_account", "truncated"):
            with self.subTest(defect=defect):
                result, calls = self.run_probe(**{defect: True})
                self.assertEqual(result["status"], "unknown")
                self.assertNotIn("target", result)
                self.assertLess(len(calls), 3)
