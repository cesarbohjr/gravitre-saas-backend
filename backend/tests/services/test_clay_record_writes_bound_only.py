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
