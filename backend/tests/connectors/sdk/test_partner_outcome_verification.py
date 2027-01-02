"""SDK proof must be an independent, account-bound postcondition, never an ack."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from app.connectors.sdk import clear_partner_registry, parse_manifest
from app.connectors.sdk.registry import get_public_partner_executor, register_partner_connector
from app.services.outcome_verification import (
    is_write_action, verify_sealed_write_readback, verify_write_now,
)
from app.services.outcome_reconciliation import reconcile_uncertain_write
from app.services.tool_types import NormalizedResult, ToolContext
from app.services.write_success_verification import resolve_success_verification

VENDOR = "proof_sdk"
WRITE = VENDOR + ".records.change"
READ = VENDOR + ".records.get"
ARGS = {"record": "42", "status": "resolved", "priority": 2}
ACCOUNT = {"id": "acct-1", "org_id": "org-1", "vendor": VENDOR,
           "environment": "development", "status": "active"}


@pytest.fixture(autouse=True)
def clean():
    clear_partner_registry()
    yield
    clear_partner_registry()


def manifest(*, with_proof=True):
    proof = {
        "readAction": "records.get", "recordIdParam": "record", "readIdParam": "key",
        "recordPath": "ticket", "recordIdField": "id",
        "fields": {"status": "state", "priority": "priority"},
    }
    return parse_manifest({
        "manifestVersion": "1.0", "id": "com.proof.sdk", "name": "Proof SDK",
        "version": "1", "vendor": VENDOR, "auth": {"type": "apiKey"},
        "actions": [
            {"id": "records.get", "name": "Get", "kind": "read",
             "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}},
                             "required": ["key"], "additionalProperties": False}},
            {"id": "records.change", "name": "Change", "kind": "write",
             "inputSchema": {"type": "object", "properties": {"record": {"type": "string"},
                             "status": {"type": "string"}, "priority": {"type": "integer"}},
                             "required": ["record", "status"], "additionalProperties": False},
             **({"writeVerification": proof} if with_proof else {})},
            {"id": "records.send", "name": "Send", "kind": "write"},
        ],
    })


def handler_map():
    return {"records.get": Mock(), "records.change": Mock(), "records.send": Mock()}


def ctx(**changes):
    return ToolContext(**{"settings": SimpleNamespace(), "client": object(),
        "org_id": "org-1", "actor_id": "user-1", "environment_name": "development",
        "connector_id": "acct-1", **changes})


def observed(*, connector="acct-1", record="42", state="resolved", priority=2):
    return NormalizedResult(True, READ, {"ticket": {"id": record, "state": state,
                            "priority": priority}}, connector_id=connector)


def test_cached_pre_registration_classification_and_no_inferred_proof():
    assert not is_write_action(WRITE)
    register_partner_connector(manifest(with_proof=False), handler_map(), readiness=Mock(return_value=True))
    assert is_write_action(WRITE)
    assert resolve_success_verification(WRITE).mode == "accepted_async"
    with patch("app.services.sealed_read_execution.invoke_compiled_read") as read:
        evidence = verify_write_now(invoke_action=WRITE, result_data={"id": "42", "verified": True},
                                    request_params=ARGS, ctx=ctx())
        assert not evidence.verified
        # A send-shaped action also cannot use the generic provider receipt shortcut.
        assert not verify_write_now(invoke_action=VENDOR + ".records.send",
            result_data={"message_id": "fake"}, request_params={}, ctx=ctx()).verified
        assert reconcile_uncertain_write(ctx=ctx(), invoke_action=WRITE, args=ARGS).state == "unknown"
        read.assert_not_called()
    clear_partner_registry()
    assert not is_write_action(WRITE)


def test_proof_declaration_rejected_atomically_when_incomplete_or_mutating_read():
    invalid = manifest()
    invalid.actions[1].write_verification.fields.pop("priority")
    with pytest.raises(ValueError):
        register_partner_connector(invalid, handler_map())
    invalid = manifest()
    invalid.actions[1].write_verification.read_action = "records.send"
    with pytest.raises(ValueError):
        register_partner_connector(invalid, handler_map())
    assert get_public_partner_executor(WRITE) is None


def test_same_contract_normal_sealed_and_recovery_actual_guarded_read():
    hs = handler_map()
    hs["records.get"].return_value = observed()
    ready = Mock(return_value=True)
    register_partner_connector(manifest(), hs, readiness=ready)
    assert resolve_success_verification(WRITE).mode == "follow_up_field_assert"
    # Stub only the outer compiled-read boundary; dispatch through real SDK
    # executor, which rechecks tenant, scope, readiness and result identity.
    def compiled(bound, action, args):
        return get_public_partner_executor(action)(bound, args)
    with patch("app.services.sealed_read_execution.invoke_compiled_read", side_effect=compiled), \
         patch("app.connectors.repository.get_connector", return_value=ACCOUNT), \
         patch("app.connectors.rate_limit.enforce_rate_limit"):
        normal = verify_write_now(invoke_action=WRITE, result_data={}, request_params=ARGS, ctx=ctx())
        sealed = verify_sealed_write_readback(ctx=ctx(), invoke_action=WRITE, sealed_args=ARGS, result_data={})
        recovery = reconcile_uncertain_write(ctx=ctx(), invoke_action=WRITE, args=ARGS, confirm_sealed_values=True)
        assert normal.verified and sealed.verified and recovery.state == "applied"
        assert len(normal.compared) == 2 and all(c["match"] for c in normal.compared)
        assert hs["records.get"].call_count == 3
        for call in hs["records.get"].call_args_list:
            assert call.args[0].connector_id == "acct-1"
            assert call.args[1] == {"key": "42", "connector_id": "acct-1"}
        assert all(call.kwargs["force_live"] for call in ready.call_args_list)
        hs["records.change"].assert_not_called()


def test_mismatch_missing_extra_wrong_account_and_wrong_record_never_prove():
    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True))
    with patch("app.services.sealed_read_execution.invoke_compiled_read") as read:
        read.return_value = observed(priority="2")
        evidence = verify_write_now(invoke_action=WRITE, result_data={}, request_params=ARGS, ctx=ctx())
        assert not evidence.verified and evidence.detail == "field_value_mismatch"
        assert reconcile_uncertain_write(ctx=ctx(), invoke_action=WRITE, args=ARGS).state == "unknown"
        read.return_value = observed(connector="other")
        assert not verify_write_now(invoke_action=WRITE, result_data={}, request_params=ARGS, ctx=ctx()).verified
        read.return_value = observed(record="43")
        assert not verify_write_now(invoke_action=WRITE, result_data={}, request_params=ARGS, ctx=ctx()).verified
        read.return_value = NormalizedResult(True, READ,
            {"ticket": {"id": "42", "state": "resolved"}, "other": {"priority": 2}},
            connector_id="acct-1")
        assert not verify_write_now(invoke_action=WRITE, result_data={}, request_params=ARGS, ctx=ctx()).verified
        read.reset_mock()
        for args, bound in [({**ARGS, "extra": "unsafe"}, ctx()), (ARGS, ctx(connector_id=None)),
                            ({**ARGS, "connector_id": "other"}, ctx())]:
            assert not verify_write_now(invoke_action=WRITE, result_data={}, request_params=args, ctx=bound).verified
        assert not verify_write_now(invoke_action=WRITE, result_data={"ticket": {"id": "43"}},
                                    request_params=ARGS, ctx=ctx()).verified
        read.assert_not_called()


def test_async_verifier_uses_same_contract():
    from app.services.write_success_verification import schedule_write_success_verification
    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True))
    with patch("app.services.sealed_read_execution.invoke_compiled_read", return_value=observed()), \
         patch("app.services.write_success_verification._dispatch_background", side_effect=lambda work, name: work()), \
         patch("app.workflows.repository.merge_run_parameters") as merge, \
         patch("app.services.write_success_verification._finalize_verified_write_run") as finalize:
        bound = ctx()
        schedule_write_success_verification(client=bound.client, org_id=bound.org_id, run_id="run-1",
            invoke_action=WRITE, result_data={}, settings=bound.settings, ctx=bound, request_params=ARGS,
            environment_name="development")
        assert merge.call_args.args[2]["field_assert_verify"]["verified"] is True
        evidence = finalize.call_args.kwargs["verification"]
        assert evidence["verified"] is True and len(evidence["compared"]) == 2


def test_play_bridge_classifies_sdk_actions_not_suffixes():
    from app.services.execution_outcome import _play_writes
    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True))
    event = SimpleNamespace(metadata={"connector_output_refs": [
        {"success": True, "invoke_action": WRITE}, {"success": True, "invoke_action": READ},
        {"success": False, "invoke_action": WRITE},
    ]}, verified_output=None)
    assert [row["action"] for row in _play_writes(event)] == [WRITE]
    event.metadata = {"invoke_action": READ}
    assert _play_writes(event) == []


def test_result_account_binding_does_not_fallback_to_an_entity_id():
    from app.connectors.sdk.verification import bind_partner_verification_context
    register_partner_connector(manifest(), handler_map())
    assert bind_partner_verification_context(ctx(connector_id=None), WRITE, "acct-1").connector_id == "acct-1"
    assert bind_partner_verification_context(ctx(), WRITE, "other") is None
    assert bind_partner_verification_context(ctx(), WRITE, None) is None


@pytest.mark.parametrize("org, environment", [("other-org", "development"), ("org-1", "production")])
def test_workflow_sdk_proof_refuses_mismatched_authoritative_scope(org, environment):
    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True))
    with patch("app.services.sealed_read_execution.invoke_compiled_read") as read:
        evidence = verify_write_now(invoke_action=WRITE, result_data={}, request_params=ARGS,
                                    ctx=ctx(), org_id=org, environment_name=environment)
        assert not evidence.verified
        assert evidence.detail == "sdk_verification_scope_mismatch"
        read.assert_not_called()


def test_sdk_proof_internal_failure_stays_inconclusive_on_all_paths():
    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True))
    with patch("app.connectors.sdk.verification.get_public_partner_verification",
               side_effect=RuntimeError("registry temporarily unavailable")), \
         patch("app.services.sealed_read_execution.invoke_compiled_read") as read:
        normal = verify_write_now(invoke_action=WRITE, result_data={}, request_params=ARGS, ctx=ctx())
        sealed = verify_sealed_write_readback(ctx=ctx(), invoke_action=WRITE, sealed_args=ARGS, result_data={})
        recovered = reconcile_uncertain_write(ctx=ctx(), invoke_action=WRITE, args=ARGS)
        assert not normal.verified and not sealed.verified
        assert normal.detail == sealed.detail == "sdk_verification_unavailable"
        assert recovered.state == "unknown" and recovered.evidence["verified"] is False
        assert recovered.evidence.get("authoritative_absence") is not True
        read.assert_not_called()


def test_new_connector_definition_resolves_existing_capabilities_without_engine_change(monkeypatch):
    """AUTO-3 extension regression: only manifest and ontology data are added.

    Provider SDK registration uses real product code. No planner/controller,
    registry resolver, write classifier or verification function is patched.
    This covers definition admission/resolution; the signed-in objective
    and scoped receipt/recovery path must be qualified separately.
    """
    from dataclasses import replace
    from app.capability_ontology.registry import CAPABILITY_REGISTRY, VendorCapabilityBinding
    from app.capability_ontology.resolver import resolve_capability
    from app.connectors.sdk.registry import get_public_partner_action

    cap_read, cap_write = "support.ticket.read", "support.ticket.update"
    for capability, action, kind in ((cap_read, READ, "read"), (cap_write, WRITE, "write")):
        definition = CAPABILITY_REGISTRY[capability]
        monkeypatch.setitem(CAPABILITY_REGISTRY, capability, replace(
            definition, bindings=(*definition.bindings, VendorCapabilityBinding(
                VENDOR, action, "Synthetic SDK ticket", kind=kind))))
        assert not resolve_capability(capability, connected_integrations=[VENDOR]).ok

    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True))
    for capability, action in ((cap_read, READ), (cap_write, WRITE)):
        disconnected = resolve_capability(capability, connected_integrations=[])
        assert not disconnected.ok
        connected = resolve_capability(capability, connected_integrations=[VENDOR])
        assert connected.ok and connected.resolved_action == action and connected.resolved_vendor == VENDOR
        assert resolve_capability(capability, connected_integrations=["freshservice"]).ok
        both = resolve_capability(capability, connected_integrations=["freshservice", VENDOR])
        assert both.ambiguous and not both.ok
        preferred = resolve_capability(capability, connected_integrations=["freshservice", VENDOR],
                                       args={"preferred_vendor": VENDOR})
        assert preferred.ok and preferred.resolved_action == action
    assert get_public_partner_action(WRITE).requires_approval
    assert not get_public_partner_action(READ).requires_approval
    assert is_write_action(WRITE) and not is_write_action(READ)
    assert resolve_success_verification(WRITE).mode == "follow_up_field_assert"

    clear_partner_registry()
    assert not resolve_capability(cap_read, connected_integrations=[VENDOR]).ok
    assert not resolve_capability(cap_write, connected_integrations=[VENDOR]).ok
    assert resolve_capability(cap_write, connected_integrations=["freshservice"]).ok


def test_partner_measurement_identity_is_definition_owned_and_scoped():
    """Extension account identity is supplied by trusted package code, not model args."""
    from app.connectors.sdk.registry import public_partner_measurement_identity

    row = {**ACCOUNT, "type": VENDOR, "config": {"account": "untrusted-input"}}
    client = object()
    identity = Mock(return_value="authenticated-account")
    with pytest.raises(ValueError):
        register_partner_connector(manifest(), handler_map(), measurement_identity=identity)
    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True),
                               measurement_identity=identity)
    assert public_partner_measurement_identity(client, "org-1", row) == "authenticated-account"
    identity.assert_called_once_with(client, "org-1", row)
    for bad in ({**row, "org_id": "other"}, {**row, "type": "hubspot"},
                {**row, "status": "revoked"}, {**row, "environment": ""}):
        assert public_partner_measurement_identity(client, "org-1", bad) is None
    assert identity.call_count == 1
    for bad in (None, True, "UPPER", "leading-space ", "a" * 129):
        identity.return_value = bad
        assert public_partner_measurement_identity(client, "org-1", row) is None
    identity.side_effect = RuntimeError("credential provenance unavailable")
    assert public_partner_measurement_identity(client, "org-1", row) is None
    clear_partner_registry()
    assert public_partner_measurement_identity(client, "org-1", row) is None


def test_sdk_definition_supplies_governed_receipt_source_and_independent_read():
    """Use the existing account, recipe, receipt and measurement path.

    This numeric-id extension fixture deliberately leaves the established
    database receipt source format unchanged. It is not a full Objective run.
    """
    from app.services.approved_measurement_source import approved_write_source, READ_EXPECTED_SOURCE
    from app.services.play_outcome_measurement import tool_reader

    row = {**ACCOUNT, "type": VENDOR}
    client = Mock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [row]
    identity = Mock(return_value="authenticated-account")
    expected = {"connector_id": "acct-1", "environment": "development",
                "account": "authenticated-account", "record_id": "42"}
    hs = handler_map()
    # Provider fixture supplies the account actually observed by its read.
    def provider_read(bound, params):
        assert bound.expected_measurement_source is None
        result = observed()
        result.measurement_source = expected.copy()
        return result
    hs["records.get"] = Mock(side_effect=provider_read)
    register_partner_connector(manifest(), hs, readiness=Mock(return_value=True),
                               measurement_identity=identity)
    recipe = SimpleNamespace(
        key="proof-sdk-update", source_system=VENDOR, record_type="ticket",
        match_actions=[WRITE], read_action=READ, record_id_param="key",
        record_id_fields=["record"], read_params={}, baseline_read=False, read_as_evidence=False, record_from_evidence=False, record_tokens={},
    )
    def source(args=ARGS, environment="development"):
        return approved_write_source(client, "org-1", environment=environment,
                                     connector_id="acct-1", action=WRITE, arguments=args)

    def compiled(bound, action, args):
        return get_public_partner_executor(action)(bound, args)
    with patch("app.outcome_packs.registry.verification_recipes", return_value=[(None, recipe)]), \
         patch("app.connectors.repository.get_connector", return_value=row), \
         patch("app.connectors.rate_limit.enforce_rate_limit"), \
         patch("app.services.sealed_read_execution.invoke_compiled_read", side_effect=compiled):
        assert source() == expected
        assert source({"status": "resolved"}) is None
        assert source(environment="production") is None
        recipe.record_id_param = "wrong_key"
        assert source() is None
        recipe.record_id_param = "key"
        reader = tool_reader(client, "org-1", settings=SimpleNamespace(), environment_name="development",
                             connector_id="acct-1")
        assert reader(recipe, "42", {READ_EXPECTED_SOURCE: expected})["measurement_source"] == expected
        # Relinking the same connector to a different authenticated account,
        # absent proof and provider record mismatches earn no credit.
        identity.return_value = "different-account"
        assert reader(recipe, "42", {READ_EXPECTED_SOURCE: expected})["current"] is None
        identity.return_value = "authenticated-account"
        hs["records.get"].side_effect = None
        hs["records.get"].return_value = observed()
        assert reader(recipe, "42", {READ_EXPECTED_SOURCE: expected})["current"] is None
        bad = observed(record="43")
        bad.measurement_source = {**expected, "record_id": "43"}
        hs["records.get"].return_value = bad
        assert reader(recipe, "42", {READ_EXPECTED_SOURCE: expected})["current"] is None
        identity.return_value = None
        assert source() is None
        hs["records.change"].assert_not_called()


def test_sdk_manifest_record_argument_survives_canonical_workflow_outcome_bridge(monkeypatch):
    """Non-suffix SDK ID and nonstandard write verb travel through the actual step snapshot."""
    from app.services.connector_outcome_effects import classify_write_effect, is_mutating_action
    from app.services.connector_output_refs import collect_connector_output_refs, enrich_invoke_tool_snapshot
    from app.services.execution_outcome import _play_writes
    from app.services.play_outcome_measurement import source_record_candidates

    pack = SimpleNamespace(pack_id="sdk-proof")
    recipe = SimpleNamespace(key="sdk-proof-update", match_actions=[WRITE], source_system=VENDOR,
                             record_type="ticket", record_id_fields=["record"], read_as_evidence=False, record_from_evidence=False, record_tokens={})
    monkeypatch.setattr("app.outcome_packs.registry.verification_recipes", lambda: [(pack, recipe)])

    def snapshot(action, args):
        snap = enrich_invoke_tool_snapshot(action=action, data={"accepted": True}, params=args)
        return snap, collect_connector_output_refs([{"status": "completed", "output_snapshot": snap}])[0]

    # No registration: a caller cannot declare arbitrary fields as record IDs.
    _, before = snapshot(WRITE, ARGS)
    assert "record" not in before.get("params_ids", {})
    register_partner_connector(manifest(), handler_map(), readiness=Mock(return_value=True))
    assert is_mutating_action(WRITE) and not is_mutating_action(READ)
    assert classify_write_effect(invoke_action=WRITE, result_data={"outcome_effect": "read"}) == "unknown"
    snap, ref = snapshot(WRITE, {**ARGS, "connector_id": "acct-1", "unrelated": "private"})
    assert snap["outcome_effect"] == "unknown"  # a provider ack is not a verified business result
    assert ref["params_ids"] == {"record": "42", "connector_id": "acct-1"}
    event = SimpleNamespace(metadata={"connector_output_refs": [ref]}, verified_output=None)
    write, = _play_writes(event)
    assert source_record_candidates(write["action"], output=write["output"], params=write["params"]) == [{
        "recipe_key": "sdk-proof-update", "pack_id": "sdk-proof", "system": VENDOR,
        "record_type": "ticket", "record_id": "42",
    }]
    clear_partner_registry()
    _, after = snapshot(WRITE, ARGS)
    assert "record" not in after.get("params_ids", {})


@pytest.mark.parametrize("verb", ["update", "create"])
def test_recipe_cannot_borrow_another_vendors_measurement_account(verb):
    from app.services.approved_measurement_source import approved_create_source, approved_write_source

    bind = approved_create_source if verb == "create" else approved_write_source
    args = {} if verb == "create" else {"deal_id": "42"}
    row = {"id": "acct-1", "type": "hubspot", "environment": "development",
           "org_id": "org-1", "config": {"hub_id": "123456"}}
    recipes = [(None, SimpleNamespace(source_system=v, match_actions=[f"{v}.deals.{verb}"],
                read_action=f"{v}.deals.get", record_id_param="deal_id", record_id_fields=["deal_id"]))
               for v in ("hubspot", "unregistered_fixture")]
    with patch("app.outcome_packs.registry.verification_recipes", return_value=recipes), \
         patch("app.connectors.repository.get_connector", return_value=row):
        def source(vendor):
            return bind(object(), "org-1", environment="development", connector_id="acct-1",
                        action=f"{vendor}.deals.{verb}", arguments=args)

        expected = {"connector_id": "acct-1", "environment": "development", "account": "123456"}
        if verb == "update":
            expected["record_id"] = "42"
        assert source("hubspot") == expected
        assert source("unregistered_fixture") is None
