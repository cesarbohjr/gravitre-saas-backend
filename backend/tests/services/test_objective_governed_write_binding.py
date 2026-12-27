"""D08 / C06: an Objective binds any governed write through its capability contract.

Version 2 of the Objective input binding never names a provider. The catalog input
schema types the arguments, the outcome-pack verification recipe names the record and
the read that re-reads it, and the same Core fences as version 1 apply: admin scope,
plan-step authority, connector revision, approval digest, pre-dispatch re-check.
Version 1 (typed Freshservice ticket, frozen SLA) is unchanged, and the single-write
exemption stays SLA-only.
"""
from __future__ import annotations

import copy
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services import objective_capability_binding as binding
from app.services.objective_write_contract import (
    WriteContractUnavailable,
    record_id,
    resolve_write_contract,
    validate_arguments,
)
from app.services.tool_types import ToolValidationError

ORG = "00000000-0000-0000-0000-0000000000aa"
ENV = "00000000-0000-0000-0000-0000000000e1"
ACTOR = "00000000-0000-0000-0000-0000000000a1"
GOAL = "00000000-0000-0000-0000-0000000000b1"
PLAN = "00000000-0000-0000-0000-0000000000c1"
CONNECTOR = "00000000-0000-0000-0000-0000000000d1"
OTHER = "00000000-0000-0000-0000-0000000000d2"
REVISION = "2026-12-03T00:00:00+00:00"
UPDATE = "freshservice.tickets.update_status"
CREATE = "hubspot.contacts.create"

SCOPE = binding.BindingScope(ORG, "synthetic", ENV, ACTOR, GOAL, PLAN, "play-1")


# --------------------------------------------------------------- capability contract


def test_contract_comes_from_the_catalog_and_the_verification_recipe():
    update = resolve_write_contract(UPDATE)
    assert (update.vendor, update.record_param, update.read_action, update.read_record_param) == (
        "freshservice", "ticket_id", "freshservice.tickets.get", "ticket_id")
    create = resolve_write_contract(CREATE)
    assert (create.vendor, create.record_param, create.read_action) == ("hubspot", None, None)


@pytest.mark.parametrize(("action", "reason"), [
    ("freshservice.tickets.get", "not a governed write"),
    ("nope.x", "not in the catalog"),
    # The hubspot.deals.update contract is action-scoped: no other HubSpot write gains one.
    ("hubspot.deals.update_stage", "no typed input contract"),
    ("hubspot.deals.delete", "no typed input contract"),
    ("hubspot.sequences.enroll", "no typed input contract"),
    ("no-dot", "catalog action"),
    (None, "catalog action"),
])
def test_ineligible_actions_have_no_contract(action, reason):
    with pytest.raises(WriteContractUnavailable, match=reason):
        resolve_write_contract(action)


def test_arguments_are_typed_closed_literal_and_bound_to_the_selected_connector():
    contract = resolve_write_contract(UPDATE)
    ok = validate_arguments(contract, {"ticket_id": 42, "status": 4}, connector_id=CONNECTOR)
    assert ok == {"ticket_id": 42, "status": 4, "connector_id": CONNECTOR}
    assert record_id(contract, ok) == "42"
    for bad in (
        {"ticket_id": 42},                                   # missing required status
        {"status": 4},                                       # missing the record the write changes
        {"ticket_id": 42, "status": [4]},                    # wrong type (schema: string or integer)
        {"ticket_id": 42.5, "status": 4},                    # a float is neither
        {"ticket_id": True, "status": 4},                    # bool is not an integer
        {"ticket_id": 42, "status": 4, "priority": 1},       # closed schema
        {"ticket_id": "$TICKET_ID", "status": 4},            # unresolved placeholder
        {"ticket_id": 42, "status": 4, "connector_id": OTHER},
        {},
        "not-a-dict",
    ):
        with pytest.raises(WriteContractUnavailable):
            validate_arguments(contract, bad, connector_id=CONNECTOR)


NEXT = {"hs_next_step": "Schedule a follow-up"}


def test_deal_update_has_an_objective_only_contract_bound_to_its_deal_reread():
    # NEXUS deals_won preflight: member confirmation v2 refused hubspot.deals.update before any
    # authority check, read, approval or receipt. Founder approved this one action only, and
    # (2026-12-21) only the approved next-step field: no stage change of any kind.
    from app.connectors.action_catalog.registry import get_action_spec
    from app.services.objective_write_contract import OBJECTIVE_WRITE_INPUT_SCHEMAS

    assert set(OBJECTIVE_WRITE_INPUT_SCHEMAS) == {"hubspot.deals.update"}
    assert not get_action_spec("hubspot.deals.update").input_schema  # catalog, assistant and routing unchanged
    contract = resolve_write_contract("hubspot.deals.update")
    assert (contract.vendor, contract.record_param, contract.read_action, contract.read_record_param,
            contract.recipe_key) == ("hubspot", "deal_id", "hubspot.deals.get", "deal_id", "crm-deal-progress")
    ok = validate_arguments(contract, {"deal_id": "9001", "properties": NEXT}, connector_id=CONNECTOR)
    assert ok == {"deal_id": "9001", "properties": NEXT, "connector_id": CONNECTOR}
    assert record_id(contract, ok) == "9001"
    # The resolved contract is a copy: a caller cannot widen the shared schema.
    contract.input_schema["properties"]["owner"] = {"type": "string"}
    contract.input_schema["properties"]["properties"]["properties"]["dealstage"] = {"type": "string"}
    fresh = resolve_write_contract("hubspot.deals.update").input_schema["properties"]
    assert "owner" not in fresh and set(fresh["properties"]["properties"]) == {"hs_next_step"}


