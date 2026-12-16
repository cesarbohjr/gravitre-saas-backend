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
        self.contexts: list[Any] = []

    def read(self, ctx: Any, action: str, params: dict[str, Any]) -> Any:
        self.reads.append((action, dict(params)))
        self.contexts.append(getattr(ctx, "connector_id", None))
        if not self.readable:
            return SimpleNamespace(success=False, data={"error": "unavailable"})
        if action == "hubspot.deals.get":
            rid = str(params.get("deal_id") or params.get("id") or "")
            record = self.records.get(rid)
            if record is None:
                return SimpleNamespace(success=False, data={"error": "not_found"})
            return SimpleNamespace(success=True, action=action, connector_id=getattr(ctx, "connector_id", None), data={"deal": dict(record)})
        if action == "hubspot.deals.search":
            name = str(params.get("dealname") or params.get("query") or "")
            rows = [r for r in self.records.values() if r.get("properties", {}).get("dealname") == name]
            return SimpleNamespace(success=True, action=action, connector_id=getattr(ctx, "connector_id", None), data={"results": rows})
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


def test_a_readback_with_no_connector_never_verifies(provider) -> None:
    p = provider(_Provider({"9001000": _deal("9001000", amount="16000")}))
    ev = verify_sealed_write_readback(ctx=SimpleNamespace(connector_id=None), invoke_action=UPDATE,
                                      sealed_args=SEALED_UPDATE, result_data={"deal": {"id": "9001000"}})
    assert ev.verified is False and ev.detail == "no_write_connector" and p.reads == []


COMMIT = "2026-12-14T03:00:00+00:00"


def _created(rid: str, created_at: str, **props: str) -> dict[str, Any]:
    return {**_deal(rid, **props), "createdAt": created_at}


def _create(result_data: dict[str, Any], **kw: Any) -> Any:
    return verify_sealed_write_readback(ctx=CTX, invoke_action=CREATE, sealed_args=SEALED_CREATE,
                                        result_data=result_data, created_not_before=kw.get("floor", COMMIT))


def test_a_create_is_verified_only_on_the_record_its_response_returned(provider) -> None:
    provider(_Provider({"777": _created("777", "2026-12-14T03:00:01Z", dealname="Acme expansion", amount="5000")}))
    ok = _create({"deal": {"id": "777"}})
    assert ok.verified is True and ok.resource_id == "777" and ok.effect == "created"
    assert {c["field"] for c in ok.compared} == {"dealname", "amount"}
    other = _create({"deal": {"id": "778"}})
    assert other.verified is False and other.detail == "entity_id_mismatch:write_response"
    absent = _create({"ok": True})
    assert absent.verified is False and absent.detail == "entity_id_absent_from_write_response"


@pytest.mark.parametrize(
    ("records", "floor", "detail"),
    [
        # Two records with the sealed natural key: neither is proven to be this write's.
        ({"777": _created("777", "2026-12-14T03:00:01Z", dealname="Acme expansion", amount="5000"),
          "778": _created("778", "2026-12-14T03:00:02Z", dealname="Acme expansion", amount="5000")},
         COMMIT, "natural_key_not_unique"),
        # A look-alike that already existed before this write's dispatch commit.
        ({"777": _created("777", "2026-12-13T09:00:00Z", dealname="Acme expansion", amount="5000")},
         COMMIT, "record_predates_dispatch"),
        # No provider creation time, or no dispatch commit time to compare it with.
        ({"777": _deal("777", dealname="Acme expansion", amount="5000")}, COMMIT, "creation_time_unreadable"),
        ({"777": _created("777", "2026-12-14T03:00:01Z", dealname="Acme expansion", amount="5000")},
         None, "creation_time_unreadable"),
        # Nothing was created: no record with the sealed natural key.
        ({}, COMMIT, "sealed_readback_unknown:empty_lookup_not_authoritative"),
    ],
)
def test_a_create_found_by_natural_key_must_be_the_one_this_write_made(provider, records, floor, detail) -> None:
    provider(_Provider(records))
    ev = _create({"deal": {"id": "777"}}, floor=floor)
    assert ev.verified is False and detail in ev.detail


UPSERT = "hubspot.deals.upsert"


