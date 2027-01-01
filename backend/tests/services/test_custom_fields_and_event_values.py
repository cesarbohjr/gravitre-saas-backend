"""A step can set a customer's own fields, and can take a value from the event, only as the approver saw it."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app.connectors.rate_limit import RateLimitError
from app.connectors import hubspot, salesforce
from app.services import outcome_verification, record_fields, tool_service
from app.services.gate_write_seal import exact_write_arguments, matching_gate_seal, proposed_writes, unresolved_writes
from app.services.tool_types import NormalizedResult, ToolAuthExpiredError, ToolContext, ToolValidationError
from app.workflows import handlers
from app.workflows.binding_validation import validate_bindings

HUBSPOT = [
    {"name": "amount", "label": "Amount", "type": "number", "hubspotDefined": True},
    {"name": "renewal_tier", "label": "Renewal tier", "type": "enumeration", "fieldType": "select", "hubspotDefined": False,
     "options": [{"value": "gold", "label": "Gold"}, {"value": "old", "label": "Old", "hidden": True}]},
    {"name": "regions", "label": "Regions", "type": "enumeration", "fieldType": "checkbox", "options": [{"value": "us"}, {"value": "eu"}]},
    {"name": "signed", "label": "Signed", "type": "bool", "options": [{"value": "true"}, {"value": "false"}]},
    {"name": "score", "label": "Score", "type": "number", "calculated": True},
    {"name": "made_on", "label": "Made on", "type": "date", "modificationMetadata": {"readOnlyValue": True}},
]
SALESFORCE = [
    {"name": "Tier__c", "label": "Tier", "type": "picklist", "custom": True, "createable": True, "updateable": False,
     "restrictedPicklist": True, "picklistValues": [{"value": "Gold", "active": True}, {"value": "Old", "active": False}]},
    {"name": "Name", "label": "Name", "type": "string", "createable": True, "updateable": True},
]
EVENT = {"deal": {"id": "77"}, "tier": "gold", "approval_scope": {"x": 1}, "many": ["a"]}
ACTION = "hubspot.deals.update"


def _ctx(**more):
    return ToolContext(settings=MagicMock(disable_connectors=False), client=MagicMock(), org_id="o1", actor_id="u1", **more)


def _write(sources=None, params=None):
    return {"action": ACTION, "params": params or {}, "param_sources": sources or {}}


# --- What the app says it has


def test_the_builder_is_offered_only_fields_that_can_be_set_with_custom_ones_first():
    with patch.object(hubspot, "list_properties", return_value=HUBSPOT), patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")):
        found = record_fields.fields_for_action(_ctx(), ACTION)
    assert (found["connector_id"], found["holder"]) == ("c1", "properties")
    assert [f["name"] for f in found["fields"]] == ["regions", "renewal_tier", "signed", "amount"]
    assert found["fields"][1]["choices"] == [{"value": "gold", "label": "Gold"}]
    with patch.object(salesforce, "describe_fields", return_value=SALESFORCE), \
         patch.object(tool_service, "_salesforce_connector_and_session", return_value=("c2", "t", "https://x")):
        made, changed = (record_fields.fields_for_action(_ctx(), f"salesforce.leads.{verb}")["fields"] for verb in ("create", "update"))
    assert ([f["name"] for f in made], [f["name"] for f in changed]) == (["Tier__c", "Name"], ["Name"])
    assert record_fields.fields_for_action(_ctx(), "slack.post_message") is None


@pytest.mark.parametrize(("values", "says"), [
    ({"renewal_tier": "gold"}, None), ({"renewal_tier": "old"}, None), ({"regions": "us;eu"}, None), ({"signed": True}, None),
    ({"renewal_teir": "gold"}, "no field called renewal_teir"), ({"score": 1}, "doesn't let score"), ({"made_on": "2026-01-01"}, "doesn't let made_on"),
    ({"renewal_tier": "bronze"}, "no such choice for renewal_tier"), ({"regions": "us;mars"}, "no such choice for regions"),
])
def test_a_field_or_choice_the_app_does_not_have_is_refused_before_anything_is_sent(values, says):
    with patch.object(hubspot, "list_properties", return_value=HUBSPOT), patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")):
        if says is None:
            record_fields.refuse_fields_the_app_does_not_have(_ctx(), ACTION, {"deal_id": "77", "properties": values})
        else:
            with pytest.raises(ToolValidationError, match=says):
                record_fields.refuse_fields_the_app_does_not_have(_ctx(), ACTION, {"deal_id": "77", "properties": values})


def test_salesforce_names_take_any_case_and_a_field_set_only_when_making_a_record_cannot_be_changed():
    with patch.object(salesforce, "describe_fields", return_value=SALESFORCE) as read, \
         patch.object(tool_service, "_salesforce_connector_and_session", return_value=("c1", "t", "https://u")):
        record_fields.refuse_fields_the_app_does_not_have(_ctx(), "salesforce.leads.create", {"fields": {"tier__C": "Gold"}})
        record_fields.fields_for_action(_ctx(), "salesforce.leads.create")
        assert [call.args for call in read.call_args_list] == [("https://u", "t", "Lead")] * 2
        for action, value, says in (("update", "Gold", "doesn't let"), ("create", "Old", "no such choice")):
            with pytest.raises(ToolValidationError, match=says):
                record_fields.refuse_fields_the_app_does_not_have(_ctx(), f"salesforce.leads.{action}", {"properties": {"Tier__c": value}})


def test_ordinary_fields_cost_no_extra_read_and_an_unreadable_list_does_not_block_a_change():
    with patch.object(hubspot, "list_properties", side_effect=hubspot.HubSpotAPIError("no", status_code=403)) as read, \
         patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")) as session:
        record_fields.refuse_fields_the_app_does_not_have(_ctx(), ACTION, {"properties": {"amount": 5, "hs_next_step": "Call"}})
        record_fields.refuse_fields_the_app_does_not_have(_ctx(), "slack.post_message", {"text": "x"})
        session.assert_not_called()
        record_fields.refuse_fields_the_app_does_not_have(_ctx(), ACTION, {"properties": {"renewal_tier": "gold"}})
        read.assert_called_once()


def test_yes_and_no_are_sent_the_way_hubspot_takes_them():
    with patch.object(hubspot, "_request", return_value={}) as sent:
        hubspot.update_deal("t", "77", {"signed": True, "n": 3})
    assert sent.call_args.kwargs["json_body"] == {"properties": {"signed": "true", "n": "3"}}


@pytest.mark.parametrize(("error", "state"), [(None, "ready"), (ToolAuthExpiredError("x"), "sign_in_again"), (ToolValidationError("x"), "unavailable")])
def test_the_route_says_why_fields_are_missing(error, state):
    from app.routers import connectors

    with patch.object(connectors, "shared_service_client"), patch.object(record_fields, "fields_for_action", side_effect=error, return_value={"fields": []}) as asked:
        found = connectors.get_connector_action_fields(ACTION, ({"user_id": "u1"}, "o1"), "staging", MagicMock())
    assert found["state"] == state and asked.call_args.args[0].org_id == "o1" and asked.call_args.args[0].environment_name == "staging"


@pytest.mark.parametrize(("error", "state"), [(RateLimitError("x"), "busy"), (httpx.ConnectError("x"), "unavailable"), (hubspot.HubSpotAPIError("x", status_code=403), "not_allowed")])
def test_a_limit_or_an_app_that_does_not_answer_is_said_not_a_server_error(error, state):
    from app.routers import connectors

    with patch.object(connectors, "shared_service_client"), patch.object(tool_service, "_hubspot_connector_and_token", side_effect=error):
        assert connectors.get_connector_action_fields(ACTION, ({"user_id": "u1"}, "o1"), "staging", MagicMock()) .items() >= {"action": ACTION, "state": state, "fields": []}.items()


# --- Setting one field, and values from the event


def test_single_fields_join_the_ones_written_on_the_step_and_never_the_ones_the_run_carries():
    config = _write({"properties.renewal_tier": {"from_step": "read", "path": ["tier"]}, "deal_id": {"from_event": ["deal", "id"]}}, {"properties": {"amount": 5}})
    run = {**EVENT, "properties": {"planted": "x"}}
    assert exact_write_arguments(config, run, {"read": {"tier": "gold"}}) == {"deal_id": "77", "properties": {"amount": 5, "renewal_tier": "gold"}}
    assert config["params"] == {"properties": {"amount": 5}}  # The saved step isn't changed.
    only = tool_service.params_for_step("invoke_tool", _write({"properties.renewal_tier": {"from_event": ["tier"]}}), run)
    assert only["properties"] == {"renewal_tier": "gold"}


@pytest.mark.parametrize("path", [["approval_scope", "x"], ["_graph_execution"], ["many"], ["deal"], ["missing"], [], "tier", ["tier", "more"]])
def test_what_the_platform_keeps_and_what_is_not_one_value_cannot_be_taken_from_the_event(path):
    assert tool_service._resolve_param_source({"from_event": path}, {**EVENT, "_graph_execution": "x"}, {}) is None


def _errors(param, spec):
    step = {"id": "w", "type": "invoke_tool", "config": _write({param: spec})}
    return [e.code for e in validate_bindings({"steps": [step]}, registered_actions={ACTION}).errors]


def test_saving_refuses_an_event_value_that_cannot_work_or_that_would_choose_the_connection():
    assert _errors("properties.renewal_tier", {"from_event": ["tier"]}) == []
    for param, spec in (("connector_id", {"from_event": ["c"]}), ("deal_id", {"from_event": []}), ("deal_id", {"from_event": ["play"]})):
        assert _errors(param, spec) == ["binding.event_value_refused"]


def _graph(config):
    """A start, an approval, then the change."""
    nodes = {"gate": {"id": "gate", "node_type": "approval", "config": {}},
             "w": {"id": "w", "node_type": "connector", "title": "Change", "config": {**config, "vendor": "hubspot"}}}
    return SimpleNamespace(nodes_by_id=nodes), [{"from_node_id": "gate", "to_node_id": "w"}]


def _at_the_gate(ask, config, run):
    graph, edges = _graph(config)
    with patch("app.workflows.execution_engine_runtime._ancestor_node_ids", return_value=set()), \
         patch("app.workflows.execution_engine_runtime._downstream_node_ids", return_value={"w"}):
        return ask(graph, edges, "gate", {}, run)


def test_the_approver_sees_the_events_value_and_only_that_value_can_be_sent():
    config = _write({"deal_id": {"from_event": ["deal", "id"]}, "properties.renewal_tier": {"from_event": ["tier"]}})
    (shown,) = _at_the_gate(proposed_writes, config, EVENT)
    assert shown["arguments"] == {"deal_id": "77", "properties": {"renewal_tier": "gold"}}
    assert shown["from_event"] == ["deal_id", "properties.renewal_tier"]
    scope = {"gate_sealed_writes": [{**shown, "gate_node_id": "gate"}]}
    sent = exact_write_arguments(config, EVENT, {})
    assert matching_gate_seal(scope, ACTION, sent, "w") and not matching_gate_seal(scope, ACTION, {**sent, "deal_id": "78"}, "w")
    # A run whose stored event changed after the approval stops instead of sending the new value.
    context = SimpleNamespace(parameters={**EVENT, "tier": "old", "approval_scope": scope}, step_id="w", config=config, step_outputs={})
    with pytest.raises(handlers.ToolStepFailedError, match="differ from the approved"):
        handlers._gate_sealed_arguments(context, ACTION, {})


def test_a_missing_event_value_or_one_that_picks_the_connection_is_never_offered_for_approval():
    missing = _write({"deal_id": {"from_event": ["deal", "nope"]}, "properties.renewal_tier": {"from_event": ["tier"]}})
    assert (_at_the_gate(proposed_writes, missing, EVENT), _at_the_gate(unresolved_writes, missing, EVENT)) == ([], ["w"])
    with pytest.raises(handlers.ToolStepFailedError, match="deal_id"):
        handlers._refuse_write_with_unresolved_inputs(ACTION, missing, tool_service.params_for_step("invoke_tool", missing, EVENT),
                                                      SimpleNamespace(parameters=EVENT, step_outputs={}))
    chooses = _write({"deal_id": {"from_event": ["deal", "id"]}, "connector_id": {"from_event": ["tier"]}})
    assert _at_the_gate(proposed_writes, chooses, EVENT) == []


# --- Reading the change back


@pytest.mark.parametrize("require_all", [False, True])
@pytest.mark.parametrize(("sent", "held", "proved"), [
    ({"renewal_tier": "gold"}, {"renewal_tier": "gold"}, True), ({"renewal_tier": "gold"}, {"renewal_tier": "silver"}, False),
    ({"renewal_tier": "gold"}, {"renewal_tier": None}, False), ({"signed": False, "count": 0}, {"signed": "false", "count": "0"}, True),
])
def test_a_custom_field_is_asked_for_by_name_and_only_a_matching_value_proves_the_change(sent, held, proved, require_all):
    for action, holder, record in ((ACTION, "properties", {"deal": {"id": "77", "properties": held}}),
                                   ("salesforce.leads.update", "fields", {"lead": {"Id": "77", "id": "77", **held}})):
        read = action.replace("update", "get")
        evidence = outcome_verification.VerificationEvidence(True, "entity_get", action=action, read_action=read, resource_id="77")
        result = NormalizedResult(success=True, action=read, connector_id="c1", data=record)
        with patch("app.services.sealed_read_execution.invoke_compiled_read", return_value=result) as asked, \
             patch("app.services.outcome_reconciliation.read_matches_recovery_source", return_value=True):
            checked = outcome_verification._assert_requested_fields(
                evidence, ctx=_ctx(connector_id="c1"), request_params={"deal_id": "77", holder: sent}, require_all=require_all)
        assert asked.call_args.args[2].get(holder) == (sorted(sent) if holder == "properties" else None)  # Salesforce returns them all.
        assert checked.verified is proved, (action, checked)


KINDS = {"Tier__c": "picklist", "Call_At__c": "datetime", "Regions__c": "multipicklist", "OwnerId": "reference", "Note__c": "string",
         "regions": ("enumeration", "checkbox"), "renews_on": ("date", "date"), "call_at": ("datetime", "date"), "note": ("string", "text")}
SHORT, LONG = "005A0000001Xy7Z", "005A0000001Xy7ZIAQ"


@pytest.mark.parametrize(("action", "name", "sent", "held", "proved"), [
    ("salesforce.leads.update", "tier__c", "Gold", {"Tier__c": "Gold"}, True),
    ("salesforce.leads.update", "tier__c", "Gold", {"Tier__c": "Silver"}, False),
    ("salesforce.leads.update", "Call_At__c", "2027-01-01T09:00:00Z", {"Call_At__c": "2027-01-01T09:00:00.000+0000"}, True),
    ("salesforce.leads.update", "Call_At__c", "2027-01-01T09:00:00Z", {"Call_At__c": "2027-01-01T10:00:00.000+0000"}, False),
    ("salesforce.leads.update", "Call_At__c", "2027-01-01T09:00:00", {"Call_At__c": "2027-01-01T09:00:00.000+0000"}, False),
    ("salesforce.leads.update", "Regions__c", "US;EU", {"Regions__c": "EU;US"}, True),
    ("salesforce.leads.update", "Regions__c", "US;EU", {"Regions__c": "EU;US;UK"}, False),
    ("salesforce.leads.update", "OwnerId", SHORT, {"OwnerId": LONG}, True),
    ("salesforce.leads.update", "OwnerId", SHORT.swapcase(), {"OwnerId": LONG}, False),
    ("salesforce.leads.update", "Note__c", "a;b", {"Note__c": "b;a"}, False),
    (ACTION, "regions", "us;eu", {"regions": "eu;us"}, True), (ACTION, "regions", "us;eu", {"regions": "eu"}, False),
    (ACTION, "renews_on", 1798761600000, {"renews_on": "2027-01-01"}, True), (ACTION, "renews_on", 1798848000000, {"renews_on": "2027-01-01"}, False),
    (ACTION, "call_at", "2027-01-01", {"call_at": "2027-01-01T00:00:00Z"}, True), (ACTION, "call_at", "2027-01-02", {"call_at": "2027-01-01T00:00:00Z"}, False),
    (ACTION, "note", "2027-01-01", {"note": "2027-01-01T00:00:00Z"}, False),
])
def test_the_same_value_written_another_way_is_proved_and_a_different_one_is_not(action, name, sent, held, proved):
    """Each kind of field compares in its own way. Free text stays exact apart from case, as before."""
    holder, read = ("fields" if action.startswith("salesforce") else "properties"), action.replace("update", "get")
    result = NormalizedResult(success=True, action=read, connector_id="c1", data={"record": {"id": "77", **held}})
    sf = [{"name": n, "type": k, "updateable": True} for n, k in KINDS.items() if isinstance(k, str)]
    hs = [{"name": n, "type": k[0], "fieldType": k[1]} for n, k in KINDS.items() if isinstance(k, tuple)]
    with patch("app.services.sealed_read_execution.invoke_compiled_read", return_value=result), \
         patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")), patch.object(hubspot, "list_properties", return_value=hs), \
         patch.object(tool_service, "_salesforce_connector_and_session", return_value=("c1", "t", "u")), patch.object(salesforce, "describe_fields", return_value=sf):
        checked = outcome_verification._assert_requested_fields(
            outcome_verification.VerificationEvidence(True, "entity_get", action=action, read_action=read, resource_id="77"),
            ctx=_ctx(connector_id="c1"), request_params={holder: {name: sent}})
    assert checked.verified is proved, checked


def test_a_field_whose_kind_cannot_be_read_is_not_called_the_same():
    with patch.object(tool_service, "_hubspot_connector_and_token", side_effect=RateLimitError("x")):
        assert record_fields.same_value(_ctx(connector_id="c1"), ACTION, "regions", "a;b", "b;a") is False


def test_the_fields_come_from_the_connection_the_step_uses():
    from uuid import UUID

    from app.routers import connectors

    used = UUID(int=7)
    with patch.object(connectors, "shared_service_client"), patch.object(hubspot, "list_properties", return_value=HUBSPOT), \
         patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")) as session:
        found = connectors.get_connector_action_fields(ACTION, ({"user_id": "u1"}, "o1"), "production", MagicMock(), used)
        plain = connectors.get_connector_action_fields("slack.post_message", ({"user_id": "u1"}, "o1"), "production", MagicMock())
    assert session.call_args.args[1] == {"connector_id": str(used)} and "deal_id" in found["inputs"]["required"]
    assert plain["fields"] == [] and plain["state"] == "ready" and "channel" in plain["inputs"]["properties"]


@pytest.mark.parametrize("has_field", [True, False])
@pytest.mark.parametrize("in_a_run", [True, False])
def test_a_field_the_app_lacks_stops_a_change_before_it_is_committed_or_sent(in_a_run, has_field):
    """Through the real invoke_tool, in an approved run and outside one. With the field there, both go ahead."""
    from app.services.write_authority import write_authority
    from app.services.write_invoke_idempotency import WriteClaimResult, WriteDispatchResult, WriteFinalizeResult

    happened = []
    done = NormalizedResult(success=True, action=ACTION, connector_id="c1", data={"deal": {"id": "77"}})
    settings = SimpleNamespace(write_authority_mode="enforce", write_invoke_idempotency_enabled=in_a_run, private_connector_runtime_enabled=False, disable_connectors=False)
    ctx = ToolContext(settings=settings, client=MagicMock(), org_id="o1", actor_id="u1", connector_id="c1", **({"run_id": "r1", "step_id": "s1"} if in_a_run else {}))
    row = {"approval_status": "approved", "required_approvals": 1, "definition_snapshot": {}, "parameters": {}}
    with ExitStack() as stack:
        for target, kwargs in (
            ("app.services.canvas_write_gate.require_approved_authority_run", {"return_value": row}),
            ("app.services.conversation_write_guard.assert_org_write_allowed", {}),
            ("app.services.agent_interrupt_service.enforce_interrupt", {}),
            ("app.services.write_preflight.enforce_invoke_write_preflight", {"side_effect": lambda _ctx, _action, params: params}),
            ("app.services.capability_availability.is_capability_action", {"return_value": False}),
            ("app.capability_ontology.resolver.resolve_capability_invoke_action", {"return_value": None}),
            ("app.services.hipaa_service.enforce_hipaa_for_tool_invoke", {}),
            ("app.services.agent_guardrail_limits.enforce_agent_guardrail_limits", {}),
            ("app.services.workflow_approval_scope.block_invoke_by_approval_scope", {"return_value": None}),
            ("app.services.compensation_service.should_track_compensation", {"return_value": False}),
            ("app.services.write_invoke_idempotency.claim_approved_autonomous_write", {"return_value": WriteClaimResult(outcome="claimed", claim_token="t", claim_generation=1, status="in_progress")}),
            ("app.services.write_invoke_idempotency.bind_write_recovery_context", {"return_value": True}),
            ("app.services.write_invoke_idempotency.finalize_write_invoke", {"return_value": WriteFinalizeResult(outcome="finalized")}),
            ("app.services.write_invoke_idempotency.commit_run_write_dispatch", {"side_effect": lambda *_a, **_k: happened.append("committed") or WriteDispatchResult("committed")}),
            ("app.services.run_dispatch_authority.current_dispatch_authority", {}),
            ("app.services.objective_capability_binding.refuse_unprepared_objective_write", {}),
            ("app.services.write_connector_readiness.assert_write_connector_ready", {}),
            ("app.services.managed_service_desk_tools.admit_write_before_dispatch", {}),
            ("app.services.tool_service._resolve_tool_executor", {"return_value": lambda *_a: happened.append("sent") or done}),
            ("app.services.tool_service.assert_agent_tool_permission", {}), ("app.services.tool_service._write_tool_audit", {}),
            ("app.services.tool_service._finalize_dispatched_write", {"side_effect": lambda _ctx, _action, result, **_k: result}),
            ("app.services.tool_service._hubspot_connector_and_token", {"return_value": ("c1", "t")}),
            ("app.connectors.hubspot.list_properties", {"side_effect": lambda *_a: happened.append("looked") or (HUBSPOT if has_field else HUBSPOT[:1])}),
        ):
            stack.enter_context(patch(target, **kwargs))
        with write_authority("run" if in_a_run else "human", "r1"):
            found = tool_service.invoke_tool(ctx, ACTION, {"deal_id": "77", "connector_id": "c1", "properties": {"renewal_tier": "gold"}})
    if has_field:
        assert found.success and happened == ["looked", *(["committed"] if in_a_run else []), "sent"], (happened, found)
    else:
        assert found.error_code == "record_field_refused" and happened == ["looked"], (happened, found)


@pytest.mark.parametrize(("params", "sendable"), [
    ({"properties": {"email": "a@example.com", "firstname": "Ann", "renewal_tier": "gold"}}, True),
    ({"email": "a@example.com", "properties": {"email": "a@example.com", "renewal_tier": "gold"}}, True),
    ({"properties": {"renewal_tier": "gold"}}, False),
])
@pytest.mark.parametrize("connection", [None, {"id": "c1", "type": "hubspot", "config": {}}, {"id": "c1", "type": "hubspot", "config": {"hub_id": "99"}}])
def test_a_contact_made_from_the_fields_form_is_sent_as_it_was_approved(connection, params, sendable):
    """The check before a contact is made needs its email, which the form keeps with the contact's other fields."""
    from app.services.canvas_write_gate import bind_f1_write_hmac_context
    from app.services.gate_write_seal import _fingerprint, exact_write_arguments, matching_gate_seal
    from app.services.write_approval_fingerprints import invoke_target_allowed
    from app.services.write_preflight import enforce_invoke_write_preflight

    action = "hubspot.contacts.create"
    approved = exact_write_arguments({"action": action, "params": params}, {}, {})
    seal = {"node_id": "s1", "invoke_action": action, "arguments": approved, "fingerprint": _fingerprint(action, approved)}
    found = {"settings": MagicMock(), "client": MagicMock()} if connection else {"settings": None, "client": None}
    ctx = ToolContext(**found, org_id="o1", actor_id="u1", step_id="s1", run_id="r1")
    state = {"_connector_row": connection} if connection else None
    if not sendable:
        with pytest.raises(ValueError):
            bind_f1_write_hmac_context(tool_ctx=ctx, action=action, params=approved, task_state=state)
        return
    ctx, bound = bind_f1_write_hmac_context(tool_ctx=ctx, action=action, params=approved, task_state=state)
    assert (ctx.preflight_result.resource or {}).get("id") == (connection and (connection["config"].get("hub_id") or "c1"))
    sent = enforce_invoke_write_preflight(ctx, action, bound)
    assert {k: v for k, v in sent.items() if not k.startswith("_")} == params
    assert matching_gate_seal({"gate_sealed_writes": [seal]}, action, sent, "s1") == seal
    allowed = [{"invoke_action": action, "fingerprint": seal["fingerprint"]}]  # As when the run was approved before it began.
    assert invoke_target_allowed(invoke_action=action, params=sent, allowed_targets=allowed)


