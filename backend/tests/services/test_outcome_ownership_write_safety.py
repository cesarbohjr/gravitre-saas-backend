"""Outcome Ownership: ambiguous writes are reconciled, never blindly replayed."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services import outcome_reconciliation as recon
from app.services.outcome_verification import is_write_action
from app.services.tool_service import invoke_tool, is_ambiguous_delivery_failure
from app.services.tool_types import (
    NormalizedResult,
    ToolContext,
    ToolOutcomeUncertainError,
)


@pytest.fixture
def tool_ctx() -> ToolContext:
    settings = SimpleNamespace(
        disable_connectors=False,
        connector_secrets_encryption_key="k" * 32,
        private_connector_runtime_enabled=True,
    )
    return ToolContext(
        settings=settings,
        client=MagicMock(),
        org_id="org-1",
        actor_id="user-1",
        connector_id="qa-slack-connector",
        run_id="run-1",
        step_id="step-1",
        step_type="slack_post_message",
    )


def _invoke_with(tool_ctx: ToolContext, action: str, impl):
    with patch("app.services.write_preflight.enforce_invoke_write_preflight", side_effect=lambda _c, _a, p: p), patch(
        "app.services.read_preflight.enforce_invoke_preflight", side_effect=lambda _c, _a, p: p
    ):
        # Exercise the provider/outcome branch with an explicitly fenced test
        # reservation; never disable the production durable-write guard.
        from app.services.write_invoke_idempotency import WriteClaimResult, WriteFinalizeResult
        with patch("app.services.write_invoke_idempotency.claim_write_invoke",
                   return_value=WriteClaimResult(outcome="claimed", claim_token="test-fence", claim_generation=1)), patch(
            "app.services.write_invoke_idempotency.bind_write_recovery_context",
            return_value=True
        ) as bind_context, patch(
            "app.services.write_invoke_idempotency.finalize_write_invoke",
            return_value=WriteFinalizeResult(outcome="finalized")
        ):
            with patch("app.services.tool_service._TOOL_REGISTRY", {action: impl}):
                with patch("app.services.tool_service.write_audit_event"):
                    with patch("app.services.tool_service.time.sleep"):
                        result = invoke_tool(tool_ctx, action, {})
                        if is_write_action(action):
                            bind_context.assert_called_once()
                            assert bind_context.call_args.kwargs["connector_id"] == "qa-slack-connector"
                        else:
                            bind_context.assert_not_called()
                        return result


def test_write_timeout_is_not_retried_and_reports_uncertain(tool_ctx: ToolContext) -> None:
    assert is_write_action("slack.post_message")
    calls = {"n": 0}

    def times_out(*_a, **_k):
        calls["n"] += 1
        raise httpx.ReadTimeout("read timed out")

    result = _invoke_with(tool_ctx, "slack.post_message", times_out)
    assert calls["n"] == 1, "a write that may have landed must not be replayed"
    assert result.success is False
    assert result.error_code == "outcome_uncertain"


def test_write_connect_error_is_not_retried_under_durable_claim(tool_ctx: ToolContext) -> None:
    calls = {"n": 0}

    def flaky(*_a, **_k):
        calls["n"] += 1
        raise httpx.ConnectError("connection refused")

    result = _invoke_with(tool_ctx, "slack.post_message", flaky)
    assert calls["n"] == 1, "one fenced claim must never resend a provider write"
    assert result.success is False


def test_read_timeout_still_retries(tool_ctx: ToolContext) -> None:
    action = next(a for a in ("hubspot.contacts.search", "hubspot.contacts.get", "slack.channels.list") if not is_write_action(a))
    calls = {"n": 0}

    def flaky(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("read timed out")
        return NormalizedResult(success=True, action=action, data={"results": []})

    result = _invoke_with(tool_ctx, action, flaky)
    assert result.success is True
    assert calls["n"] == 2


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (httpx.ReadTimeout("t"), True),
        (TimeoutError(), True),
        (httpx.ConnectError("connection refused"), False),
        (ToolOutcomeUncertainError("x"), True),
        (ValueError("bad input"), False),
    ],
)
def test_ambiguous_delivery_classification(exc: BaseException, expected: bool) -> None:
    assert is_ambiguous_delivery_failure(exc) is expected


def test_registry_maps_write_timeout_to_uncertain_payload() -> None:
    from app.services.tool_registry import _settle_write_payload

    payload = asyncio.run(
        _settle_write_payload(
            SimpleNamespace(client=None, org_id="o", settings=None),
            tool="hubspot_contacts_create",
            action="slack.post_message",
            params={},
            payload={"success": False, "error": "no response", "error_code": "connector_timeout"},
            verify=False,
        )
    )
    assert payload["error_code"] == "outcome_uncertain"
    assert payload["requires_reconciliation"] is True


def test_registry_attaches_receipt_evidence_to_successful_send() -> None:
    from app.services.tool_registry import _settle_write_payload

    payload = asyncio.run(
        _settle_write_payload(
            SimpleNamespace(client=None, org_id="o", settings=None),
            tool="slack_post_message",
            action="slack.post_message",
            params={"channel": "#g", "message": "hi"},
            payload={"success": True, "result": {"ok": True, "ts": "1700.1", "channel": "C1"}},
            verify=True,
        )
    )
    assert payload["outcome_verified"] is True
    assert payload["verification"]["method"] == "provider_receipt"


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------


def _lookup_ctx():
    return SimpleNamespace(connector_id="c1")


def test_reconcile_finds_created_record_by_natural_key(monkeypatch) -> None:
    monkeypatch.setattr(recon, "_registered", lambda a: a if a.endswith(".search") else None)
    monkeypatch.setattr(
        "app.services.sealed_read_execution.invoke_compiled_read",
        lambda ctx, action, params: SimpleNamespace(
            success=True, data={"results": [{"id": "42", "properties": {"email": "a@b.co"}}]}
        ),
    )
    out = recon.reconcile_uncertain_write(
        ctx=_lookup_ctx(),
        invoke_action="hubspot.contacts.create",
        args={"properties": {"email": "A@b.co"}},
    )
    assert out.state == "applied"
    assert out.resource_id == "42"
    assert out.evidence["method"] == "reconcile_lookup"
    assert "expected" not in out.as_dict()["evidence"]
    assert "observed" not in out.as_dict()["evidence"]


def test_reconcile_empty_filtered_search_is_inconclusive(monkeypatch) -> None:
    monkeypatch.setattr(recon, "_registered", lambda a: a if a.endswith(".search") else None)
    monkeypatch.setattr(
        "app.services.sealed_read_execution.invoke_compiled_read",
        lambda ctx, action, params: SimpleNamespace(success=True, data={"results": []}),
    )
    out = recon.reconcile_uncertain_write(
        ctx=_lookup_ctx(), invoke_action="hubspot.contacts.create", args={"email": "new@b.co"}
    )
    assert out.state == "unknown"
    assert out.detail == "empty_lookup_not_authoritative"
    assert out.evidence.get("authoritative_absence") is not True


def test_reconcile_unfiltered_page_without_record_is_not_proof(monkeypatch) -> None:
    monkeypatch.setattr(recon, "_registered", lambda a: a if a.endswith(".list") else None)
    monkeypatch.setattr(
        "app.services.sealed_read_execution.invoke_compiled_read",
        lambda ctx, action, params: SimpleNamespace(
            success=True, data={"results": [{"id": "1", "email": "someone@else.co"}]}
        ),
    )
    out = recon.reconcile_uncertain_write(
        ctx=_lookup_ctx(), invoke_action="hubspot.contacts.create", args={"email": "new@b.co"}
    )
    assert out.state == "unknown"


def test_reconcile_without_natural_key_is_unknown() -> None:
    out = recon.reconcile_uncertain_write(
        ctx=_lookup_ctx(), invoke_action="hubspot.notes.create", args={"body": "x"}
    )
    assert out.state == "unknown"


def _http_error(status: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://slack.com/api/chat.postMessage")
    return httpx.HTTPStatusError(f"Server error '{status}'", request=req, response=httpx.Response(status, request=req))


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_write_5xx_after_commit_is_not_replayed(tool_ctx: ToolContext, status: int) -> None:
    """A provider that commits and then returns 5xx must not get a second write."""
    calls = {"n": 0}

    def commits_then_fails(*_a, **_k):
        calls["n"] += 1
        raise _http_error(status)

    result = _invoke_with(tool_ctx, "slack.post_message", commits_then_fails)
    assert calls["n"] == 1
    assert result.success is False
    assert result.error_code == "outcome_uncertain"


def test_write_unknown_transient_error_is_not_retried(tool_ctx: ToolContext) -> None:
    from app.services.tool_types import ToolError

    calls = {"n": 0}

    def odd(*_a, **_k):
        calls["n"] += 1
        raise ToolError("provider hiccup", code="channel_not_found_temporarily")

    _invoke_with(tool_ctx, "slack.post_message", odd)
    assert calls["n"] == 1


def test_write_rate_limit_is_not_retried_under_durable_claim(tool_ctx: ToolContext) -> None:
    from app.services.tool_types import ToolRateLimitedError

    calls = {"n": 0}

    def limited(*_a, **_k):
        calls["n"] += 1
        raise ToolRateLimitedError("429")

    result = _invoke_with(tool_ctx, "slack.post_message", limited)
    assert calls["n"] == 1
    assert result.success is False


def test_read_5xx_still_retries(tool_ctx: ToolContext) -> None:
    action = next(a for a in ("hubspot.contacts.search", "slack.channels.list") if not is_write_action(a))
    calls = {"n": 0}

    def flaky(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectTimeout("timed out")
        return NormalizedResult(success=True, action=action, data={"results": []})

    result = _invoke_with(tool_ctx, action, flaky)
    assert result.success is True and calls["n"] == 2


@pytest.mark.parametrize(("payload", "detail"), [
    ({"results": [{"id": "42", "email": "team@example.test"},
                  {"id": "43", "email": "team@example.test"}]}, "matching_records_ambiguous"),
    ({"results": [{"email": "team@example.test", "owner": {"id": "owner-1"}}]}, "matching_records_ambiguous"),
    ({"results": [{"id": "42", "properties": {"email": "team@example.test", "hs_object_id": "43"}}]},
     "matching_records_ambiguous"),
    ({"results": [{"id": "42", "email": "team@example.test"}], "paging": {"next": {"after": "2"}}},
     "matching_page_is_partial"),
    ({"results": [{"id": "42", "email": "team@example.test"}], "total": 2}, "matching_page_is_partial"),
    ({"results": [], "query": {"id": "query-1", "email": "team@example.test"}}, "empty_lookup_not_authoritative"),
])
def test_recovery_lookup_requires_one_concrete_record(monkeypatch, payload, detail):
    monkeypatch.setattr(recon, "_registered", lambda a: a if a.endswith(".search") else None)
    monkeypatch.setattr(
        "app.services.sealed_read_execution.invoke_compiled_read",
        lambda *a: SimpleNamespace(success=True, data=payload),
    )
    result = recon.reconcile_uncertain_write(
        ctx=_lookup_ctx(), invoke_action="hubspot.contacts.create", args={"email": "team@example.test"},
    )
    assert (result.state, result.detail, result.resource_id) == ("unknown", detail, None)
    assert not result.evidence.get("verified")
    assert not result.evidence.get("authoritative_absence")


@pytest.mark.parametrize("extra", [{}, {"firstname": "Older value"}, {"firstname": "Reviewed name"}])
def test_natural_key_only_identifies_candidate_for_postcondition_readback(monkeypatch, extra):
    monkeypatch.setattr(recon, "_registered", lambda a: a if a.endswith(".search") else None)
    monkeypatch.setattr(
        "app.services.sealed_read_execution.invoke_compiled_read",
        lambda *a: SimpleNamespace(
            success=True, data={"results": [{"id": "42", "email": "team@example.test", **extra}]}
        ),
    )
    out = recon.reconcile_uncertain_write(
        ctx=_lookup_ctx(), invoke_action="hubspot.contacts.create",
        args={"email": "team@example.test", "firstname": "Reviewed name"},
    )
    if extra.get("firstname") == "Reviewed name":
        assert out.state == "applied"
        assert out.resource_id == "42"
    else:
        assert out.state == "unknown"
        assert out.detail == "matching_record_postconditions_unproven"
        assert not out.evidence.get("verified")


@pytest.mark.parametrize(
    ("sealed_id", "returned_id", "connector_id", "expected_state"),
    [
        ("42", "42", "original", "applied"),
        ("42", "other", "original", "unknown"),
        (None, "42", "original", "unknown"),
        ("42", "42", None, "unknown"),
    ],
)
def test_scoped_batch_recovery_never_uses_natural_key_search(
    monkeypatch, sealed_id, returned_id, connector_id, expected_state,
):
    ctx = SimpleNamespace(connector_id=connector_id, batch_environment_id="original-env")
    calls = []

    def get_exact(context, action, params):
        calls.append(action)
        assert context.batch_environment_id == "original-env"
        assert action == "hubspot.contacts.get"
        assert params["connector_id"] == "original"
        assert "42" in params.values()
        return SimpleNamespace(
            success=True, data={"id": returned_id, "properties": {"email": "private@example.test"}},
        )

    monkeypatch.setattr(recon, "_registered", lambda a: a if a.endswith((".get", ".search")) else None)
    monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", get_exact)
    result = recon.reconcile_uncertain_write(
        ctx=ctx, invoke_action="hubspot.contacts.create",
        args={"email": "private@example.test"}, sealed_record_id=sealed_id,
    )
    assert result.state == expected_state
    assert bool(calls) is bool(sealed_id and connector_id)
    assert "private@example.test" not in repr(result.as_dict())


def test_scoped_batch_readback_does_not_keep_mismatched_values(monkeypatch):
    ctx = SimpleNamespace(connector_id="original", batch_environment_id="original-env")
    monkeypatch.setattr(recon, "_registered", lambda a: a if a.endswith(".get") else None)
    monkeypatch.setattr(
        "app.services.sealed_read_execution.invoke_compiled_read",
        lambda *args: SimpleNamespace(
            success=True, data={"id": "42", "properties": {"email": "observed@example.test"}},
        ),
    )
    result = recon.reconcile_uncertain_write(
        ctx=ctx, invoke_action="hubspot.contacts.create",
        args={"email": "expected@example.test"}, sealed_record_id="42",
    )
    assert result.state == "unknown"
    assert result.detail == "record_field_mismatch_not_authoritative"
    assert not ({"expected", "observed"} & result.evidence.keys())
