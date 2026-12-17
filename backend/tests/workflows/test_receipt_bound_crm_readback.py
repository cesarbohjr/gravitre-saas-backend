"""Receipt continuation must not turn an approved create into a second write."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.services import approved_measurement_source, objective_outcome_receipts, outcome_verification
from app.workflows.handlers import InvokeToolHandler, ToolStepFailedError
from app.workflows.registry import StepContext
from app.outcome_packs.manifests.growth_pipeline import PLAYS
from tests.services.test_a9_v2_measurement_source import Client

CONFIG = {"action": "capability.crm.deal.read", "capability_id": "crm.deal.read",
          "receipt_readback_from": "create-opportunity"}


@pytest.fixture
def journey(monkeypatch):
    prior = {"success": True, "outcome_verified": True, "invoke_action": "hubspot.deals.create",
             "verification": {"verified": True, "resource_id": "9002000"}}
    ctx = StepContext(settings=None, org_id="org-a", user_id="member", run_id="run-a",
        environment_name="sandbox", step_id="confirm-created-opportunity", step_type="invoke_tool",
        step_index=5, config=deepcopy(CONFIG),
        parameters={"connector_id": "ambient-b", "deal_id": "ambient-record"},
        step_outputs={"create-opportunity": prior}, client=object(), is_dry_run=False)
    receipt = {"id": "receipt-a", "connector_id": "connector-a", "verified_record_id": "9002000",
        "dispatch_committed_at": "2026-12-16T00:00:00+00:00",
        "org_id": "org-a", "claim_generation": 2, "dispatch_claim_generation": 2,
        "verified_record_generation": 2,
        "original_args": {"connector_id": "connector-a", "properties": {"dealname": "Approved"},
            approved_measurement_source.RECEIPT_SOURCE_ARG: {"connector_id": "connector-a",
                "environment": "sandbox", "account": "40000001"}}}
    ctx.client = Client(write_invoke_idempotency=[receipt])
    calls = []
    proof = SimpleNamespace(verified=True, resource_id="9002000", read_action="hubspot.deals.get")
    def get_receipt(client, org, run, action):
        assert client is ctx.client and (org, run, action) == ("org-a", "run-a", "hubspot.deals.create")
        return receipt
    def verify(**kwargs):
        calls.append(kwargs)
        return proof
    monkeypatch.setattr(objective_outcome_receipts, "committed_receipt_row", get_receipt)
    monkeypatch.setattr(outcome_verification, "verify_sealed_write_readback", verify)
    return ctx, receipt, proof, calls


def test_manifest_declares_real_post_write_read():
    play = next(p for p in PLAYS if p["key"] == "meeting-to-opportunity")
    steps = play["workflow_steps"]
    assert steps[-2]["id"] == "create-opportunity"
    assert steps[-1]["config"]["receipt_readback_from"] == steps[-2]["id"]
    assert steps[-1]["config"]["action"] == "capability.crm.deal.read"
    assert ["crm.deal.read"] in play["capability_groups"]


@pytest.mark.parametrize("recovered", [False, True])
def test_normal_and_recovered_readback_is_same_receipt_and_read_only(journey, recovered):
    ctx, receipt, _, calls = journey
    if recovered:
        ctx.step_outputs["create-opportunity"]["reconciled"] = True
    result = InvokeToolHandler().execute(ctx)
    assert result["invoke_action"] == "hubspot.deals.get"
    assert result["receipt_id"] == receipt["id"] and result["entity_id"] == "9002000"
    assert result["receipt_readback"] is True and result["outcome_effect"] == "read_only"
    assert len(calls) == 1 and calls[0]["ctx"].connector_id == "connector-a"
    assert calls[0]["ctx"].environment_name == "sandbox"
    assert calls[0]["result_data"] == {"id": "9002000"}
    assert calls[0]["sealed_args"] == {"connector_id": "connector-a", "properties": {"dealname": "Approved"}}


@pytest.mark.parametrize("bad", ["missing_prior", "unverified", "wrong_record", "wrong_connector", "wrong_action", "wrong_generation", "missing_provenance", "wrong_environment"])
def test_refuses_invalid_lineage_before_provider_read(journey, bad):
    ctx, receipt, _, calls = journey
    if bad == "missing_prior":
        ctx.step_outputs.clear()
    elif bad == "unverified":
        ctx.step_outputs["create-opportunity"]["verification"]["verified"] = False
    elif bad == "wrong_record":
        receipt["verified_record_id"] = "different-record"
    elif bad == "wrong_connector":
        receipt["connector_id"] = "different-connector"
    elif bad == "wrong_generation":
        receipt["verified_record_generation"] = 1
    elif bad == "missing_provenance":
        receipt.pop("verified_record_id")
    elif bad == "wrong_environment":
        receipt["original_args"][approved_measurement_source.RECEIPT_SOURCE_ARG]["environment"] = "production"
    else:
        ctx.config["action"] = "capability.crm.deal.create"
    with pytest.raises(ToolStepFailedError):
        InvokeToolHandler().execute(ctx)
    assert not calls


@pytest.mark.parametrize("bad", ["wrong_record", "wrong_provider", "not_verified"])
def test_refuses_inconclusive_post_write_read(journey, bad):
    ctx, _, proof, calls = journey
    if bad == "wrong_record":
        proof.resource_id = "other"
    elif bad == "wrong_provider":
        proof.read_action = "salesforce.opportunities.get"
    else:
        proof.verified = False
    with pytest.raises(ToolStepFailedError):
        InvokeToolHandler().execute(ctx)
    assert len(calls) == 1
