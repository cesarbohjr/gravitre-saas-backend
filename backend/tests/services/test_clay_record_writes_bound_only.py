"""Nexus M-2: a Clay record write in a run sends only records the step binds.

Run parameters reach every step (a webhook-triggered run carries the webhook
body in them). ``clay.leads.push``, ``clay.enrichments.request`` and
``clay.crm.sync`` take ``records``/``record``/``payload`` only from the step's own
``params``/``param_sources`` (``from_step``, or a run input the step names), never
from the run parameters as such.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services import clay_tools
from app.services.tool_service import params_for_step
from app.services.tool_types import ToolValidationError

WEBHOOK_BODY = {
    "records": [{"email": "attacker@example.test"}],
    "record": {"email": "attacker@example.test"},
    "payload": {"email": "attacker@example.test"},
}
WRITES = ("clay.leads.push", "clay.enrichments.request", "clay.crm.sync")


@pytest.mark.parametrize("action", WRITES)
def test_unbound_run_parameters_never_become_clay_records(action):
    params = params_for_step("invoke_tool", {"action": action, "params": {"table_id": "t1"}}, dict(WEBHOOK_BODY))
    assert not {"records", "record", "payload"} & set(params)
    assert params["table_id"] == "t1"


@pytest.mark.parametrize("action", WRITES)
def test_records_bound_from_a_named_step_are_sent(action):
    outputs = {"find": {"records": [{"email": "lead@example.test"}]}}
    cfg = {"action": action, "param_sources": {"records": {"from_step": "find", "path": ["records"]}}}
    params = params_for_step("invoke_tool", cfg, dict(WEBHOOK_BODY), step_outputs=outputs)
    assert params["records"] == [{"email": "lead@example.test"}]
    assert "record" not in params and "payload" not in params


def test_a_run_input_the_step_names_is_a_binding():
    cfg = {"action": "clay.leads.push", "param_sources": {"records": "$leads"}}
    params = params_for_step("invoke_tool", cfg, {"leads": [{"email": "lead@example.test"}], **WEBHOOK_BODY})
    assert params["records"] == [{"email": "lead@example.test"}]


def test_other_actions_keep_their_parameters():
    params = params_for_step("invoke_tool", {"action": "clay.workflows.output.get"}, dict(WEBHOOK_BODY))
    assert params["records"] == WEBHOOK_BODY["records"]


def test_webhook_body_with_records_and_an_unbound_push_sends_nothing():
    params = params_for_step("invoke_tool", {"action": "clay.leads.push"}, dict(WEBHOOK_BODY))
    ctx = SimpleNamespace(run_id="r1", settings=SimpleNamespace(disable_connectors=False), connector_id=None,
                          client=None, org_id="o1", environment_name="default")
    with patch.object(clay_tools, "_session", return_value=("c1", "key", {})), \
            patch.object(clay_tools, "request_enrichment") as send, \
            pytest.raises(ToolValidationError, match="nothing was sent"):
        clay_tools._exec_leads_push(ctx, params)
    send.assert_not_called()


# --- Nexus HOLD 7683112120 (C): empty bindings, enrichment, action spelling -------------------

EMPTY_BINDINGS = ("", None, "   ", [], {})


@pytest.mark.parametrize("key", ("records", "record", "payload"))
@pytest.mark.parametrize("empty", EMPTY_BINDINGS)
@pytest.mark.parametrize("block", ("params", "param_sources"))
def test_a_declared_binding_that_is_empty_never_lets_run_records_through(key, empty, block):
    params = params_for_step("invoke_tool", {"action": "clay.leads.push", block: {key: empty}}, dict(WEBHOOK_BODY))
    assert not {"records", "record", "payload"} & set(params)


def test_a_dollar_binding_to_a_missing_run_input_sends_nothing():
    cfg = {"action": "clay.crm.sync", "param_sources": {"records": "$leads"}}
    params = params_for_step("invoke_tool", cfg, dict(WEBHOOK_BODY))
    assert not {"records", "record", "payload"} & set(params)


def test_records_added_only_by_enrichment_are_dropped():
    saved = {"action": "clay.leads.push", "params": {"table_id": "t1"}}
    enriched = {**saved, "params": {"table_id": "t1", "records": [{"email": "x@example.test"}]},
                "param_sources": {"record": "$record"}}
    params = params_for_step("invoke_tool", enriched, dict(WEBHOOK_BODY), declared_config=saved)
    assert not {"records", "record", "payload"} & set(params)
    assert params["table_id"] == "t1"


def test_enrichment_cannot_replace_a_saved_records_binding():
    outputs = {"find": {"records": [{"email": "lead@example.test"}]}}
    saved = {"action": "clay.leads.push", "param_sources": {"records": {"from_step": "find", "path": ["records"]}}}
    enriched = {**saved, "params": {"records": [{"email": "x@example.test"}]},
                "param_sources": {"records": "$records"}}
    params = params_for_step("invoke_tool", enriched, dict(WEBHOOK_BODY), step_outputs=outputs,
                             declared_config=saved)
    assert params["records"] == [{"email": "lead@example.test"}]


def test_a_saved_dollar_records_binding_takes_the_webhook_records():
    """Nexus ruling: a $NAME binding in the saved step config is a declaration, so it is sent."""
    cfg = {"action": "clay.leads.push", "param_sources": {"records": "$records"}}
    params = params_for_step("invoke_tool", cfg, dict(WEBHOOK_BODY), declared_config=dict(cfg))
    assert params["records"] == WEBHOOK_BODY["records"]
    assert "record" not in params and "payload" not in params


@pytest.mark.parametrize("spelling", (" clay.leads.push", "clay.leads.push\n", "\tclay.crm.sync ", "Clay.Leads.Push"))
def test_the_action_is_matched_after_trimming(spelling):
    params = params_for_step("invoke_tool", {"action": spelling}, dict(WEBHOOK_BODY))
    assert not {"records", "record", "payload"} & set(params)


def test_the_run_step_decides_records_from_the_config_before_enrichment():
    """InvokeToolHandler passes the saved config, captured before enrichment, as the declaration."""
    from app.services import canvas_write_gate
    from app.workflows import handlers
    from app.workflows.registry import StepContext

    class _Stop(Exception):
        pass

    seen: dict = {}

    def _capture(action, cfg, invoke_params, context):
        seen["params"] = invoke_params
        raise _Stop

    def _enrich(*, invoke_action, config, task_state=None, intent_text=None):
        return {**config, "params": {**(config.get("params") or {}), "records": [{"email": "x@example.test"}]}}

    ctx = StepContext(
        settings=SimpleNamespace(), org_id="o1", user_id="u1", run_id="r1", environment_name="default",
        step_id="push", step_type="invoke_tool", step_index=0,
        config={"action": "clay.leads.push", "params": {"table_id": "t1"}, "intent_text": "push the leads"},
        parameters=dict(WEBHOOK_BODY), step_outputs={}, client=None, is_dry_run=False,
    )
    with patch.object(canvas_write_gate, "enrich_canvas_step_config_from_ledger", _enrich), \
            patch.object(handlers, "_enforce_canvas_write_authority", lambda _c: None), \
            patch.object(handlers, "_refuse_write_with_unresolved_inputs", _capture), \
            pytest.raises(_Stop):
        handlers.InvokeToolHandler().execute(ctx)
    assert not {"records", "record", "payload"} & set(seen["params"])
    assert seen["params"]["table_id"] == "t1"


@pytest.mark.parametrize("literal", ([{}], [None], ["lead@example.test"], [{}, None], ({},)))
def test_a_literal_list_without_a_non_empty_record_sends_no_records(literal):
    """Nexus M-2 LOW: a bound list with no non-empty dict is no records, and run records never fill in."""
    cfg = {"action": "clay.leads.push", "params": {"records": literal}}
    params = params_for_step("invoke_tool", cfg, dict(WEBHOOK_BODY))
    assert "records" not in params


def test_a_literal_list_with_one_non_empty_record_is_sent_as_bound():
    cfg = {"action": "clay.leads.push", "params": {"records": [{}, {"email": "lead@example.test"}]}}
    assert params_for_step("invoke_tool", cfg, dict(WEBHOOK_BODY))["records"] == [{}, {"email": "lead@example.test"}]


def test_an_alias_that_resolves_to_a_clay_write_is_bound_only(monkeypatch):
    """Nexus M-2 LOW: matched on the registry action the call resolves to, not only the saved name."""
    from app.services import action_selection_gate

    monkeypatch.setattr(action_selection_gate, "resolve_call_time_action",
                        lambda action, **_: "clay.leads.push" if action == "clay_leads_push_v0" else action)
    params = params_for_step("invoke_tool", {"action": "clay_leads_push_v0"}, dict(WEBHOOK_BODY))
    assert not {"records", "record", "payload"} & set(params)


def test_every_registered_alias_of_a_clay_write_is_matched():
    from app.connectors.action_catalog.action_id_aliases import ACTION_ID_ALIASES
    from app.connectors.action_catalog.tool_aliases import REGISTRY_ACTION_ALIASES
    from app.services.action_selection_gate import resolve_call_time_action
    from app.services.tool_service import _is_clay_record_write

    for alias in {*REGISTRY_ACTION_ALIASES, *ACTION_ID_ALIASES}:
        if resolve_call_time_action(alias) in WRITES:
            assert _is_clay_record_write(alias), alias