def test_the_field_list_is_read_once_for_a_record_with_several_differing_fields():
    read: dict = {}
    with patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")), patch.object(hubspot, "list_properties", return_value=HUBSPOT) as asked:
        for sent, held, same in (("us;eu", "eu;us", True), ("us;eu", "eu", False)):
            assert record_fields.same_value(_ctx(connector_id="c1"), ACTION, "regions", sent, held, read) is same
    asked.assert_called_once()


def test_chat_shows_the_contact_it_will_send():
    """The address the person typed beats the one the model put among the properties, and nothing that's sent is left off."""
    from app.services.connector_action_workflows import _approval_details
    from app.services.write_preflight import compile_write_for_context

    ctx = ToolContext(settings=None, client=None, org_id="o1", actor_id="u1")
    drafted = compile_write_for_context(ctx=ctx, invoke_action="hubspot.contacts.create", task_state={"email": "ann.real@example.com"},
                                        args={"properties": {"email": "guess@example.com", "firstname": "Ann", "renewal_tier": "gold", "seats": 0}})
    assert drafted.ok, drafted
    args = drafted.compiled_parameters
    shown = _approval_details(SimpleNamespace(args=args, invoke_action="hubspot.contacts.create", inferred_fields=(), inference_sources={}))
    assert args["properties"] == {"email": "ann.real@example.com", "firstname": "Ann", "renewal_tier": "gold", "seats": 0}
    assert shown == {"Name": "Ann", "Email": "ann.real@example.com", "Renewal Tier": "gold", "Seats": "0"}
    again = compile_write_for_context(ctx=ctx, invoke_action="hubspot.contacts.create", args=args, args_approved=True)
    assert again.compiled_parameters == args


