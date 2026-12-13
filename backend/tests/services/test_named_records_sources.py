"""Nexus 7679960849 follow-ups: the last ambient records paths for unsealed writes are closed.

A ``$records`` / ``$enriched_records`` / ``$clay_records`` alias, and the Clay write safety net,
take records only from their named source steps, never from whatever step produced records.
Plus two pins: no ``would_claim`` for a run-dispatch write, and the gate sweep narrows by
environment before its limit.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import tool_service

_STRAY = {"some_other_step": {"records": [{"id": "stray"}]}}


@pytest.mark.parametrize("alias", ["$records", "$enriched_records", "$clay_records"])
def test_a_records_alias_is_not_filled_from_an_unnamed_step(alias):
    assert tool_service._resolve_param_source(alias, {}, _STRAY) is None


@pytest.mark.parametrize(("alias", "step"), [("$records", "clay_push"), ("$enriched_records", "clay_outputs"),
                                              ("$clay_records", "apollo_people_search")])
def test_a_records_alias_still_reads_its_named_steps(alias, step):
    outputs = {**_STRAY, step: {"records": [{"id": "named"}]}}
    assert tool_service._resolve_param_source(alias, {}, outputs) == [{"id": "named"}]


def test_the_clay_safety_net_ignores_unnamed_steps():
    params = tool_service.params_for_step("invoke_tool", {"action": "clay.crm.sync", "params": {}}, {},
                                          step_outputs=_STRAY)
    assert "records" not in params


def test_the_clay_safety_net_still_fills_the_output_read_from_a_named_step():
    outputs = {**_STRAY, "apollo_people_search": {"records": [{"email": "p@example.com"}]}}
    params = tool_service.params_for_step("invoke_tool", {"action": "clay.workflows.output.get", "params": {}}, {},
                                          step_outputs=outputs)
    assert params["records"] == [{"email": "p@example.com"}]


@pytest.mark.parametrize("action", ["clay.crm.sync", "clay.leads.push", "clay.enrichments.request"])
def test_the_clay_safety_net_never_fills_a_write_from_a_fixed_step(action):
    """Nexus ruling on ea923fae7: a write takes records only from a source the Play binds."""
    outputs = {**_STRAY, "apollo_people_search": {"records": [{"email": "p@example.com"}]}}
    params = tool_service.params_for_step("invoke_tool", {"action": action, "params": {}}, {}, step_outputs=outputs)
    assert "records" not in params


# --- pins ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("flag", [False, True])
def test_a_run_dispatch_write_always_takes_its_claim_so_never_logs_would_claim(flag):
    """``would_claim`` is logged only where no claim is taken; a run-dispatch write always claims."""
    ctx = SimpleNamespace(settings=SimpleNamespace(write_invoke_idempotency_enabled=flag))
    assert tool_service._write_takes_claim(ctx, "hubspot.contacts.update", run_dispatch_required=True) is True


def test_a_chat_write_with_the_flag_off_takes_no_claim():
    ctx = SimpleNamespace(settings=SimpleNamespace(write_invoke_idempotency_enabled=False))
    assert tool_service._write_takes_claim(ctx, "hubspot.contacts.update", run_dispatch_required=False) is False


class _Query:
    def __init__(self):
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        def call(*args, **_k):
            self.calls.append((name, *args))
            return self
        return call

    def execute(self):
        return SimpleNamespace(data=[])


def test_the_sweep_narrows_by_environment_before_its_limit():
    from app.workflows import execution_engine_runtime as rt

    query = _Query()
    rt.expire_stale_approval_gates(MagicMock(), query, "org-1", older_than="x", environment_name="staging", limit=5)
    names = [c[0] for c in query.calls]
    assert ("eq", "environment", "staging") in query.calls
    assert names.index("limit") > query.calls.index(("eq", "environment", "staging"))


def test_without_an_environment_the_sweep_takes_every_environment():
    from app.workflows import execution_engine_runtime as rt

    query = _Query()
    rt.expire_stale_approval_gates(MagicMock(), query, "org-1", older_than="x")
    assert not [c for c in query.calls if c[:2] == ("eq", "environment")]


# --- Nexus change 1 on ea923fae7: clay.leads.push takes no ambient data in a workflow run -------

def _clay_ctx(run_id):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from app.services.tool_types import ToolContext

    return ToolContext(settings=SimpleNamespace(disable_connectors=False), client=MagicMock(), org_id="org-1",
                       actor_id="user-1", connector_id="conn-clay", environment_name="production", run_id=run_id)


def _push(ctx, params):
    from unittest.mock import patch

    from app.services.clay_tools import CLAY_TOOL_EXECUTORS

    with patch("app.services.clay_tools.enforce_rate_limit"), \
            patch("app.services.clay_tools.resolve_clay_connector", return_value=("conn-clay", "key", {})), \
            patch("app.services.clay_tools.request_enrichment", return_value={"records_sent": 1}) as sent:
        try:
            return CLAY_TOOL_EXECUTORS["clay.leads.push"](ctx, params), sent
        except Exception as exc:  # noqa: BLE001
            return exc, sent


def test_leads_push_in_a_run_with_no_bound_records_sends_nothing():
    from app.services.tool_types import ToolValidationError

    ambient = {"upstream_outputs": {"read-1": {"records": [{"email": "other@x.com"}]}}, "play": "msp-enrichment"}
    result, sent = _push(_clay_ctx("run-1"), ambient)
    assert isinstance(result, ToolValidationError) and "named step" in str(result)
    sent.assert_not_called()


def test_control_leads_push_in_a_run_with_bound_records_sends_them():
    result, sent = _push(_clay_ctx("run-1"), {"records": [{"email": "a@b.com"}]})
    assert result.success and sent.call_args.kwargs["records"] == [{"email": "a@b.com"}]


def test_control_leads_push_outside_a_run_still_accepts_lead_fields():
    result, sent = _push(_clay_ctx(None), {"email": "a@b.com", "company": "Acme"})
    assert result.success and sent.call_args.kwargs["records"] == [{"email": "a@b.com", "company": "Acme"}]


def test_an_unknown_records_alias_is_reported_missing_at_save():
    """Nexus low on ea923fae7: only the named record aliases skip the missing-input check."""
    from app.workflows.binding_validation import missing_external_tool_inputs

    definition = {"steps": [{"type": "invoke_tool", "config": {"param_sources": {
        "records": "$stray_records", "more": "$enriched_records"}}}]}
    assert missing_external_tool_inputs(definition, {}) == ["stray_records"]