def test_an_upsert_by_natural_key_settles_on_an_existing_record_but_must_be_unique(provider) -> None:
    """Core 7687239565: the created-at floor is for creates; an idempotent verb keeps only uniqueness."""
    older = _created("777", "2026-12-13T09:00:00Z", dealname="Acme expansion", amount="5000")
    provider(_Provider({"777": older}))
    ok = outcome_reconciliation.reconcile_uncertain_write(ctx=CTX, invoke_action=UPSERT, args=SEALED_CREATE,
                                                          confirm_sealed_values=True, created_not_before=COMMIT)
    assert ok.state == "applied" and ok.resource_id == "777"
    create = outcome_reconciliation.reconcile_uncertain_write(ctx=CTX, invoke_action=CREATE, args=SEALED_CREATE,
                                                              confirm_sealed_values=True, created_not_before=COMMIT)
    assert create.state == "unknown" and create.detail == "record_predates_dispatch"
    provider(_Provider({"777": older, "778": {**older, "id": "778"}}))
    twin = outcome_reconciliation.reconcile_uncertain_write(ctx=CTX, invoke_action=UPSERT, args=SEALED_CREATE,
                                                            confirm_sealed_values=True, created_not_before=COMMIT)
    assert twin.state == "unknown" and twin.detail == "natural_key_not_unique"


class _UnfilteredSearch(_Provider):
    """A search that ignores its filter and returns every record."""

    def read(self, ctx: Any, action: str, params: dict[str, Any]) -> Any:
        if action == "hubspot.deals.search":
            self.reads.append((action, dict(params)))
            return SimpleNamespace(success=True, action=action, connector_id=getattr(ctx, "connector_id", None), data={"results": list(self.records.values())})
        return super().read(ctx, action, params)


def test_an_unfiltered_read_proves_neither_uniqueness_nor_absence(provider) -> None:
    p = provider(_UnfilteredSearch({
        "777": _created("777", "2026-12-14T03:00:01Z", dealname="Acme expansion", amount="5000"),
        "1": _created("1", "2026-12-14T03:00:01Z", dealname="Other", amount="1")}))
    ev = _create({"deal": {"id": "777"}})
    assert ev.verified is False and "lookup_inconclusive" in ev.detail
    assert any(a == "hubspot.deals.search" for a, _ in p.reads)
    p.records.clear()
    empty = _create({"deal": {"id": "777"}})
    assert empty.verified is False and empty.detail == "sealed_readback_unknown:empty_lookup_not_authoritative"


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


# ---- The workflow step (Core 7686041451; #638 7686107925): the read-back runs on the connector the write ran on,
# compares the committed receipt's sealed arguments, and stays closed when that identity is missing or disagrees.

WRITE_CONNECTOR = "c-write"
SOURCE = {"connector_id": WRITE_CONNECTOR, "environment": "production", "account": "40000000", "record_id": "9001000"}


class _Query:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows, self.filters = rows, {}

    def select(self, *_a: Any) -> "_Query":
        return self

    def eq(self, key: str, value: Any) -> "_Query":
        self.filters[key] = value
        return self

    def execute(self) -> Any:
        return SimpleNamespace(data=[r for r in self.rows if all(str(r.get(k)) == str(v) for k, v in self.filters.items())])


class _Ledger:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def table(self, _name: str) -> _Query:
        return _Query(self.rows)


def _receipt(connector: str = WRITE_CONNECTOR, source: dict[str, Any] | None = SOURCE,
             args_connector: str | None = WRITE_CONNECTOR) -> dict[str, Any]:
    args: dict[str, Any] = {"deal_id": "9001000", "properties": {"amount": "16000"},
                            "_capability_resolved_from": "crm.deal.update"}
    if args_connector is not None:
        args["connector_id"] = args_connector
    if source is not None:
        args["_approved_measurement_source"] = dict(source)
    return {"id": "r-1", "org_id": "org", "authority_run_id": "run-1", "invoke_action": UPDATE, "status": "completed",
            "claim_generation": 1, "dispatch_claim_generation": 1, "dispatch_committed_at": "2026-12-14T00:00:00+00:00",
            "connector_id": connector, "original_args": args}


def _step_context(client: Any, *, sealed: bool = True) -> Any:
    from app.services.gate_write_seal import GATE_SEALS_KEY
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
    from app.workflows.registry import StepContext

    seals = [{"node_id": "fix-deal", "invoke_action": "capability.crm.deal.update",
              "arguments": {"deal_id": "9001000", "properties": {"amount": "16000"}}}] if sealed else []
    # A capability Play step: no connector in its config; the connector is resolved at dispatch.
    return StepContext(settings=None, org_id="org", user_id="u", run_id="run-1", environment_name="production",
                       step_id="fix-deal", step_type="invoke_tool", step_index=3, config={},
                       parameters={APPROVAL_SCOPE_KEY: {GATE_SEALS_KEY: seals}}, step_outputs={},
                       client=client, is_dry_run=False)