@pytest.mark.parametrize(("beside", "among", "sent"), [
    ({}, {"email": "new@example.com", "firstname": "Zed"}, {"email": "new@example.com", "firstname": "Zed"}),
    ({"email": "new@example.com", "firstname": "Zed"}, {}, {"email": "new@example.com", "firstname": "Zed"}),
    ({"email": "new@example.com"}, {"email": "new@example.com"}, {"email": "new@example.com", "firstname": "Ann"}),
    ({"email": "one@example.com"}, {"email": "two@example.com"}, None),
    ({}, {"firstname": ""}, {"email": "old@example.com"}),
    ({}, {}, {"email": "old@example.com", "firstname": "Ann"}),
])
def test_what_an_approver_changes_on_a_chat_contact_is_what_is_sent(beside, among, sent):
    """Through the real edit, the plan made from what it stored, and the compile that precedes sending."""
    from app.services import decision_queue_actions as queue
    from app.services.approval_action_binding import digest_plan_args
    from app.services.chat_connector_execution_service import get_chat_connector_execution_service
    from app.services.write_preflight import compile_write_for_context

    action, client, settings = "hubspot.contacts.create", MagicMock(), MagicMock()
    held = {"email": "old@example.com", "firstname": "Ann"}
    service = get_chat_connector_execution_service(settings)
    state = lambda params: {"pending_task": {"type": "connector_action", "status": "awaiting_admin_approval", "params": params}, "clarified_params": params}
    plan = lambda params: service.plan_action("", connected_integrations=[], task_state=state(params))
    asked = {"tool_name": "hubspot_create_contact", "invoke_action": action, "integration": "hubspot", "kind": "write", "label": "Create contact",
             "args": {**held, "properties": {**held, "phone": "1"}}}
    first = plan(asked)
    row = {"id": "a1", "context": {"parameters": asked, "binding": {"tool_name": first.tool_name, "invoke_action": first.invoke_action, "integration": first.integration, "args_digest": "x"}}}
    edited = {**asked, "args": {**held, **beside, "properties": {**held, **among, "phone": "2"}}}
    if sent is None:
        with pytest.raises(HTTPException) as refused:
            queue._edit_connector_chat(settings, client, "o1", row, edited)
        assert refused.value.status_code == 400 and "two places" in refused.value.detail
        client.table.assert_not_called()
        return
    original, after = queue._edit_connector_chat(settings, client, "o1", row, edited)
    stored = client.table.return_value.update.call_args.args[0]["context"]
    approved = plan(stored["parameters"])
    assert original == asked and after == stored["parameters"] and stored["binding"]["args_digest"] == digest_plan_args(approved.args)
    goes = compile_write_for_context(ctx=ToolContext(settings=None, client=None, org_id="o1", actor_id="u1"), invoke_action=action, args=approved.args, args_approved=True)
    assert goes.ok and {k: v for k, v in goes.compiled_parameters["properties"].items() if v != ""} == {**sent, "phone": "2"}


