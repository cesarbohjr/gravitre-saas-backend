"""Offline confirmation/admission contracts, including fixture-backed RPC handoff."""
from copy import deepcopy
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace as NS
import sys
import unittest
from unittest.mock import MagicMock, patch
from uuid import UUID

from app.services.objective_research_confirmation import (
    ResearchConfirmationBlocked, confirm_researched_target, execution_blocker, prepare_confirmed_contract,
)

ORG, WORKSPACE, ACTOR, GOAL, REV, NEXT = (str(UUID(int=i)) for i in range(1, 7))
FINGERPRINT = "a" * 64
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)
CONTRACT = {"metricKey": "won_revenue", "sourceSystem": "hubspot", "verificationRecipe": "crm-deal-progress",
            "definitionSource": "platform", "unit": "currency", "direction": "increase", "environmentId": WORKSPACE,
            "statement": "Increase sales next month", "targetConfirmationRequired": True, "constraints": {},
            "target": {"value": None, "requested": None, "numericStatus": "not_established", "relative": False, "window": {
                "kind": "dated", "timezone": "UTC", "start": "2027-01-01", "end": "2027-01-31"}},
            "baseline": {"value": 25, "status": "verified", "currency": "USD"}}
PROPOSAL = {"status": "proposal", "metricKey": "won_revenue", "currency": "USD", "environmentId": WORKSPACE,
            "sourceSystem": "hubspot", "measurementRecipe": "crm-deal-progress", "evidenceFingerprint": FINGERPRINT,
            "target": {"value": "100.5", "start": "2027-01-01", "endExclusive": "2027-02-01"},
            "basis": "complete_observed_crm_census_not_objective_attribution", "method": "recover_previously_observed_level",
            "notAForecast": True, "requiresConfirmation": True, "executionAuthorized": False}


def prepare(**overrides):
    return prepare_confirmed_contract(**({"contract": deepcopy(CONTRACT), "saved": deepcopy(PROPOSAL),
        "fresh": deepcopy(PROPOSAL), "actor": ACTOR, "workspace": WORKSPACE, "selection": FINGERPRINT,
        "now": NOW} | overrides))


def pending():
    return {"id": GOAL, "status": "draft", "success_metrics": {"contract": deepcopy(CONTRACT)},
            "plan": {"id": REV, "estimated_impact": {"revision": 1, "environmentId": WORKSPACE,
                                                     "targetResearch": deepcopy(PROPOSAL)}}}


def confirmed():
    c = prepare()
    receipt = {"actorId": ACTOR, "environmentId": WORKSPACE, "parentRevisionId": REV, "revisionId": NEXT,
               "target": c["target"], "evidenceFingerprint": FINGERPRINT, "executionAuthorized": False}
    c["targetConfirmation"] = receipt
    return {"id": GOAL, "status": "draft", "success_metrics": {"contract": c},
            "plan": {"id": NEXT, "estimated_impact": {"revision": 2, "environmentId": WORKSPACE,
                                                      "targetConfirmation": deepcopy(receipt)}}}


