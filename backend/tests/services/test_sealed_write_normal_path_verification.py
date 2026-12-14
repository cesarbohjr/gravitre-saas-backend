"""An approved write is verified the same way on the normal path and in stale-run recovery (#638 7684884629).

The normal path reads the approved record back from the source of record and compares
every sealed changed value, through the call recovery settles by
(``reconcile_uncertain_write(confirm_sealed_values=True)``). A provider acknowledgment,
record existence, a different record, a different, missing or unreadable value never
verifies.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.services import outcome_reconciliation
from app.services.outcome_verification import rollup, verify_sealed_write_readback
from app.services.stale_run_recovery import _sealed_readback_evidence

UPDATE = "hubspot.deals.update"
CREATE = "hubspot.deals.create"
SEALED_UPDATE = {"deal_id": "9001000", "properties": {"amount": "16000"}, "connector_id": "c-1",
                 "_capability_resolved_from": "crm.deal.update"}
SEALED_CREATE = {"properties": {"dealname": "Acme expansion", "amount": "5000"}, "connector_id": "c-1"}


class _Provider:
    """A stubbed provider transport: records keyed by id, reads by id or by name."""

    def __init__(self, records: dict[str, dict[str, Any]] | None = None, *, readable: bool = True) -> None:
        self.records = records or {}
        self.readable = readable
        self.reads: list[tuple[str, dict[str, Any]]] = []

    def read(self, _ctx: Any, action: str, params: dict[str, Any]) -> Any:
        self.reads.append((action, dict(params)))
        if not self.readable:
            return SimpleNamespace(success=False, data={"error": "unavailable"})
        if action == "hubspot.deals.get":
            rid = str(params.get("deal_id") or params.get("id") or "")
            record = self.records.get(rid)
            if record is None:
                return SimpleNamespace(success=False, data={"error": "not_found"})
            return SimpleNamespace(success=True, data={"deal": dict(record)})
        if action == "hubspot.deals.search":
            name = str(params.get("dealname") or params.get("query") or "")
            rows = [r for r in self.records.values() if r.get("properties", {}).get("dealname") == name]
            return SimpleNamespace(success=True, data={"results": rows})
        return SimpleNamespace(success=False, data={})


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch):
    def install(p: _Provider) -> _Provider:
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", p.read)
        monkeypatch.setattr(outcome_reconciliation, "_registered",
                            lambda a: a if a in {"hubspot.deals.get", "hubspot.deals.search"} else None)
        return p

    return install


def _deal(rid: str, **props: str) -> dict[str, Any]:
    return {"id": rid, "properties": dict(props)}


CTX = SimpleNamespace(connector_id="c-1")


def test_the_approved_record_holding_every_sealed_value_is_verified(provider) -> None:
    p = provider(_Provider({"9001000": _deal("9001000", amount="16000", dealstage="closedlost")}))
    ev = verify_sealed_write_readback(ctx=CTX, invoke_action=UPDATE, sealed_args=SEALED_UPDATE,
                                      result_data={"deal": {"id": "9001000"}})
    assert ev.verified is True and ev.detail == "follow_up_fields_confirmed"
    assert ev.resource_id == "9001000" and ev.read_action == "hubspot.deals.get" and ev.effect == "updated"
    assert [dict(c) for c in ev.compared] == [{"field": "amount", "sealed": "16000", "observed": "16000", "match": True}]
    assert p.reads and all(params.get("deal_id") == "9001000" for _a, params in p.reads)
    assert rollup([{"consequential": True, "success": True, "verification": ev.as_dict()}]).status == "completed"


@pytest.mark.parametrize(
    ("records", "readable", "result_data", "why"),
    [
        ({"9001000": _deal("9001000", amount="15000")}, True, {"deal": {"id": "9001000"}}, "different value"),
        ({"9001000": _deal("9001000", dealstage="closedlost")}, True, {"deal": {"id": "9001000"}}, "value missing"),
        ({"9001000": _deal("9009999", amount="16000")}, True, {"deal": {"id": "9001000"}}, "read returns another record"),
        ({}, True, {"deal": {"id": "9001000"}}, "record not found"),
        ({"9001000": _deal("9001000", amount="16000")}, False, {"deal": {"id": "9001000"}}, "unreadable"),
        ({"9001000": _deal("9001000", amount="16000")}, True, {"deal": {"id": "9002000"}}, "write names another record"),
    ],
)
def test_missing_different_or_unreadable_evidence_stays_unverified(provider, records, readable, result_data, why) -> None:
    provider(_Provider(records, readable=readable))
    ev = verify_sealed_write_readback(ctx=CTX, invoke_action=UPDATE, sealed_args=SEALED_UPDATE, result_data=result_data)
    assert ev.verified is False, why
    assert rollup([{"consequential": True, "success": True, "verification": ev.as_dict()}]).status != "completed", why


def test_a_provider_acknowledgment_with_no_readback_never_verifies(monkeypatch) -> None:
    monkeypatch.setattr(outcome_reconciliation, "_registered", lambda _a: None)
    ev = verify_sealed_write_readback(ctx=CTX, invoke_action=UPDATE, sealed_args=SEALED_UPDATE,
                                      result_data={"deal": {"id": "9001000"}, "ok": True, "status": 200})
    assert ev.verified is False and ev.detail.startswith("sealed_readback_unknown")


def test_a_write_with_no_approved_identity_never_verifies(provider) -> None:
    provider(_Provider({"9001000": _deal("9001000", amount="16000")}))
    sealed = {"properties": {"amount": "16000"}, "connector_id": "c-1"}
    ev = verify_sealed_write_readback(ctx=CTX, invoke_action=UPDATE, sealed_args=sealed,
                                      result_data={"deal": {"id": "9001000"}})
    assert ev.verified is False


def test_no_tool_context_never_verifies() -> None:
    ev = verify_sealed_write_readback(ctx=None, invoke_action=UPDATE, sealed_args=SEALED_UPDATE, result_data={})
    assert ev.verified is False and ev.detail == "no_tool_context"


def test_a_create_is_verified_only_on_the_record_its_response_returned(provider) -> None:
    created = _deal("777", dealname="Acme expansion", amount="5000")
    provider(_Provider({"777": created}))
    ok = verify_sealed_write_readback(ctx=CTX, invoke_action=CREATE, sealed_args=SEALED_CREATE,
                                      result_data={"deal": {"id": "777"}})
    assert ok.verified is True and ok.resource_id == "777" and ok.effect == "created"
    assert {c["field"] for c in ok.compared} == {"dealname", "amount"}
    other = verify_sealed_write_readback(ctx=CTX, invoke_action=CREATE, sealed_args=SEALED_CREATE,
                                         result_data={"deal": {"id": "778"}})
    assert other.verified is False and other.detail == "entity_id_mismatch:write_response"
    absent = verify_sealed_write_readback(ctx=CTX, invoke_action=CREATE, sealed_args=SEALED_CREATE,
                                          result_data={"ok": True})
    assert absent.verified is False and absent.detail == "entity_id_absent_from_write_response"


def test_normal_and_recovered_paths_read_and_compare_the_same_inputs(provider) -> None:
    """The recovered settlement and the normal verification name the same record, read and comparisons."""
    p = provider(_Provider({"9001000": _deal("9001000", amount="16000")}))
    normal = verify_sealed_write_readback(ctx=CTX, invoke_action=UPDATE, sealed_args=SEALED_UPDATE,
                                          result_data={"deal": {"id": "9001000"}})
    normal_reads = list(p.reads)
    p.reads.clear()
    # Recovery: the receipt's sealed original_args (with the A9 source bound), as stale-run recovery passes them.
    receipt_args = {**SEALED_UPDATE, "_approved_measurement_source": {"record_id": "9001000"}}
    recon = outcome_reconciliation.reconcile_uncertain_write(
        ctx=CTX, invoke_action=UPDATE,
        args={k: v for k, v in receipt_args.items() if k != "_approved_measurement_source"},
        confirm_sealed_values=True,
    )
    recovered = _sealed_readback_evidence(recon, UPDATE)
    assert recovered["matched"] is True and normal.verified is True
    assert p.reads == normal_reads
    assert recovered["record_id"] == normal.resource_id
    assert recovered["read_action"] == normal.read_action
    assert recovered["compared"] == [dict(c) for c in normal.compared]


def _step_context(sealed: bool) -> Any:
    from app.services.gate_write_seal import GATE_SEALS_KEY
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    seals = [{"node_id": "fix-deal", "invoke_action": "capability.crm.deal.update",
              "arguments": {"deal_id": "9001000", "properties": {"amount": "16000"}}}] if sealed else []
    return SimpleNamespace(step_id="fix-deal", parameters={APPROVAL_SCOPE_KEY: {GATE_SEALS_KEY: seals}},
                           client=None, org_id="org", settings=None, environment_name="production", run_id=None)


@pytest.mark.parametrize("value", ["16000", "15000"])
def test_the_workflow_step_verifies_the_provider_action_that_ran_not_its_capability(provider, monkeypatch, value) -> None:
    from app.workflows import handlers

    provider(_Provider({"9001000": _deal("9001000", amount=value)}))
    monkeypatch.setattr(handlers, "tool_context_from_step", lambda _c: CTX)
    monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                        lambda **_k: None)
    result = SimpleNamespace(action=UPDATE, data={"deal": {"id": "9001000"}})
    snapshot = {"invoke_action": UPDATE, "outcome_effect": "updated"}
    out = handlers._attach_step_verification(_step_context(True), "capability.crm.deal.update",
                                              dict(SEALED_UPDATE), result, snapshot)
    verified = value == "16000"
    assert out["verification"]["action"] == UPDATE
    assert out["outcome_verified"] is verified
    assert out["outcome_effect"] == ("updated" if verified else "unknown")


def test_an_unsealed_step_keeps_the_existing_verifier(monkeypatch) -> None:
    from app.workflows import handlers

    calls: list[str] = []

    def fake_verify(**kw: Any) -> Any:
        calls.append(kw["invoke_action"])
        from app.services.outcome_verification import VerificationEvidence
        return VerificationEvidence(False, "none", action=kw["invoke_action"])

    monkeypatch.setattr("app.services.outcome_verification.verify_write_now", fake_verify)
    monkeypatch.setattr(handlers, "tool_context_from_step", lambda _c: CTX)
    monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                        lambda **_k: None)
    result = SimpleNamespace(action=UPDATE, data={"deal": {"id": "9001000"}})
    out = handlers._attach_step_verification(_step_context(False), "capability.crm.deal.update",
                                              dict(SEALED_UPDATE), result, {"outcome_effect": "updated"})
    assert calls == ["capability.crm.deal.update"] and out["outcome_effect"] == "updated"