# --- Emptying a field


@pytest.mark.parametrize(("action", "kept", "body"), [
    ("hubspot.deals.update", {"deal_id": "77", "properties": {"amount": 5}}, {"properties": {"amount": "5", "note": ""}}),
    ("hubspot.contacts.update", {"contact_id": "77"}, {"properties": {"note": ""}}),
    ("salesforce.leads.update", {"lead_id": "77", "fields": {"Rating": "Hot"}}, {"Rating": "Hot", "note": None}),
    ("salesforce.accounts.update", {"account_id": "77"}, {"note": None}),
    ("salesforce.opportunities.update", {"opportunity_id": "77", "fields": {"Amount": 5}}, {"Amount": 5, "note": None}),
])
def test_a_field_is_emptied_in_each_apps_own_way_and_only_when_named(action, kept, body):
    """Left out, it isn't sent at all, so the app leaves it as it is."""
    run = getattr(tool_service, "_exec_" + action.replace(".", "_"))
    with patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")), \
         patch.object(tool_service, "_salesforce_connector_and_session", return_value=("c1", "t", "https://x")), \
         patch.object(hubspot, "_request", return_value={"id": "77"}) as hs, patch.object(salesforce, "_request", return_value={"id": "77"}) as sf:
        run(_ctx(), {**kept, "clear_fields": ["note"]})
        sent = (hs if action.startswith("hubspot") else sf).call_args_list
        assert [c.kwargs["json_body"] for c in sent if "PATCH" in c.args] == [body]
        if len(kept) == 2:
            run(_ctx(), kept)
            assert "note" not in str(sent[-1].kwargs["json_body"])