def _attach(monkeypatch, client: Any, *, connector: str | None = WRITE_CONNECTOR, sealed: bool = True) -> dict[str, Any]:
    from app.workflows import handlers

    monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                        lambda **_k: None)
    result = SimpleNamespace(action=UPDATE, data={"deal": {"id": "9001000"}}, connector_id=connector)
    # The step's own invoke params: deliberately not the sealed values, so only the receipt's can verify.
    params = {"deal_id": "9001000", "properties": {"amount": "99999"}}
    return handlers._attach_step_verification(_step_context(client, sealed=sealed), "capability.crm.deal.update",
                                              params, result, {"invoke_action": UPDATE, "outcome_effect": "updated"})


@pytest.mark.parametrize("value", ["16000", "15000"])
def test_the_step_verifies_the_action_that_ran_on_the_connector_it_ran_on(provider, monkeypatch, value) -> None:
    p = provider(_Provider({"9001000": _deal("9001000", amount=value)}))
    out = _attach(monkeypatch, _Ledger([_receipt()]))
    verified = value == "16000"
    assert out["verification"]["action"] == UPDATE
    assert out["outcome_verified"] is verified
    assert out["outcome_effect"] == ("updated" if verified else "unknown")
    assert p.reads and set(p.contexts) == {WRITE_CONNECTOR}
    assert all(params.get("connector_id") == WRITE_CONNECTOR for _a, params in p.reads)
    if verified:
        assert out["verification"]["compared"] == [{"field": "amount", "sealed": "16000", "observed": "16000", "match": True}]


@pytest.mark.parametrize(
    ("connector", "rows", "detail"),
    [
        (None, [_receipt()], "no_write_connector"),
        (WRITE_CONNECTOR, [], "no_committed_receipt"),
        (WRITE_CONNECTOR, [_receipt(connector="c-other")], "connector_disagrees_with_receipt"),
        (WRITE_CONNECTOR, [_receipt(args_connector="c-other")], "connector_disagrees_with_receipt"),
        (WRITE_CONNECTOR, [_receipt(source={**SOURCE, "connector_id": "c-other"})],
         "connector_disagrees_with_approved_source"),
        (WRITE_CONNECTOR, [_receipt(source={"connector_id": WRITE_CONNECTOR})],
         "connector_disagrees_with_approved_source"),
    ],
)
def test_a_missing_or_disagreeing_write_identity_stays_closed(provider, monkeypatch, connector, rows, detail) -> None:
    p = provider(_Provider({"9001000": _deal("9001000", amount="16000")}))
    out = _attach(monkeypatch, _Ledger(rows), connector=connector)
    assert out["outcome_verified"] is False and out["verification"]["detail"] == detail
    assert out["outcome_effect"] == "unknown" and p.reads == []


def test_the_normal_and_recovered_read_backs_use_the_same_connector_and_inputs(provider, monkeypatch) -> None:
    from app.services.stale_run_recovery import _reconcile_from_recovery_context

    p = provider(_Provider({"9001000": _deal("9001000", amount="16000")}))
    receipt = _receipt()
    out = _attach(monkeypatch, _Ledger([receipt]))
    normal_reads, normal_contexts = list(p.reads), list(p.contexts)
    p.reads.clear()
    p.contexts.clear()
    recon = _reconcile_from_recovery_context({"id": "run-1", "org_id": "org", "environment": "production"},
                                             {"step_type": "invoke_tool"}, receipt, _Ledger([receipt]), None)
    recovered = _sealed_readback_evidence(recon, UPDATE)
    assert out["outcome_verified"] is True and recovered["matched"] is True
    assert p.reads == normal_reads and p.contexts == normal_contexts == [WRITE_CONNECTOR] * len(normal_reads)
    assert recovered["record_id"] == out["verification"]["resource_id"]
    assert recovered["read_action"] == out["verification"]["read_action"]
    assert recovered["compared"] == out["verification"]["compared"]


def test_an_unsealed_step_keeps_the_existing_verifier(monkeypatch) -> None:
    calls: list[str] = []

    def fake_verify(**kw: Any) -> Any:
        calls.append(kw["invoke_action"])
        from app.services.outcome_verification import VerificationEvidence
        return VerificationEvidence(False, "none", action=kw["invoke_action"])

    monkeypatch.setattr("app.services.outcome_verification.verify_write_now", fake_verify)
    out = _attach(monkeypatch, _Ledger([_receipt()]), sealed=False)
    assert calls == ["capability.crm.deal.update"] and out["outcome_effect"] == "updated"