@pytest.mark.parametrize("arguments", [
    {"deal_id": "9001"},                                             # nothing to update
    {"deal_id": "9001", "properties": {}},                           # a no-op update earns no receipt
    {"deal_id": "9001", "properties": {"dealstage": "closedwon"}},   # terminal stage
    {"deal_id": "9001", "properties": {"dealstage": "closedlost"}},
    {"deal_id": "9001", "properties": {"dealstage": "qualifiedtobuy"}},  # any stage change
    {"deal_id": "9001", "properties": {**NEXT, "dealstage": "closedwon"}},  # mixed
    {"deal_id": "9001", "properties": {"amount": "50"}},
    {"deal_id": "9001", "properties": {"closedate": "2026-12-21"}},
    {"deal_id": "9001", "properties": {"pipeline": "other"}},
    {"deal_id": "9001", "properties": {"hs_next_step": " "}},        # blank
    {"deal_id": "9001", "properties": {"hs_next_step": 5}},          # not text
    {"deal_id": "9001", "properties": {"hs_next_step": "x" * 2001}},
    {"deal_id": "9001", "properties": {"hs_next_step": "$STEP"}},    # nested placeholder
    {"properties": NEXT},                                            # missing the deal it changes
    {"deal_id": 9001, "properties": NEXT},                           # typed: string id
    {"deal_id": "9001", "properties": "Schedule"},                   # typed: property map
    {"deal_id": "9001", "properties": NEXT, "stage": "x"},           # closed schema
    {"deal_id": "$DEAL_ID", "properties": NEXT},                     # placeholder
    {"deal_id": "9001", "properties": NEXT, "connector_id": OTHER},
], ids=["no-properties", "empty", "won", "lost", "open-stage", "mixed", "amount", "close-date", "pipeline",
        "blank", "non-text", "too-long", "nested-placeholder", "no-deal", "int-deal", "map-type", "closed",
        "placeholder", "other-connector"])
def test_deal_update_accepts_only_the_approved_next_step_field(arguments):
    with pytest.raises(WriteContractUnavailable):
        validate_arguments(resolve_write_contract("hubspot.deals.update"), arguments, connector_id=CONNECTOR)


def test_a_catalog_schema_always_wins_over_the_objective_contract():
    from app.services import objective_write_contract as module

    with patch.dict(module.OBJECTIVE_WRITE_INPUT_SCHEMAS, {UPDATE: {"type": "object", "properties": {}}}):
        assert "ticket_id" in resolve_write_contract(UPDATE).input_schema["properties"]


def test_arguments_have_a_size_cap():
    contract = resolve_write_contract(CREATE)
    with pytest.raises(WriteContractUnavailable, match="too large"):
        validate_arguments(contract, {"email": "a@example.test", "firstname": "x" * 20_000}, connector_id=CONNECTOR)


# --------------------------------------------------------------- binding


def _chain(rows):
    m = MagicMock()
    for name in ("select", "eq", "limit", "order", "in_", "is_"):
        getattr(m, name).return_value = m
    m.execute.return_value = SimpleNamespace(data=rows)
    return m


def _world(*, role="admin", vendor="freshservice", action=UPDATE, status="active", updated=REVISION, auth="managed",
           config=None):
    tables = {
        "organization_members": [{"org_id": ORG, "user_id": ACTOR, "role": role}],
        "environments": [{"id": ENV, "org_id": ORG, "name": "synthetic", "created_at": "2026-12-01T00:00:00+00:00"}],
    }
    client = MagicMock()
    client.table.side_effect = lambda name: _chain(tables.get(name, []))
    objective = {"id": GOAL, "org_id": ORG, "plan": {"id": PLAN, "proposed_steps": [
        {"playKey": "play-1", "capabilityActions": {"w": action}, "capabilityVendors": {"w": action.split(".")[0]}},
    ]}}
    connector = {"id": CONNECTOR, "org_id": ORG, "environment": "synthetic", "vendor": vendor, "status": status,
                 "created_at": "2026-12-02T00:00:00+00:00", "updated_at": updated,
                 "config": config if config is not None else {"auth_provider": auth}}
    patches = [
        patch.object(binding, "load_objective", return_value=objective),
        patch.object(binding, "objective_environment_id", return_value=ENV),
        patch.object(binding, "get_connector", side_effect=lambda *a, **k: dict(connector)),
    ]
    return client, patches, connector


def _read(result):
    return patch("app.services.sealed_read_execution.invoke_compiled_read", side_effect=result)


def _bind(selected, *, world=None, read=None):
    client, patches, _ = world or _world()
    read = read or (lambda ctx, action, params: SimpleNamespace(
        success=True, connector_id=CONNECTOR, data={"ticket": {"id": 42, "subject": "RECORD-CONTENT-SENTINEL"}}))
    with patches[0], patches[1], patches[2], _read(read) as reader:
        out = binding.bind_governed_write_input(client, SimpleNamespace(), scope=SCOPE, selected=selected)
    return out, reader