@pytest.mark.parametrize(("action", "params", "says"), [
    (ACTION, {"clear_fields": ["score"]}, "doesn't let score be changed"), (ACTION, {"clear_fields": ["nope"]}, "no field called nope"),
    (ACTION, {"clear_fields": ["amount"], "properties": {"amount": 5}}, "also to be emptied"), (ACTION, {"properties": {"amount": None}}, "has no value"),
    (ACTION, {"clear_fields": "amount"}, "must be a list"), (ACTION, {"clear_fields": []}, "must be a list"), (ACTION, {"clear_fields": ["amount", 5]}, "must be a list"),
    ("hubspot.deals.create", {"clear_fields": ["amount"]}, "must be a list"), ("freshservice.tickets.update_status", {"clear_fields": ["status"]}, "can't empty fields"),
    (ACTION, {"clear_fields": ["amount"]}, None),
])
def test_emptying_is_refused_when_it_is_unclear_or_not_allowed(action, params, says):
    with patch.object(tool_service, "_hubspot_connector_and_token", return_value=("c1", "t")), patch.object(hubspot, "list_properties", return_value=HUBSPOT):
        if says is None:
            return record_fields.refuse_fields_the_app_does_not_have(_ctx(), action, params)
        with pytest.raises(ToolValidationError, match=says):
            record_fields.refuse_fields_the_app_does_not_have(_ctx(), action, params)