@pytest.mark.parametrize("observed_id, contacts, verified", [
    ("9001000", ["101"], True),
    ("9001000", [], False),
    ("9001000", ["102"], False),
    ("9001000", ["101", "102"], False),
    ("9001001", ["101"], False),
])
def test_create_comparison_requires_its_own_exact_contact_readback(monkeypatch, observed_id, contacts, verified):
    from app.services.outcome_verification import VerificationEvidence, _assert_requested_fields

    reads = []

    def read(_ctx, action, params):
        reads.append((action, params))
        return SimpleNamespace(success=True, action=action, connector_id="c-1", data={
            "deal": _deal("9001000", dealname="Acme expansion", amount="5000"),
            "evidence": {"system": "hubspot", "record_type": "deal", "record_id": observed_id,
                         "associated_contact_ids": contacts},
        })

    monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read)
    proof = _assert_requested_fields(
        VerificationEvidence(True, "entity_get", action=CREATE,
                             read_action="hubspot.deals.get", resource_id="9001000"),
        ctx=CTX, request_params={**SEALED_CREATE, "contact_id": "101"}, require_all=True,
    )
    assert proof.verified is verified
    assert reads == [("hubspot.deals.get", {"deal_id": "9001000", "connector_id": "c-1",
                                            "properties": ["amount", "dealname"], "include_evidence": True})]
    assert next(c for c in proof.compared if c["field"] == "contact_id")["match"] is verified


@pytest.mark.parametrize("search_state", ["one", "duplicate", "absent", "wrong_connector", "truncated"])
def test_contact_bound_create_uses_exact_provider_filters_and_compares_the_record(monkeypatch, search_state):
    calls = []
    deal = _created("777", "2026-12-14T03:00:01Z", dealname="Acme expansion", amount="5000")

    def read(_ctx, action, params):
        calls.append((action, params))
        if action == "hubspot.deals.search":
            assert params["connector_id"] == "c-1"
            assert params["filter_groups"] == [{"filters": [
                {"propertyName": "dealname", "operator": "EQ", "value": "Acme expansion"},
                {"propertyName": "associations.contact", "operator": "EQ", "value": "101"},
            ]}]
            rows = [] if search_state == "absent" else [deal]
            if search_state == "duplicate":
                rows = [deal, {**deal, "id": "778"}]
            return SimpleNamespace(success=True, action=action,
                                   connector_id="wrong" if search_state == "wrong_connector" else "c-1",
                                   data={"results": rows, "total": 4 if search_state == "truncated" else len(rows)})
        assert action == "hubspot.deals.get"
        return SimpleNamespace(success=True, action=action, connector_id="c-1", data={
            "deal": deal, "evidence": {"system": "hubspot", "record_type": "deal", "record_id": "777",
                                       "associated_contact_ids": ["101"]},
        })

    monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read)
    recon = outcome_reconciliation.reconcile_uncertain_write(
        ctx=CTX, invoke_action=CREATE, args={**SEALED_CREATE, "contact_id": "101"},
        confirm_sealed_values=True, created_not_before=COMMIT,
    )
    assert recon.state == ("applied" if search_state == "one" else "unknown")
    assert len(calls) == (2 if search_state == "one" else 1)


@pytest.mark.parametrize("wrong", ["connector", "action", "missing"])
@pytest.mark.parametrize("write", [CREATE, UPDATE])
def test_sealed_readback_rejects_misattributed_provider_response(provider, wrong, write):
    class WrongSource(_Provider):
        def read(self, ctx, action, params):
            result = super().read(ctx, action, params)
            if result.success:
                if wrong == "connector":
                    result.connector_id = "another-account"
                elif wrong == "action":
                    result.action = "hubspot.contacts.get"
                else:
                    del result.connector_id
            return result
    provider(WrongSource({"777": _created("777", "2026-12-14T03:00:01Z", dealname="Acme expansion", amount="5000"),
                          "9001000": _deal("9001000", amount="16000")}))
    result = outcome_reconciliation.reconcile_uncertain_write(
        ctx=CTX, invoke_action=write, args=SEALED_CREATE if write == CREATE else SEALED_UPDATE,
        confirm_sealed_values=True, created_not_before=COMMIT)
    assert result.state == "unknown"
    assert result.evidence.get("verified") is not True