def test_bind_reads_the_record_through_the_governed_catalog_read():
    out, reader = _bind(binding.GovernedWriteInput(CONNECTOR, UPDATE, {"ticket_id": 42, "status": 4}))
    ctx, action, params = reader.call_args.args
    assert action == "freshservice.tickets.get" and params == {"connector_id": CONNECTOR, "ticket_id": "42"}
    assert (ctx.org_id, ctx.environment_name, ctx.connector_id) == (ORG, "synthetic", CONNECTOR)
    assert out.arguments == {"ticket_id": 42, "status": 4, "connector_id": CONNECTOR}
    assert (out.record_id, out.read_action, out.connector_revision) == ("42", "freshservice.tickets.get", REVISION)
    assert len(out.observed_digest) == 64
    sealed = out.seal()
    assert sealed["version"] == 2 and "RECORD-CONTENT-SENTINEL" not in str(sealed)  # only a digest of the read


def test_bind_a_create_needs_no_record_read():
    world = _world(vendor="hubspot", action=CREATE)
    out, reader = _bind(binding.GovernedWriteInput(CONNECTOR, CREATE, {"email": "a@example.test"}), world=world)
    reader.assert_not_called()
    assert (out.record_id, out.read_action, out.observed_digest) == (None, None, None)


DEAL = "hubspot.deals.update"
MANAGED = {"auth_provider": "managed"}
# The connector row the native HubSpot OAuth callback stores. It stays refused for every governed
# write until grant evidence and the confirmation RPC can prove the same account and authority.
NATIVE = {"auth_type": "oauth", "oauth_provider": "hubspot", "oauth_environment": "synthetic", "hub_id": "23501"}


HUBSPOT_DEFAULT_DEAL_PROPERTIES = ["dealname", "dealstage", "amount", "closedate", "pipeline"]


def _deal(stage="appointmentscheduled", closed="false", won="false", deal_id="9001"):
    # Like HubSpot: only the requested properties come back, and the default set has no closed flags.
    def read(ctx, action, params):
        stored = {"dealname": "Renewal", "dealstage": stage, "hs_is_closed": closed, "hs_is_closed_won": won}
        wanted = params.get("properties") or HUBSPOT_DEFAULT_DEAL_PROPERTIES
        return SimpleNamespace(success=True, connector_id=CONNECTOR, data={"deal": {
            "id": deal_id, "properties": {k: v for k, v in stored.items() if k in wanted}}})
    return read


def _bind_deal(*, config=None, read=None, **world_kw):
    world_kw.setdefault("vendor", "hubspot")
    world = _world(action=DEAL, config=dict(MANAGED) if config is None else config, **world_kw)
    return _bind(binding.GovernedWriteInput(CONNECTOR, DEAL, {"deal_id": "9001", "properties": NEXT}),
                 world=world, read=read or _deal())


def test_bind_a_deal_update_rereads_the_open_deal():
    out, reader = _bind_deal()
    _, action, params = reader.call_args.args
    assert action == "hubspot.deals.get" and params == {"connector_id": CONNECTOR, "deal_id": "9001", "properties": ["dealstage", "hs_is_closed", "hs_is_closed_won"]}
    assert (out.action, out.record_id, out.read_action, out.connector_revision) == (
        DEAL, "9001", "hubspot.deals.get", REVISION)
    assert out.arguments == {"deal_id": "9001", "properties": NEXT, "connector_id": CONNECTOR}
    assert len(out.observed_digest) == 64


@pytest.mark.parametrize(("change", "kw"), [
    ("member", {"role": "member"}),
    ("other-system", {"vendor": "freshservice"}),
    ("inactive", {"status": "disconnected"}),
    ("api-key", {"config": {"auth_provider": "api_key"}}),
    ("closed-won", {"read": _deal("closedwon", "true", "true")}),
    ("closed-lost", {"read": _deal("closedlost", "true")}),
    ("open-unknown", {"read": _deal(closed=None)}),
    ("won-flag", {"read": _deal(won="true")}),
    ("no-deal-id", {"read": _deal(deal_id="")}),
], ids=lambda v: v if isinstance(v, str) else "")
def test_bind_refuses_a_deal_update_outside_its_safeguards(change, kw):
    with pytest.raises(binding.CapabilityBindingRequired):
        _bind_deal(**kw)


@pytest.mark.parametrize("config", [
    NATIVE,
    {**NATIVE, "auth_provider": "oauth"},
    {**NATIVE, "oauth_environment": "production"},
], ids=["native-oauth", "oauth-provider-label", "other-workspace"])
@pytest.mark.parametrize("action", [DEAL, CREATE])
def test_native_oauth_stays_refused_before_any_read(config, action):
    args = {"deal_id": "9001", "properties": NEXT} if action == DEAL else {"email": "a@example.test"}
    world = _world(vendor="hubspot", action=action, config=dict(config))
    with pytest.raises(binding.CapabilityBindingRequired, match="authorized managed connector"):
        _bind(binding.GovernedWriteInput(CONNECTOR, action, args), world=world,
              read=lambda *a: pytest.fail("no record read before connector authority"))


