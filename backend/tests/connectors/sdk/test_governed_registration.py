"""Synthetic SDK package exercising real catalog, discovery and dispatch gates."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from app.connectors.sdk import clear_partner_registry, parse_manifest
from app.connectors.sdk.registry import (
    get_partner_manifest, get_public_partner_executor, list_partner_actions,
    public_partner_readiness, register_partner_connector,
)
from app.connectors.action_catalog.registry import get_vendor_catalog, get_action_spec
from app.services.agent_tool_permissions import required_scopes_for_action
from app.services.connector_execution_matrix import get_matrix_entry
from app.services.tool_registry import get_tool_registry
from app.services.tool_types import (
    NormalizedResult, ToolAuthExpiredError, ToolContext,
    ToolPermissionDeniedError, ToolValidationError,
)
from app.services.write_authority import check_write_authority, write_authority, WriteAuthorityError

VENDOR = "synthetic_sdk"
READ = VENDOR + ".tickets.list"
WRITE = VENDOR + ".tickets.mutate"
ACCOUNT = {"id": "acct-1", "org_id": "org-1", "vendor": VENDOR,
           "environment": "development", "status": "active"}


@pytest.fixture(autouse=True)
def clean():
    clear_partner_registry()
    yield
    clear_partner_registry()


def manifest(vendor=VENDOR, label="List tickets"):
    return parse_manifest({
        "manifestVersion": "1.0", "id": "com.synthetic.sdk", "name": "Synthetic SDK",
        "version": "1.0.0", "vendor": vendor, "auth": {"type": "apiKey"},
        "actions": [
            {"id": "tickets.list", "name": label, "kind": "read",
             "scopes": [vendor + ":tickets:read"], "inputSchema": {
                 "type": "object", "properties": {"limit": {"type": "integer"}}}},
            {"id": "tickets.mutate", "name": "Mutate ticket",
             "scopes": [vendor + ":tickets:write"]},
        ],
    })


def handlers():
    return {
        "tickets.list": Mock(return_value=NormalizedResult(True, READ)),
        "tickets.mutate": Mock(return_value=NormalizedResult(True, WRITE)),
    }


def ctx(**changes):
    return ToolContext(**{
        "settings": SimpleNamespace(write_authority_mode="off"), "client": object(),
        "org_id": "org-1", "actor_id": "operator-1", "environment_name": "development",
        **changes,
    })


def test_catalog_and_discovery_cache_refresh():
    from app.capabilities.registry import get_action
    assert VENDOR not in get_vendor_catalog()
    assert get_matrix_entry(VENDOR, READ) is None
    assert get_action(READ) is None
    before = get_tool_registry()
    m = manifest()
    register_partner_connector(m, handlers(), readiness=Mock(return_value=True))
    m.actions[0].name = "Caller mutation"
    get_partner_manifest(VENDOR).actions[0].name = "Returned mutation"
    assert get_action_spec(READ).name == "List tickets"
    assert get_action(READ).access == "read"
    assert get_action(WRITE).requires_approval
    assert get_matrix_entry(VENDOR, WRITE).requires_approval
    assert get_matrix_entry(VENDOR, READ).chat_executable
    assert required_scopes_for_action(READ) == [VENDOR + ":tickets:read"]
    registry = get_tool_registry()
    assert registry is not before
    tool = registry.get_spec(VENDOR + "_tickets_list")
    assert tool.invoke_action == READ
    assert tool.parameters["properties"]["limit"]["type"] == "integer"
    with patch("app.services.tool_registry.get_settings", return_value=SimpleNamespace()):
        assert any(t["function"]["name"] == tool.name for t in registry.get_tools_for_agent(
            [tool.name], [VENDOR]))
        assert not any(t["function"]["name"] == tool.name for t in registry.get_tools_for_agent(
            [tool.name], []))
    clear_partner_registry()
    assert get_action(READ) is None
    assert get_tool_registry().get_spec(tool.name) is None
    register_partner_connector(manifest(label="Renamed"), handlers(), readiness=Mock(return_value=True))
    assert get_action(READ).name == "Renamed"
    assert get_tool_registry().get_spec(tool.name).description.startswith("Renamed")


def test_invalid_package_is_atomic():
    before = list_partner_actions()
    with pytest.raises(ValueError):
        register_partner_connector(manifest(), {"tickets.list": handlers()["tickets.list"]})
    with pytest.raises(ValueError):
        register_partner_connector(manifest(), {**handlers(), "undeclared": Mock()})
    with pytest.raises(ValueError):
        register_partner_connector(manifest("hubspot"), handlers())
    with pytest.raises(ValueError):
        register_partner_connector(manifest("assistant"), handlers())
    invalid = manifest()
    invalid.actions[1].scopes = ["foreign:tickets:write"]
    with pytest.raises(ValueError):
        register_partner_connector(invalid, handlers())
    invalid = manifest()
    invalid.actions[1].scopes = [VENDOR + ":tickets:read"]
    with pytest.raises(ValueError):
        register_partner_connector(invalid, handlers())
    assert list_partner_actions() == before
    assert VENDOR not in get_vendor_catalog()
    assert get_action_spec(READ) is None


def test_missing_readiness_blocks_discovery_and_execution():
    register_partner_connector(manifest(), handlers())
    assert get_action_spec(READ) is not None
    entry = get_matrix_entry(VENDOR, READ)
    assert not entry.chat_executable
    assert entry.implementation_status == "blocked_missing_credentials"
    assert get_tool_registry().get_spec(VENDOR + "_tickets_list") is None
    assert not public_partner_readiness(None, "org-1", ACCOUNT, None,
        environment_name="development", force_live=False, action_key=READ)["available"]
    with pytest.raises(ToolAuthExpiredError):
        get_public_partner_executor(READ)(ctx(), {})


def test_readiness_checks_each_action_and_exact_tenant():
    from app.connectors.connector_availability_service import evaluate_connector_availability
    ready = Mock(side_effect=lambda *a, **kw: kw["action_key"] == READ)
    register_partner_connector(manifest(), handlers(), readiness=ready)
    assert evaluate_connector_availability(object(), "org-1", ACCOUNT, SimpleNamespace(),
        environment_name="development", action_key=READ)["execution_available"]
    assert not evaluate_connector_availability(object(), "org-1", ACCOUNT, SimpleNamespace(),
        environment_name="development", action_key=WRITE)["execution_available"]
    assert not evaluate_connector_availability(object(), "org-1", ACCOUNT, SimpleNamespace(),
        environment_name="development")["execution_available"]
    ready.reset_mock()
    assert not public_partner_readiness(None, "other", ACCOUNT, None,
        environment_name="development", force_live=False, action_key=READ)["available"]
    assert not public_partner_readiness(None, "org-1", ACCOUNT, None,
        environment_name="production", force_live=False, action_key=READ)["available"]
    ready.assert_not_called()
    ready.side_effect = None
    ready.return_value = 1
    assert not public_partner_readiness(None, "org-1", ACCOUNT, None,
        environment_name="development", force_live=False, action_key=READ)["available"]


def test_exact_account_and_agent_scope_before_dispatch():
    hs = handlers()
    ready = Mock(return_value=True)
    register_partner_connector(manifest(), hs, readiness=ready)
    execute = get_public_partner_executor(READ)
    bound = ctx(connector_id="acct-1", agent_id="11111111-1111-4111-8111-111111111111")
    with patch("app.connectors.repository.get_connector", return_value=ACCOUNT), \
         patch("app.connectors.rate_limit.enforce_rate_limit") as rate, \
         patch("app.services.agent_tool_permissions.list_agent_tool_permissions") as perms:
        perms.return_value = [{"connector_id": "acct-2", "scopes": [VENDOR + ":tickets:read"]}]
        with pytest.raises(ToolPermissionDeniedError):
            execute(bound, {})
        with pytest.raises(ToolPermissionDeniedError):
            execute(bound, {"connector_id": "acct-2"})
        ready.assert_not_called()
        hs["tickets.list"].assert_not_called()
        perms.return_value = [{"connector_id": "acct-1", "scopes": [VENDOR + ":tickets:read"]}]
        assert execute(bound, {}).connector_id == "acct-1"
        ready.assert_called_once()
        assert ready.call_args.kwargs["force_live"] is True
        assert hs["tickets.list"].call_args.args[0].connector_id == "acct-1"
        rate.assert_called_once()
        hs["tickets.list"].return_value = NormalizedResult(True, READ, connector_id="acct-2")
        with pytest.raises(ToolValidationError):
            execute(bound, {})
        clear_partner_registry()
        register_partner_connector(manifest(), handlers(), readiness=ready)
        with pytest.raises(ToolAuthExpiredError):
            execute(bound, {})


def test_partner_write_requires_explicit_approval_even_when_mode_off():
    hs = handlers()
    register_partner_connector(manifest(), hs, readiness=Mock(return_value=True))
    execute = get_public_partner_executor(WRITE)
    for settings in [SimpleNamespace(write_authority_mode="off"),
                     SimpleNamespace(write_authority_mode="shadow")]:
        with pytest.raises(WriteAuthorityError):
            check_write_authority(WRITE, settings=settings)
        with write_authority("policy", "auto"):
            with pytest.raises(WriteAuthorityError):
                check_write_authority(WRITE, settings=settings)
    with pytest.raises(ToolPermissionDeniedError):
        execute(ctx(connector_id="acct-1"), {})
    hs["tickets.mutate"].assert_not_called()
    with write_authority("human", "approval-1"), \
         patch("app.connectors.repository.get_connector", return_value=ACCOUNT), \
         patch("app.connectors.rate_limit.enforce_rate_limit"):
        assert check_write_authority(WRITE).ref == "approval-1"
        assert execute(ctx(connector_id="acct-1"), {}).success


def test_legacy_registration_does_not_replace_native_scopes():
    from app.services.agent_tool_permissions import ACTION_REQUIRED_SCOPES
    native = "hubspot.contacts.search"
    original = list(ACTION_REQUIRED_SCOPES[native])
    legacy = parse_manifest({
        "manifestVersion": "1.0", "id": "com.native.legacy", "name": "Legacy",
        "version": "1", "vendor": "hubspot", "auth": {"type": "apiKey"},
        "actions": [{"id": "contacts.search", "name": "Legacy",
                     "scopes": ["wrong:scope"]}],
    })
    register_partner_connector(legacy, {"contacts.search": Mock()}, internal_legacy=True)
    assert get_public_partner_executor(native) is None
    assert ACTION_REQUIRED_SCOPES[native] == original
    clear_partner_registry()
    assert ACTION_REQUIRED_SCOPES[native] == original


def test_planner_binding_requires_trusted_bootstrap_and_clears_with_package(tmp_path):
    import json

    from app.capability_ontology.registry import CAPABILITY_REGISTRY, capability_actions
    from app.connectors.sdk.loader import load_partner_package

    key = "support.ticket.list"
    builtin = CAPABILITY_REGISTRY[key]
    original = capability_actions(key)
    package = tmp_path / "manifest.json"
    # Untrusted manifest metadata cannot opt a connector into planner slots.
    package.write_text(json.dumps({**manifest().model_dump(by_alias=True),
                                   "plannerBindings": {key: "tickets.list"}}))
    load_partner_package(tmp_path, handlers(), readiness=lambda *_: True)
    assert capability_actions(key) == original
    clear_partner_registry()
    declaration = {key: "tickets.list"}
    load_partner_package(tmp_path, handlers(), readiness=lambda *_: True, planner_bindings=declaration)
    declaration[key] = "tickets.mutate"
    assert capability_actions(key) == (*original, READ)
    assert CAPABILITY_REGISTRY[key] is builtin
    clear_partner_registry()
    assert capability_actions(key) == original


@pytest.mark.parametrize("capability,action", [
    ("unregistered.capability", "tickets.list"),
    ("support.ticket.list", "freshservice.tickets.list"),
    ("support.ticket.list", "tickets.mutate"),
    ("support.ticket.update", "tickets.list"),
    ("support.ticket.update", "tickets.mutate"),
    ("crm.contact.search", "tickets.list"),
])
def test_ineligible_planner_binding_publishes_nothing(capability, action):
    from app.capability_ontology.registry import capability_actions

    before = capability_actions(capability)
    with pytest.raises(ValueError, match="planner"):
        register_partner_connector(manifest(), handlers(), readiness=lambda *_: True,
                                   measurement_identity=lambda *_: "fixture",
                                   planner_bindings={capability: action})
    assert capability_actions(capability) == before
    assert VENDOR not in get_vendor_catalog() and get_partner_manifest(VENDOR) is None
    assert READ not in list_partner_actions() and WRITE not in list_partner_actions()


def test_legacy_or_unready_package_cannot_bind_planner():
    for options in ({}, {"internal_legacy": True}):
        with pytest.raises(ValueError, match="planner"):
            register_partner_connector(manifest(), handlers(), planner_bindings={
                "support.ticket.list": "tickets.list"}, **options)
        assert get_partner_manifest(VENDOR) is None


def test_sdk_gate_seal_tracks_only_current_binding_and_original_arguments():
    from app.services.gate_write_seal import GATE_SEALS_KEY, _fingerprint, matching_gate_seal
    from tests.connectors.sdk import test_partner_outcome_verification as proof

    key = "support.ticket.update"
    action = "capability." + key
    arguments = {**proof.ARGS, "connector_id": "source"}
    seal = {"node_id": "apply", "invoke_action": action, "arguments": arguments,
            "fingerprint": _fingerprint(action, arguments)}
    scope = {GATE_SEALS_KEY: [seal]}

    def match(**changes):
        params = {**arguments, "_capability_resolved_from": key, **changes}
        return matching_gate_seal(scope, proof.WRITE, params, "apply")

    assert match() is None
    package = proof.manifest()
    register_partner_connector(package, proof.handler_map(), readiness=lambda *_: True,
                               measurement_identity=lambda *_: "account",
                               planner_bindings={key: "records.change"})
    assert match() == seal
    assert match(status="different") is None
    assert match(record="43") is None
    assert match(connector_id="other") is None
    assert match(_capability_resolved_from=key.upper()) is None
    clear_partner_registry()
    assert match() is None
    register_partner_connector(package, proof.handler_map(), readiness=lambda *_: True,
                               measurement_identity=lambda *_: "account")
    assert match() is None