@pytest.mark.parametrize("require_all", [False, True])
@pytest.mark.parametrize(("held", "proved"), [({"note": None}, True), ({"note": ""}, True), ({"note": "still here"}, False), ({}, False)])
def test_a_field_is_called_empty_only_when_the_record_is_read_and_says_so(held, proved, require_all):
    for action, name in ((ACTION, "note"), ("salesforce.leads.update", "NOTE")):  # Salesforce takes a name in any case.
        read = action.replace("update", "get")
        result = NormalizedResult(success=True, action=read, connector_id="c1", data={"record": {"id": "77", **held}})
        with patch("app.services.sealed_read_execution.invoke_compiled_read", return_value=result), \
             patch("app.services.outcome_reconciliation.read_matches_recovery_source", return_value=True):
            checked = outcome_verification._assert_requested_fields(
                outcome_verification.VerificationEvidence(True, "entity_get", action=action, read_action=read, resource_id="77"),
                ctx=_ctx(connector_id="c1"), request_params={"clear_fields": [name]}, require_all=require_all)
        assert checked.verified is proved, (action, checked)


def test_the_approver_sees_what_is_emptied_and_nothing_else_can_be():
    config = _write(params={"deal_id": "77", "clear_fields": ["note"]})
    (shown,) = _at_the_gate(proposed_writes, config, EVENT)
    assert shown["arguments"] == {"deal_id": "77", "clear_fields": ["note"]}
    scope = {"gate_sealed_writes": [{**shown, "gate_node_id": "gate"}]}
    for sent, same in (({"deal_id": "77", "clear_fields": ["note"]}, True), ({"deal_id": "77", "clear_fields": ["note", "amount"]}, False), ({"deal_id": "77"}, False)):
        assert bool(matching_gate_seal(scope, ACTION, sent, "w")) is same