def test_a_connection_change_during_confirmation_withholds_the_binding():
    client, patches, connector = _world(vendor="hubspot", action=DEAL, config=dict(MANAGED))

    def read(ctx, action, params):
        connector["updated_at"] = "2026-12-05T00:00:00+00:00"  # e.g. reconnected to another account
        return _deal()(ctx, action, params)

    with pytest.raises(binding.CapabilityBindingRequired):
        _bind(binding.GovernedWriteInput(CONNECTOR, DEAL, {"deal_id": "9001", "properties": NEXT}),
              world=(client, patches, connector), read=read)


@pytest.mark.parametrize("read", [
    lambda *a: SimpleNamespace(success=False, connector_id=CONNECTOR, data={"x": 1}),
    lambda *a: SimpleNamespace(success=True, connector_id=OTHER, data={"x": 1}),
    lambda *a: SimpleNamespace(success=True, connector_id=CONNECTOR, data={}),
    lambda *a: SimpleNamespace(success=True, connector_id=CONNECTOR, data=None),
], ids=["failed", "other-connector", "empty", "no-data"])
def test_bind_withholds_when_the_record_is_not_confirmed(read):
    with pytest.raises(binding.CapabilityBindingRequired):
        _bind(binding.GovernedWriteInput(CONNECTOR, UPDATE, {"ticket_id": 42, "status": 4}), read=read)


@pytest.mark.parametrize("world_kw", [
    {"role": "member"},
    {"vendor": "hubspot"},          # connector for another system than the action's
    {"status": "disconnected"},
    {"auth": "api_key"},
], ids=["member", "foreign-vendor", "inactive", "unmanaged"])
def test_bind_refuses_outside_core_authority(world_kw):
    with pytest.raises(binding.CapabilityBindingRequired):
        _bind(binding.GovernedWriteInput(CONNECTOR, UPDATE, {"ticket_id": 42, "status": 4}), world=_world(**world_kw))


def test_bind_refuses_a_write_the_plan_step_does_not_propose():
    world = _world(action="freshservice.tickets.update_status")
    world[1][0] = patch.object(binding, "load_objective", return_value={"id": GOAL, "org_id": ORG, "plan": {
        "id": PLAN, "proposed_steps": [{"playKey": "play-1", "capabilityActions": {"w": CREATE},
                                        "capabilityVendors": {"w": "hubspot"}}]}})
    with pytest.raises(binding.CapabilityBindingRequired, match="plan revision proposes"):
        _bind(binding.GovernedWriteInput(CONNECTOR, UPDATE, {"ticket_id": 42, "status": 4}), world=world)


def test_bind_refuses_when_the_connector_changes_during_the_read():
    client, patches, connector = _world()

    def read(*_a):
        connector["updated_at"] = "2026-12-04T00:00:00+00:00"
        return SimpleNamespace(success=True, connector_id=CONNECTOR, data={"ticket": {"id": 42}})

    with pytest.raises(binding.CapabilityBindingRequired, match="changed during verification"):
        _bind(binding.GovernedWriteInput(CONNECTOR, UPDATE, {"ticket_id": 42, "status": 4}),
              world=(client, patches, connector), read=read)


def test_persist_calls_the_v2_rpc_with_a_v2_selection_digest():
    out, _ = _bind(binding.GovernedWriteInput(CONNECTOR, UPDATE, {"ticket_id": 42, "status": 4}))
    client = MagicMock()
    client.rpc.return_value.execute.return_value = SimpleNamespace(data={"status": "prepared", "revisionId": PLAN})
    selected = binding.GovernedWriteInput(CONNECTOR, UPDATE, {"ticket_id": 42, "status": 4})
    result = binding.persist_confirmed_governed_write(client, scope=SCOPE, selected=selected, binding=out)
    name, args = client.rpc.call_args.args
    assert name == "confirm_objective_governed_write_binding" and args["p_binding"]["version"] == 2
    v1_selection = binding.digest_plan_args({"version": 1, "scope": binding.asdict(SCOPE), "selected": {}})
    assert args["p_selection"] != v1_selection and result == {"status": "prepared", "revisionId": PLAN}
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.persist_confirmed_governed_write(
            client, scope=SCOPE, selected=binding.GovernedWriteInput(CONNECTOR, CREATE, {}), binding=out)


# --------------------------------------------------------------- compile (approval candidate)


def _prepared(sealed: dict) -> dict:
    return {"id": PLAN, "org_id": ORG, "goal_id": GOAL, "estimated_impact": {
        "environmentId": ENV, "bindingDispatchable": False, "bindingParentId": sealed["scope"]["revision_id"],
        "capabilityInputBinding": sealed,
    }}


def _sealed_update():
    parent = "00000000-0000-0000-0000-0000000000c0"
    scope = {**binding.asdict(SCOPE), "revision_id": parent}
    return {"version": 2, "action": UPDATE, "connector_id": CONNECTOR, "connector_revision": REVISION,
            "arguments": {"ticket_id": 42, "status": 4, "connector_id": CONNECTOR}, "record_id": "42",
            "read_action": "freshservice.tickets.get", "observed_digest": "a" * 64, "scope": scope}


