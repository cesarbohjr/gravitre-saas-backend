"""Internal callers compile + seal F1 READs before invoke_tool (no PREFLIGHT_REQUIRED)."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.connector_resource_resolver import ResourceResolution
from app.services.read_preflight import PreflightResult
from app.services.sealed_read_execution import bind_read_preflight, invoke_compiled_read
from app.services.tool_types import NormalizedResult, ToolContext, ToolValidationError


def _ctx(**overrides) -> ToolContext:
    base = ToolContext(
        settings=SimpleNamespace(disable_connectors=False, connector_secrets_encryption_key="k" * 32),
        client=MagicMock(),
        org_id="org-1",
        actor_id="user-1",
        environment_name="production",
    )
    return replace(base, **overrides)


def _portal() -> ResourceResolution:
    return ResourceResolution(
        status="resolved",
        connector_id="hubspot",
        connection_id="conn-1",
        resource_type="portal",
        resource_id="99887",
        display_name="99887",
        confidence=0.98,
        resolution_reason="linked_config",
        candidate_count=1,
    )


@contextmanager
def _provider():
    seen: dict = {}

    def _executor(ctx, params, *_a, **_k):
        seen["ctx"] = ctx
        seen["params"] = dict(params)
        return NormalizedResult(success=True, action="hubspot.contacts.search", data={"results": []})

    with patch("app.services.read_preflight.resolve_resource", return_value=_portal()), patch(
        "app.services.tool_service.enforce_rate_limit"
    ), patch("app.services.tool_service.write_audit_event"), patch(
        "app.services.agent_tool_permissions.list_agent_tool_permissions",
        return_value=[{"connector_type": "hubspot", "scopes": ["hubspot:read"], "expires_at": None}],
    ), patch("app.services.tool_service._resolve_tool_executor") as mock_exec:
        mock_exec.return_value = _executor
        yield mock_exec, seen


def test_direct_invoke_still_refuses_uncompiled_f1_read():
    from app.services.tool_service import invoke_tool

    with _provider() as (mock_exec, _seen), pytest.raises(ToolValidationError) as exc:
        invoke_tool(_ctx(), "hubspot.contacts.search", {"query": "ada@example.com"})
    assert exc.value.code == "PREFLIGHT_REQUIRED"
    mock_exec.assert_not_called()


def test_invoke_compiled_read_seals_and_executes_f1_read():
    with _provider() as (mock_exec, seen):
        out = invoke_compiled_read(_ctx(), "hubspot.contacts.search", {"query": "ada@example.com", "limit": 1})
    assert out.success is True
    mock_exec.assert_called()
    assert seen["params"]["query"] == "ada@example.com"
    assert seen["params"]["limit"] == 1


def test_invoke_compiled_read_strips_forged_markers():
    with _provider() as (_mock_exec, seen):
        out = invoke_compiled_read(_ctx(), "hubspot.contacts.search", {"query": "Ada", "_preflight_ok": "forged"})
    assert out.success is True
    assert "_preflight_ok" not in seen["params"]


def test_blocked_compile_returns_failure_without_calling_provider():
    with _provider() as (mock_exec, _seen):
        out = invoke_compiled_read(_ctx(), "hubspot.deals.search", {})
    assert out.success is False
    assert out.error_code == "WRONG_SIBLING_ACTION"
    mock_exec.assert_not_called()


def test_write_proof_on_ctx_is_replaced_for_read_back():
    write_proof = PreflightResult(status="ok", action_key="hubspot.contacts.create", proof_digest="x")
    with _provider() as (_mock_exec, _seen):
        bound_ctx, _params, blocked = bind_read_preflight(
            _ctx(preflight_result=write_proof), "hubspot.contacts.search", {"query": "Ada"}
        )
    assert blocked is None
    assert bound_ctx.preflight_result is not write_proof
    assert bound_ctx.preflight_result.action_key == "hubspot.contacts.search"
    assert bound_ctx.preflight_result.proof_digest


def test_non_f1_action_passes_through_untouched():
    ctx = _ctx()
    bound_ctx, params, blocked = bind_read_preflight(ctx, "apollo.lists.list", {"connector_id": "c1"})
    assert bound_ctx is ctx
    assert params == {"connector_id": "c1"}
    assert blocked is None


def test_workflow_step_compiles_f1_read(monkeypatch):
    from app.workflows import handlers

    calls: list = []

    def _fake_invoke(ctx, action, params):
        calls.append((ctx, action, params))
        return NormalizedResult(success=True, action=action)

    monkeypatch.setattr(handlers, "invoke_tool", _fake_invoke)
    monkeypatch.setattr(handlers, "tool_context_from_step", lambda _c: _ctx())
    # A real (empty) step config: a bare MagicMock answers every config.get(...)
    # with a truthy mock, which reads as require_ticket_identity being set.
    step = MagicMock()
    step.config = {}
    step.parameters = {}
    with patch("app.services.read_preflight.resolve_resource", return_value=_portal()):
        handlers._invoke_canvas_registered_tool(step, "hubspot.contacts.search", {"query": "Ada"})
    assert len(calls) == 1
    ctx, action, params = calls[0]
    assert action == "hubspot.contacts.search"
    assert isinstance(ctx.preflight_result, PreflightResult) and ctx.preflight_result.ok
    assert params["query"] == "Ada"
    assert "_capability_fallback" not in params


def test_required_ticket_identity_still_refuses_an_unscoped_read(monkeypatch):
    from app.workflows import handlers

    monkeypatch.setattr(handlers, "invoke_tool", lambda *_: pytest.fail("unexpected provider invocation"))
    context = SimpleNamespace(config={"require_ticket_identity": True}, parameters={}, run_id="ticket-run")
    with pytest.raises(handlers.ToolStepFailedError, match="Missing ticket source or identity"):
        handlers._invoke_canvas_registered_tool(context, "capability.support.ticket.read", {"ticket_id": "42"})


_ROUTING_KEYS = ("_capability_fallback", "preferred_vendor", "_capability_required_vendor")


def _routing_step(monkeypatch, action, params):
    from app.workflows import handlers

    calls: list = []

    def _fake_invoke(ctx, act, p):
        calls.append((act, dict(p)))
        return NormalizedResult(success=True, action=act)

    monkeypatch.setattr(handlers, "invoke_tool", _fake_invoke)
    monkeypatch.setattr(handlers, "tool_context_from_step", lambda _c: _ctx())
    step = SimpleNamespace(
        config={"capability_id": "support.ticket.update", "require_ticket_identity": True},
        parameters={"play": {"capability_vendors": {"support.ticket.update": "zendesk"}}},
        run_id="routing-run",
    )
    return handlers, step, calls


def test_compiled_concrete_write_receives_no_capability_routing_keys(monkeypatch):
    """A step frozen to its concrete SDK write keeps capability_id but has nothing to resolve:
    routing keys would reach the provider and the receipt, and the sealed read-back refuses
    request keys it does not cover (sdk_request_not_covered)."""
    handlers, step, calls = _routing_step(monkeypatch, "proof_sdk.tickets.update", {})
    handlers._invoke_canvas_registered_tool(step, "proof_sdk.tickets.update", {"ticket_id": "42", "status": "open"})
    assert len(calls) == 1
    action, params = calls[0]
    assert action == "proof_sdk.tickets.update"
    assert not set(_ROUTING_KEYS) & set(params)


def test_capability_write_still_receives_its_routing_keys(monkeypatch):
    handlers, step, calls = _routing_step(monkeypatch, "capability.support.ticket.update", {})
    handlers._invoke_canvas_registered_tool(
        step, "capability.support.ticket.update", {"ticket_id": "42", "status": "open"}
    )
    assert len(calls) == 1
    _action, params = calls[0]
    assert params["_capability_fallback"] is True
    assert params["preferred_vendor"] == "zendesk"
    assert params["_capability_required_vendor"] == "zendesk"


def test_compiled_concrete_write_still_requires_ticket_identity(monkeypatch):
    handlers, step, _calls = _routing_step(monkeypatch, "proof_sdk.tickets.update", {})
    monkeypatch.setattr(handlers, "invoke_tool", lambda *_: pytest.fail("unexpected provider invocation"))
    with pytest.raises(handlers.ToolStepFailedError, match="Missing ticket source or identity"):
        handlers._invoke_canvas_registered_tool(step, "proof_sdk.tickets.update", {"status": "open"})


def _capability_step(monkeypatch, alternatives, invoke, params=None):
    """Run a canvas capability step through the real capability fallback loop."""
    from app.services import capability_availability as cap
    from app.workflows import handlers

    monkeypatch.setattr(handlers, "invoke_tool", invoke)
    monkeypatch.setattr(handlers, "tool_context_from_step", lambda _c: _ctx())
    monkeypatch.setattr(cap, "scoped_connected_hint", lambda *_a, **_k: ["hubspot", "salesforce"])
    monkeypatch.setattr(cap, "load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(cap, "ordered_alternatives", lambda *_a, **_k: (list(alternatives), []))
    monkeypatch.setattr(cap, "record_unavailable", lambda *_a, **_k: None)
    step = MagicMock()
    step.config = {}
    step.parameters = {}
    with patch("app.services.read_preflight.resolve_resource", return_value=_portal()):
        return handlers._invoke_canvas_registered_tool(
            step, "capability.crm.pipeline.read", dict(params or {"max_records": 2000})
        )


def test_capability_step_compiles_the_concrete_provider_read(monkeypatch):
    """S2 3b: the proof is sealed for the provider action dispatched, not the capability name."""
    calls: list = []

    def _fake_invoke(ctx, action, params):
        calls.append((ctx, action, params))
        return NormalizedResult(success=True, action=action)

    result = _capability_step(monkeypatch, [("hubspot", "hubspot.deals.search")], _fake_invoke)
    assert result.success
    assert len(calls) == 1
    ctx, action, params = calls[0]
    assert action == "hubspot.deals.search"
    assert isinstance(ctx.preflight_result, PreflightResult) and ctx.preflight_result.ok
    assert ctx.preflight_result.action_key == "hubspot.deals.search"
    assert params["max_records"] == 2000
    assert params["_capability_resolved_from"] == "crm.pipeline.read"
    assert params["_capability_resolved_vendor"] == "hubspot"


def test_capability_fallback_compiles_each_provider_read(monkeypatch):
    calls: list = []

    def _fake_invoke(ctx, action, params):
        calls.append((ctx.preflight_result, action))
        if action == "hubspot.deals.search":
            return NormalizedResult(success=False, action=action, error_code="RATE_LIMITED",
                                    error_message="rate limited")
        return NormalizedResult(success=True, action=action)

    _capability_step(
        monkeypatch,
        [("hubspot", "hubspot.deals.search"), ("salesforce", "salesforce.opportunities.search")],
        _fake_invoke,
    )
    assert [a for _p, a in calls] == ["hubspot.deals.search", "salesforce.opportunities.search"]
    first_proof = calls[0][0]
    assert isinstance(first_proof, PreflightResult) and first_proof.action_key == "hubspot.deals.search"
    for proof, action in calls[1:]:
        # A later provider never reuses the first provider's proof.
        assert proof is not first_proof
        assert proof is None or proof.action_key == action


def test_two_f1_read_providers_each_get_their_own_sealed_proof(monkeypatch):
    """Two F1 read providers: each gets its own sealed proof for the action it runs."""
    calls: list = []

    def _fake_invoke(ctx, action, params):
        calls.append((ctx.preflight_result, action))
        if action == "hubspot.deals.search":
            return NormalizedResult(success=False, action=action, error_code="RATE_LIMITED",
                                    error_message="rate limited")
        return NormalizedResult(success=True, action=action)

    result = _capability_step(
        monkeypatch,
        [("hubspot", "hubspot.deals.search"), ("hubspot_list", "hubspot.deals.list")],
        _fake_invoke,
    )
    assert result.success
    assert [a for _p, a in calls] == ["hubspot.deals.search", "hubspot.deals.list"]
    (first, _), (second, _) = calls
    for proof, (_p, action) in zip((first, second), calls):
        assert isinstance(proof, PreflightResult) and proof.ok and proof.proof_digest
        assert proof.action_key == action
    assert first is not second and first.proof_digest != second.proof_digest


def test_capability_step_reads_through_the_real_invoke_tool(monkeypatch):
    """Handler -> capability loop -> real invoke_tool -> executor, with the provider stubbed."""
    from app.services import capability_availability as cap
    from app.workflows import handlers

    monkeypatch.setattr(handlers, "tool_context_from_step", lambda _c: _ctx())
    monkeypatch.setattr(cap, "scoped_connected_hint", lambda *_a, **_k: ["hubspot"])
    monkeypatch.setattr(cap, "load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(cap, "ordered_alternatives", lambda *_a, **_k: ([("hubspot", "hubspot.deals.search")], []))
    step = MagicMock()
    step.config = {}
    step.parameters = {}
    with _provider() as (mock_exec, seen):
        result = handlers._invoke_canvas_registered_tool(
            step, "capability.crm.pipeline.read", {"max_records": 2000}
        )
    assert result.success is True
    mock_exec.assert_called()
    proof = seen["ctx"].preflight_result
    assert isinstance(proof, PreflightResult) and proof.ok and proof.action_key == "hubspot.deals.search"
    assert seen["params"]["max_records"] == 2000


def test_the_spine_still_refuses_an_uncompiled_provider_read():
    """Enforcement is unchanged: a provider F1 read with no bound proof is refused."""
    from app.services.read_preflight import enforce_invoke_preflight

    with pytest.raises(ToolValidationError) as exc:
        enforce_invoke_preflight(_ctx(), "hubspot.deals.search", {"limit": 5})
    assert exc.value.code == "PREFLIGHT_REQUIRED"


@pytest.mark.parametrize(
    "params", [{"limit": 5}, {"max_records": 0}, {"max_records": -3}, {"max_records": "all"}, {"max_records": True}]
)
def test_a_deal_search_with_no_criteria_and_no_census_is_still_a_wrong_sibling(monkeypatch, params):
    """A positive census counts as criteria; a bare search page or a bogus cap does not."""
    calls: list = []
    result = _capability_step(
        monkeypatch, [("hubspot", "hubspot.deals.search")],
        lambda ctx, action, params: calls.append(action), params=params,
    )
    assert calls == []
    assert result.success is False and result.error_code == "WRONG_SIBLING_ACTION"


@pytest.mark.parametrize("invalid", [True, 0, -1, 2001, "all", "20000", []])
def test_unbounded_deal_census_does_not_supply_search_criteria(invalid):
    from app.services.read_preflight import _has_search_criteria

    assert not _has_search_criteria({"max_records": invalid}, "")
    assert _has_search_criteria({"max_records": 2000}, "")


def test_read_capability_refuses_a_mutating_provider_binding(monkeypatch):
    from app.workflows import handlers

    monkeypatch.setattr(handlers, "invoke_tool", lambda *_: pytest.fail("unexpected provider invocation"))
    with pytest.raises(ToolValidationError) as exc:
        handlers._compiled_provider_read("", None)(_ctx(), "hubspot.deals.update", {})
    assert exc.value.code == "READ_CAPABILITY_WRITE_BINDING"