def test_undoing_a_change_gives_back_what_was_emptied_and_empties_what_was_empty():
    from app.services.compensation_service import build_compensation_plan

    undo = build_compensation_plan(
        forward_action=ACTION, forward_params={"deal_id": "77", "properties": {"amount": 5, "tier": "gold"}, "clear_fields": ["note"]},
        forward_result={"deal": {"id": "77"}}, connector_id="c1", snapshot={"properties": {"amount": "3", "tier": None, "note": "before", "dealstage": "won"}})
    assert undo[0] == ACTION and {k: undo[1][k] for k in ("deal_id", "properties", "clear_fields")} == {
        "deal_id": "77", "properties": {"amount": "3", "note": "before"}, "clear_fields": ["tier"]}


@pytest.mark.parametrize(("params", "held", "state"), [
    ({"fields": {"Tier__c": "Gold"}, "clear_fields": ["Note__c"]}, {"Tier__c": "Gold", "Note__c": None}, "applied"),
    ({"fields": {"Tier__c": "Gold"}}, {"Tier__c": "Silver"}, "unknown"),
    ({"fields": {"Tier__c": "Gold"}}, {}, "unknown"),
    ({"fields": {"Tier__c": "Gold"}}, {"Tier__c": "Gold", "Id": "other"}, "unknown"),
    ({}, {"Tier__c": "Gold"}, "unknown"),  # The record being there proves no change.
])
@pytest.mark.parametrize(("kind", "name"), [("leads", "lead_id"), ("accounts", "account_id"), ("opportunities", "opportunity_id")])
def test_an_approved_salesforce_change_is_read_back_by_the_records_own_id(kind, name, params, held, state):
    """The approval's read-back didn't know these ID names, so every such change ended unconfirmed."""
    from app.services.outcome_reconciliation import reconcile_uncertain_write

    action = f"salesforce.{kind}.update"
    read = NormalizedResult(success=True, action=f"salesforce.{kind}.get", connector_id="c1", data={"record": {"Id": "77", **held}})
    with patch("app.services.sealed_read_execution.invoke_compiled_read", return_value=read) as asked, patch.object(record_fields, "same_value", return_value=False):
        for sealed in (True, False):
            found = reconcile_uncertain_write(ctx=_ctx(connector_id="c1"), invoke_action=action, args={name: "77", **params}, confirm_sealed_values=sealed, answered=True)
            if sealed or held.get("Id") is None and held:
                assert found.state == state, (sealed, found)
    if params:
        assert asked.call_args_list[0].args[2] == {name: "77", "connector_id": "c1"}