TEMPLATE = {"steps": [
    {"id": "read", "type": "invoke_tool", "config": {"action": "freshservice.tickets.get",
                                                     "param_sources": {"ticket_id": "$RECORD"}}},
    {"id": "write", "type": "invoke_tool", "config": {"action": UPDATE,
                                                      "param_sources": {"ticket_id": "$RECORD", "status": "$TARGET"}}},
]}


def test_compile_seals_the_confirmed_arguments_and_binds_the_record_read():
    candidate = binding.compile_objective_approval_candidate(
        scope=SCOPE, prepared_plan=_prepared(_sealed_update()), definition=copy.deepcopy(TEMPLATE))
    compiled = candidate["definition"]
    read, write = compiled["steps"]
    assert write["config"]["params"] == {"ticket_id": 42, "status": 4, "connector_id": CONNECTOR}
    assert read["config"]["params"] == {"connector_id": CONNECTOR, "ticket_id": 42}
    assert "param_sources" not in write["config"] and "param_sources" not in read["config"]
    marker = compiled["_core_objective_binding"]
    assert marker["version"] == 2 and marker["recordId"] == "42" and marker["readAction"] == "freshservice.tickets.get"
    assert marker["arguments"] == write["config"]["params"] and marker["scope"] == binding.asdict(SCOPE)
    from app.services.workflow_approval_scope import definition_digest_matches

    assert definition_digest_matches(candidate["approval_scope"], compiled)
    marker["arguments"]["status"] = 5
    assert not definition_digest_matches(candidate["approval_scope"], compiled)


def _mutations():
    def extra_source(d):
        d["steps"][1]["config"]["param_sources"]["priority"] = "$P"

    def literal_source(d):
        d["steps"][1]["config"]["param_sources"]["status"] = 4

    def shared_placeholder(d):
        d["steps"][1]["config"]["param_sources"]["status"] = "$RECORD"

    def preset_params(d):
        d["steps"][1]["config"]["params"] = {"status": 9}

    def foreign_connector(d):
        d["steps"][1]["config"]["connector_id"] = OTHER

    def read_other_record(d):
        d["steps"][0]["config"]["param_sources"] = {"ticket_id": "$TARGET"}

    def other_step_uses_input(d):
        # A read the contract does not bind, consuming a confirmed input.
        d["steps"].append({"id": "history", "type": "invoke_tool", "config": {
            "action": "freshservice.tickets.activities", "param_sources": {"ticket_id": "$RECORD"}}})

    def second_write(d):
        d["steps"].append(copy.deepcopy(d["steps"][1]) | {"id": "write2"})

    return [extra_source, literal_source, shared_placeholder, preset_params, foreign_connector,
            read_other_record, other_step_uses_input, second_write]


@pytest.mark.parametrize("mutate", _mutations(), ids=lambda f: f.__name__)
def test_compile_refuses_a_workflow_it_cannot_bind_exactly(mutate):
    definition = copy.deepcopy(TEMPLATE)
    mutate(definition)
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.compile_objective_approval_candidate(
            scope=SCOPE, prepared_plan=_prepared(_sealed_update()), definition=definition)


@pytest.mark.parametrize("tamper", [
    lambda b: b["arguments"].update(status=[4]),
    lambda b: b["arguments"].update(connector_id=OTHER),
    lambda b: b.update(record_id="43"),
    lambda b: b.update(read_action="freshservice.tickets.activities"),
    lambda b: b.update(observed_digest=None),
    lambda b: b.update(action="hubspot.deals.update"),
    lambda b: b["scope"].update(environment_id=GOAL),
], ids=["type", "connector", "record", "read", "digest", "ineligible", "scope"])
def test_compile_rechecks_the_stored_binding(tamper):
    sealed = _sealed_update()
    tamper(sealed)
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.compile_objective_approval_candidate(
            scope=SCOPE, prepared_plan=_prepared(sealed), definition=copy.deepcopy(TEMPLATE))


def test_compile_a_create_binds_no_read():
    parent = "00000000-0000-0000-0000-0000000000c0"
    sealed = {"version": 2, "action": CREATE, "connector_id": CONNECTOR, "connector_revision": REVISION,
              "arguments": {"email": "a@example.test", "connector_id": CONNECTOR}, "record_id": None,
              "read_action": None, "observed_digest": None, "scope": {**binding.asdict(SCOPE), "revision_id": parent}}
    definition = {"steps": [{"id": "c", "type": "invoke_tool", "config": {
        "action": CREATE, "param_sources": {"email": "$EMAIL"}}}]}
    compiled = binding.compile_objective_approval_candidate(
        scope=SCOPE, prepared_plan=_prepared(sealed), definition=definition)["definition"]
    assert compiled["steps"][0]["config"]["params"] == {"email": "a@example.test", "connector_id": CONNECTOR}
    assert compiled["_core_objective_binding"]["recordId"] is None


# --------------------------------------------------------------- execute and dispatch re-checks


def _marker():
    compiled = binding.compile_objective_approval_candidate(
        scope=SCOPE, prepared_plan=_prepared(_sealed_update()), definition=copy.deepcopy(TEMPLATE))["definition"]
    return compiled["_core_objective_binding"]