class ResearchTargetTests(unittest.TestCase):
    def test_confirmation_changes_only_target_and_definition_not_baseline(self):
        original = deepcopy(CONTRACT)
        contract = prepare(contract=original)
        self.assertEqual(original, CONTRACT)
        self.assertEqual(contract["target"]["value"], 100.5)
        self.assertEqual(contract["target"]["requested"], 100.5)
        self.assertEqual(contract["target"]["currency"], "USD")
        self.assertEqual(contract["target"]["numericStatus"], "specified")
        self.assertEqual(contract["gap"], 75.5)
        self.assertEqual(contract["baseline"], CONTRACT["baseline"])
        self.assertTrue(contract["definitionConfirmed"])
        self.assertEqual(contract["confirmedBy"], ACTOR)
        self.assertNotIn("targetConfirmationRequired", contract)

    def test_refuse_stale_or_mismatched_evidence(self):
        for overrides in [
            {"selection": "b" * 64}, {"workspace": ORG}, {"actor": "fake"},
            {"fresh": PROPOSAL | {"status": "unknown"}},
            {"fresh": PROPOSAL | {"evidenceFingerprint": "b" * 64}},
            {"fresh": PROPOSAL | {"currency": "CAD"}},
            {"fresh": PROPOSAL | {"target": PROPOSAL["target"] | {"value": "101"}}},
            {"now": datetime(2027, 1, 2, tzinfo=timezone.utc)},
            {"contract": CONTRACT | {"target": CONTRACT["target"] | {"value": 250}}},
        ]:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ResearchConfirmationBlocked):
                    prepare(**overrides)

    def test_no_unrepresentable_amount_or_wrong_date(self):
        for value in ("0", "-1", "NaN", "Infinity", "100.000000000000000001"):
            p = PROPOSAL | {"target": PROPOSAL["target"] | {"value": value}}
            with self.subTest(value=value), self.assertRaises(ResearchConfirmationBlocked):
                prepare(saved=p, fresh=p)
        p = PROPOSAL | {"target": PROPOSAL["target"] | {"endExclusive": "2027-02-02"}}
        with self.assertRaises(ResearchConfirmationBlocked):
            prepare(saved=p, fresh=p)

    def test_unknown_source_research_blocks_even_legacy_draft_without_marker(self):
        goal = pending()
        goal["success_metrics"]["contract"].pop("targetConfirmationRequired")
        goal["plan"]["estimated_impact"]["targetResearch"] = {"status": "unknown", "reason": "currency_or_amount_unverified", "requiresConfirmation": True, "executionAuthorized": False}
        self.assertIsNotNone(execution_blocker(goal, REV))
        with self.assertRaises(ResearchConfirmationBlocked):
            prepare(saved=goal["plan"]["estimated_impact"]["targetResearch"])

    def test_census_scope_cannot_change_at_confirmation(self):
        p = PROPOSAL | {"sourceCensusScope": "provider_won_marker_two_historical_windows"}
        with self.assertRaises(ResearchConfirmationBlocked):
            prepare(saved=p, fresh=PROPOSAL)
        self.assertEqual(prepare(saved=p, fresh=p)["target"]["value"], 100.5)

    def test_secondary_context_cannot_change_numeric_confirmation(self):
        p = PROPOSAL | {"crossSourceContext": {"attributedRevenue": 9999}}
        self.assertEqual(prepare(saved=p), prepare())

    def test_dispatch_requires_current_revision_and_sealed_matching_target(self):
        self.assertIsNotNone(execution_blocker(pending(), REV))
        goal = confirmed()
        self.assertIsNone(execution_blocker(goal, NEXT))
        self.assertIsNotNone(execution_blocker(goal, None))
        self.assertIsNotNone(execution_blocker(goal, REV))
        goal["success_metrics"]["contract"]["target"] = {"value": 123}
        self.assertIsNotNone(execution_blocker(goal, NEXT))
        self.assertIsNone(execution_blocker({"success_metrics": {"contract": {}}, "plan": {}}, None))

    def test_confirmation_admission_persists_once_or_replays_without_read(self):
        settings = NS(app_env="test", supabase_url="http://127.0.0.1:54321",
            objective_source_research_qualification_enabled=True, objective_source_research_org_id=ORG,
            objective_source_research_environment_id=WORKSPACE)
        client = MagicMock()
        current = pending()
        final = confirmed()
        receipt = final["success_metrics"]["contract"]["targetConfirmation"]
        modules = {}
        def fixture(name, **attrs):
            mod = ModuleType(name)
            mod.__dict__.update(attrs)
            modules[name] = mod
        read = MagicMock(return_value=PROPOSAL)
        role = MagicMock(return_value="admin")
        fixture("app.services.objective_continuation", current_execution_role=role)
        fixture("app.services.objective_execution_scope", objective_environment_id=lambda *a: WORKSPACE)
        fixture("app.services.objective_governed_research", research_objective=read)
        fixture("app.services.objective_capability_composer", load_objective=lambda *a: current,
                plan_objective=lambda *a, **k: {"contract": k["existing_contract"], "plan": {}},
                objective_plan_fields=lambda *a, **k: {"proposed_steps": []})
        def call(selection=FINGERPRINT):
            return confirm_researched_target(client, settings, org=ORG, workspace=WORKSPACE,
                environment="synthetic", actor=ACTOR, objective=GOAL, revision=REV, selection=selection, now=NOW)
        with patch.dict(sys.modules, modules):
            with self.assertRaises(ResearchConfirmationBlocked):
                call("b" * 64)
            read.assert_not_called()
            client.rpc.assert_not_called()
            read.return_value = {"status": "unknown", "reason": "source_research_deadline_exceeded"}
            with self.assertRaisesRegex(ResearchConfirmationBlocked, "^target_recheck_source_research_deadline_exceeded$"):
                call()
            read.return_value = {"status": "unknown", "reason": "source_has_no_records"}
            with self.assertRaisesRegex(ResearchConfirmationBlocked, "^target_recheck_source_has_no_records$"):
                call()
            client.rpc.assert_not_called()
            read.return_value = PROPOSAL | {"evidenceFingerprint": "b" * 64}
            with self.assertRaisesRegex(ResearchConfirmationBlocked, "^target_recheck_evidence_changed$"):
                call()
            client.rpc.assert_not_called()
            read.reset_mock()
            read.return_value = PROPOSAL
            client.rpc.return_value.execute.return_value.data = {"status": "confirmed", "objectiveId": GOAL,
                "revisionId": NEXT, "targetConfirmation": receipt, "executionAuthorized": False}
            self.assertEqual(call()["status"], "confirmed")
            read.assert_called_once()
            args = client.rpc.call_args.args
            self.assertEqual(args[0], "confirm_objective_research_target")
            self.assertEqual(args[1]["p_expected"], REV)
            self.assertEqual(args[1]["p_contract"]["target"]["value"], 100.5)
            # Transport acknowledges only a matching receipt.
            current = final
            client.rpc.return_value.execute.return_value.data["status"] = "replayed"
            self.assertEqual(call()["status"], "replayed")
            read.assert_called_once()
            self.assertIsNone(client.rpc.call_args.args[1]["p_contract"])
            role.return_value = "viewer"
            with self.assertRaises(ResearchConfirmationBlocked):
                call()
            self.assertEqual(client.rpc.call_count, 2)


if __name__ == "__main__":
    unittest.main()