def test_execute_recheck_refuses_a_changed_connector_revision():
    client, patches, connector = _world()
    with patches[0], patches[1], patches[2]:
        binding.recheck_prepared_connector(client, SCOPE, _marker())
        connector["updated_at"] = "2026-12-05T00:00:00+00:00"
        with pytest.raises(binding.CapabilityBindingRequired):
            binding.recheck_prepared_connector(client, SCOPE, _marker())


def _verify(params, *, connector_kw=None, read=None, ctx_kw=None):
    connector = {"id": CONNECTOR, "org_id": ORG, "environment": "synthetic", "vendor": "freshservice",
                 "status": "active", "updated_at": REVISION, "config": {"auth_provider": "managed"},
                 **(connector_kw or {})}
    ctx = SimpleNamespace(client=MagicMock(), org_id=ORG, environment_name="synthetic", **(ctx_kw or {}))
    read = read or (lambda *a: SimpleNamespace(success=True, connector_id=CONNECTOR, data={"ticket": {"id": 42}}))
    with patch.object(binding, "get_connector", return_value=connector), _read(read) as reader:
        binding.verify_governed_write_before_dispatch(ctx, params, _marker())
    return reader


SENT = {"ticket_id": 42, "status": 4, "connector_id": CONNECTOR}


def test_dispatch_verify_passes_for_the_sealed_write_and_rereads_the_record():
    reader = _verify(dict(SENT))
    assert reader.call_args.args[1:] == ("freshservice.tickets.get", {"connector_id": CONNECTOR, "ticket_id": "42"})


@pytest.mark.parametrize(("kw", "code"), [
    ({"params": {**SENT, "status": 5}}, "arguments"),
    ({"params": {**SENT, "priority": 1}}, "arguments"),
    ({"params": {**SENT, "connector_id": OTHER}}, "tenant"),
    ({"ctx_kw": {"org_id": "00000000-0000-0000-0000-0000000000ff"}}, "tenant"),
    ({"ctx_kw": {"environment_name": "production"}}, "tenant"),
    ({"connector_kw": {"updated_at": "2026-12-05T00:00:00+00:00"}}, "connector"),
    ({"connector_kw": {"vendor": "hubspot"}}, "connector"),
    ({"connector_kw": {"status": "disconnected"}}, "connector"),
    ({"connector_kw": {"config": {"auth_provider": "api_key"}}}, "connector"),
    ({"read": lambda *a: SimpleNamespace(success=False, connector_id=CONNECTOR, data={})}, "record"),
    ({"read": lambda *a: SimpleNamespace(success=True, connector_id=OTHER, data={"x": 1})}, "record"),
])
def test_dispatch_verify_refuses_before_anything_is_sent(kw, code):
    params = kw.pop("params", dict(SENT))
    if "ctx_kw" in kw:
        kw["ctx_kw"] = {k: v for k, v in kw["ctx_kw"].items()}
    with pytest.raises(ToolValidationError) as exc:
        if "ctx_kw" in kw:
            connector = {"id": CONNECTOR, "org_id": ORG, "environment": "synthetic", "vendor": "freshservice",
                         "status": "active", "updated_at": REVISION, "config": {"auth_provider": "managed"}}
            ctx = SimpleNamespace(client=MagicMock(), **{"org_id": ORG, "environment_name": "synthetic", **kw["ctx_kw"]})
            with patch.object(binding, "get_connector", return_value=connector), _read(lambda *a: None):
                binding.verify_governed_write_before_dispatch(ctx, params, _marker())
        else:
            _verify(params, **kw)
    assert exc.value.code == f"governed_binding_{code}"


def _deal_marker(properties=None):
    args = {"deal_id": "9001", "properties": properties or NEXT, "connector_id": CONNECTOR}
    return {"version": 2, "scope": {"org_id": ORG, "environment_name": "synthetic"}, "action": DEAL,
            "connectorRevision": REVISION, "arguments": args, "recordId": "9001",
            "readAction": "hubspot.deals.get", "observedDigest": "a" * 64}


def _verify_deal(*, params=None, config=None, read=None, marker=None, **connector_kw):
    connector = {"id": CONNECTOR, "org_id": ORG, "environment": "synthetic", "vendor": "hubspot",
                 "status": "active", "updated_at": REVISION, "config": dict(MANAGED) if config is None else config,
                 **connector_kw}
    ctx = SimpleNamespace(client=MagicMock(), org_id=ORG, environment_name="synthetic")
    with patch.object(binding, "get_connector", return_value=connector), _read(read or _deal()) as reader:
        binding.verify_governed_write_before_dispatch(
            ctx, params or {"deal_id": "9001", "properties": NEXT, "connector_id": CONNECTOR},
            marker or _deal_marker())
    return reader


def test_dispatch_verify_passes_a_deal_update_and_rereads_the_open_deal():
    reader = _verify_deal()
    assert reader.call_args.args[1:] == ("hubspot.deals.get", {"connector_id": CONNECTOR, "deal_id": "9001",
                                                               "properties": ["dealstage", "hs_is_closed", "hs_is_closed_won"]})


@pytest.mark.parametrize(("kw", "code"), [
    ({"updated_at": "2026-12-05T00:00:00+00:00"}, "connector"),            # connection revision moved
    ({"environment": "production"}, "connector"),
    ({"config": dict(NATIVE)}, "connector"),                                # native OAuth stays refused
    ({"config": {**NATIVE, "auth_provider": "oauth"}}, "connector"),
    ({"read": _deal("closedwon", "true", "true")}, "record"),               # closed since approval
    ({"read": _deal("closedlost", "true")}, "record"),
    ({"read": _deal(closed=None)}, "record"),
    ({"params": {"deal_id": "9001", "properties": {"hs_next_step": "Other"}, "connector_id": CONNECTOR}},
     "arguments"),
    # A retry or tampered seal that sets a stage fails the contract before anything is sent.
    ({"params": {"deal_id": "9001", "properties": {"dealstage": "closedwon"}, "connector_id": CONNECTOR},
      "marker": _deal_marker({"dealstage": "closedwon"})}, "contract"),
    ({"params": {"deal_id": "9001", "properties": {**NEXT, "dealstage": "x"}, "connector_id": CONNECTOR},
      "marker": _deal_marker({**NEXT, "dealstage": "x"})}, "contract"),
    ({"params": {"deal_id": "9001", "properties": {"amount": "12"}, "connector_id": CONNECTOR},
      "marker": _deal_marker({"amount": "12"})}, "contract"),
], ids=["revision", "workspace", "native-oauth", "oauth-label", "closed-won", "closed-lost", "open-unknown",
        "arguments", "sealed-stage", "sealed-mixed", "sealed-amount"])
def test_dispatch_verify_refuses_a_deal_update_before_anything_is_sent(kw, code):
    with pytest.raises(ToolValidationError) as exc:
        _verify_deal(**kw)
    assert exc.value.code == f"governed_binding_{code}"


def test_tool_service_routes_a_v2_marker_to_the_generic_check_only():
    import inspect

    from app.services import tool_service

    source = inspect.getsource(tool_service)
    branch = source[source.index('if prepared_binding.get("version") == 2:'):]
    branch = branch[:branch.index("admit_write_before_dispatch(ctx, action, params, executor)")]
    assert "verify_governed_write_before_dispatch(ctx, params, prepared_binding)" in branch
    assert branch.index("verify_governed_write_before_dispatch") < branch.index("verify_freshservice_write_binding")


def test_single_write_exemption_stays_with_the_frozen_sla_binding():
    from app.services.objective_single_write import single_write_exemption

    run = {"definition_snapshot": {"_core_objective_binding": _marker()}, "approval_status": "approved",
           "required_approvals": 1, "parameters": {}}
    assert single_write_exemption(MagicMock(), ORG, run, run_id="r", step_key="write", action=UPDATE) is None


def test_receipt_record_ids_come_from_the_v2_record():
    from app.services.objective_outcome_receipts import bound_record_ids

    assert bound_record_ids({"_core_objective_binding": _marker()}, UPDATE) == {"42"}
    create = {"version": 2, "action": CREATE, "recordId": None, "arguments": {"email": "a@example.test"}}
    assert bound_record_ids({"_core_objective_binding": create}, CREATE) == set()


# --------------------------------------------------------------- endpoint


def _app():
    from fastapi import FastAPI

    from app.routers import goals

    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides.update({
        goals.require_org_member: lambda: ({"user_id": ACTOR}, ORG, "admin"),
        goals.get_environment_context: lambda: "synthetic",
        goals.get_settings: lambda: SimpleNamespace(),
    })
    return app, goals


def _post(body, *, slowed: bool = False):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    from app.connectors.rate_limit import RateLimitError
    from app.core.errors import http_exception_handler

    app, goals = _app()
    app.add_exception_handler(HTTPException, http_exception_handler)  # as in app.main
    objective = {"id": GOAL, "org_id": ORG, "plan": {"id": PLAN}, "success_metrics": {}}
    with patch.object(goals, "shared_service_client", return_value=MagicMock()), \
         patch("app.services.objective_capability_composer.load_objective", return_value=objective), \
         patch("app.services.objective_execution_scope.objective_environment_id", return_value=ENV), \
         patch.object(binding, "bind_governed_write_input", side_effect=RateLimitError("slow down") if slowed else None, return_value="BOUND") as bind, \
         patch.object(binding, "persist_confirmed_governed_write",
                      return_value={"status": "prepared", "revisionId": PLAN}) as persist, \
         patch.object(binding, "bind_freshservice_ticket_input") as v1:
        response = TestClient(app).post(f"/api/goals/objectives/{GOAL}/inputs/confirm", json=body)
    return response, bind, persist, v1


BASE = {"revisionId": PLAN, "playKey": "play-1", "connectorId": CONNECTOR, "confirmed": True}


def test_endpoint_accepts_any_catalog_write_with_arguments():
    response, bind, persist, v1 = _post({**BASE, "action": CREATE, "arguments": {"email": "a@example.test"}})
    assert response.status_code == 200 and response.json()["status"] == "prepared"
    selected = bind.call_args.kwargs["selected"]
    assert (selected.action, selected.arguments) == (CREATE, {"email": "a@example.test"})
    assert persist.call_args.kwargs["binding"] == "BOUND"
    v1.assert_not_called()


def test_checking_too_often_is_said_and_saves_nothing():
    response, bind, persist, _ = _post({**BASE, "action": CREATE, "arguments": {"email": "a@example.test"}}, slowed=True)
    assert (response.status_code, response.headers["retry-after"]) == (429, "5")
    assert response.json()["detail"] == "Too many checks at once. Wait a few seconds, then try again"
    bind.assert_called_once()
    persist.assert_not_called()


def test_endpoint_legacy_ticket_shape_still_needs_the_typed_v1_action():
    response, bind, _, _ = _post({**BASE, "action": CREATE, "ticketId": 42, "targetStatus": 4})
    assert response.json()["missingInputs"] == ["arguments"]
    bind.assert_not_called()


def test_endpoint_refuses_mixed_shapes_and_missing_arguments():
    mixed, bind, _, _ = _post({**BASE, "action": UPDATE, "arguments": {"status": 4}, "ticketId": 42})
    assert "not both" in mixed.json()["reason"]
    empty, bind2, _, _ = _post({**BASE, "action": UPDATE, "arguments": {}})
    assert empty.json()["missingInputs"] == ["arguments"]
    bind.assert_not_called()
    bind2.assert_not_called()


@pytest.mark.parametrize("action", ["UPPER.case", "no_dot", "a.b c", "x" * 201])
def test_endpoint_rejects_malformed_action_names(action):
    response, *_ = _post({**BASE, "action": action, "arguments": {"a": 1}})
    assert response.status_code == 422


def test_the_open_deal_re_read_requests_the_closed_flags():
    _, reader = _bind_deal()
    assert reader.call_args.args[2]["properties"] == ["dealstage", "hs_is_closed", "hs_is_closed_won"]
    reader = _verify_deal()
    assert reader.call_args.args[2]["properties"] == ["dealstage", "hs_is_closed", "hs_is_closed_won"]


def _run_ctx(parameters=None, *, rows=None, error=False):
    client = MagicMock()
    chain = _chain(rows if rows is not None else [{"parameters": parameters or {}}])
    if error:
        chain.execute.side_effect = RuntimeError("unavailable")
    client.table.return_value = chain
    return SimpleNamespace(client=client, run_id="run-1", org_id=ORG), client


GOAL_RUN = {"play": {"key": "stalled-deal-recovery", "objective_id": GOAL}}
ORDINARY_ARGS = {"deal_id": "9001", "connector_id": CONNECTOR, "_capability_resolved_from": "crm.deal.update",
                 "_capability_resolved_vendor": "hubspot", "_gravitre_idempotency_key": "k"}


@pytest.mark.parametrize("properties", [
    {"dealstage": "closedwon"}, {**NEXT, "dealstage": "closedwon"}, {"amount": "12"}, {"hs_next_step": " "}, {},
], ids=["won", "mixed", "amount", "blank", "empty"])
@pytest.mark.parametrize("run", [{"parameters": GOAL_RUN}, {"rows": []}, {"error": True}],
                         ids=["goal-run", "run-missing", "run-unreadable"])
def test_an_unprepared_goal_deal_write_may_only_add_the_next_step(properties, run):
    ctx, _ = _run_ctx(**run)
    with pytest.raises(ToolValidationError) as exc:
        binding.refuse_unprepared_objective_write(ctx, DEAL, {**ORDINARY_ARGS, "properties": properties})
    assert exc.value.code == "objective_write_contract"


def test_an_unprepared_goal_deal_write_with_the_next_step_passes():
    ctx, _ = _run_ctx(GOAL_RUN)
    binding.refuse_unprepared_objective_write(ctx, DEAL, {**ORDINARY_ARGS, "properties": NEXT})


def test_other_runs_and_actions_keep_their_deal_writes():
    ctx, _ = _run_ctx({"play": {"key": "pipeline-hygiene"}})
    binding.refuse_unprepared_objective_write(ctx, DEAL, {**ORDINARY_ARGS, "properties": {"dealstage": "closedwon"}})
    ctx, client = _run_ctx(GOAL_RUN)
    binding.refuse_unprepared_objective_write(ctx, CREATE, {"email": "a@example.test"})
    client.table.assert_not_called()


def test_the_step_context_flag_decides_without_a_read():
    ctx, client = _run_ctx(GOAL_RUN)
    ctx.objective_run = False
    binding.refuse_unprepared_objective_write(ctx, DEAL, {**ORDINARY_ARGS, "properties": {"dealstage": "closedwon"}})
    ctx.objective_run = True
    with pytest.raises(ToolValidationError):
        binding.refuse_unprepared_objective_write(ctx, DEAL, {**ORDINARY_ARGS, "properties": {"dealstage": "x"}})
    client.table.assert_not_called()


@pytest.mark.parametrize(("parameters", "run_id", "expected"), [
    ({"play": {"key": "p", "objective_id": GOAL}}, "run-1", True),
    ({"play": {"key": "p", "objective_id": None}}, "run-1", False),
    ({"_autonomous_run": True}, "run-1", False),
    ({"play": {"objective_id": GOAL}}, None, None),
])
def test_tool_context_carries_whether_the_run_serves_an_objective(parameters, run_id, expected):
    from app.services.tool_service import tool_context_from_step

    step = SimpleNamespace(parameters=parameters, run_id=run_id, settings=None, client=None, org_id=ORG,
                           user_id="u", environment_name="synthetic", step_id="s", step_type="invoke_tool",
                           config={})
    assert tool_context_from_step(step).objective_run is expected
