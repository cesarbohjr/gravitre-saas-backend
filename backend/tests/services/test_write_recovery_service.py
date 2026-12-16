"""Recovery never resends writes and only settles uncertain tenant-owned claims."""
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.services.outcome_reconciliation import ReconciliationResult
from app.services.write_recovery_service import recover_uncertain_write


def _ctx(status="uncertain", action="hubspot.contacts.create"):
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        {"status": status, "invoke_action": action, "original_args": {"email": "a@example.test", "_gravitre_recovery_environment": "staging"}, "connector_id": "connector-1", "recovery_lease_token": "lease-1"}
    ]
    client.rpc.return_value.execute.return_value.data = {"outcome": "reconciled"}
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data[0]["recovery_lease_expires_at"] = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data[0]["recovery_context_bound_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    return SimpleNamespace(client=client, org_id="org-1", connector_id="connector-1", environment_name="staging")


def _recover(ctx):
    return recover_uncertain_write(
        ctx=ctx, idempotency_key="chat:key",
        invoke_action="hubspot.contacts.create", original_args={"email": "a@example.test", "_gravitre_recovery_environment": "staging"},
        recovery_lease_token="lease-1",
    )


@pytest.mark.parametrize("expiry", [None, "invalid", "2026-01-01T00:00:00", "2000-01-01T00:00:00Z"])
def test_expired_or_unverifiable_lease_never_reads_provider(expiry):
    ctx = _ctx()
    row = ctx.client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data[0]
    row["recovery_lease_expires_at"] = expiry
    with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
        outcome = _recover(ctx)
    assert outcome.state == "rejected"
    assert outcome.detail == "recovery_lease_expired_or_invalid"
    readback.assert_not_called()
    ctx.client.rpc.assert_not_called()


def test_applied_provider_effect_is_persisted_without_write_dispatch():
    ctx = _ctx()
    with patch("app.services.write_recovery_service.reconcile_uncertain_write",
               return_value=ReconciliationResult("applied", "found_by_email", "contact-1",
                                                 evidence={"verified": True})) as readback:
        outcome = _recover(ctx)
    assert outcome.state == "completed"
    readback.assert_called_once()
    assert readback.call_args.kwargs["confirm_sealed_values"] is True
    assert readback.call_args.kwargs["created_not_before"]
    args = ctx.client.rpc.call_args.args
    assert args[0] == "settle_leased_write_recovery"
    assert args[1]["p_lease_token"] == "lease-1"
    assert args[1]["p_status"] == "completed"
    assert args[1]["p_result"]["verification"]["state"] == "applied"


def test_unknown_outcome_stays_blocked_without_database_transition():
    ctx = _ctx()
    with patch("app.services.write_recovery_service.reconcile_uncertain_write",
               return_value=ReconciliationResult("unknown", "no_lookup_action")):
        assert _recover(ctx).state == "unknown"
    ctx.client.rpc.assert_not_called()


def test_wrong_action_or_non_uncertain_claim_never_reads_provider():
    for status, action in [("completed", "hubspot.contacts.create"), ("uncertain", "slack.post_message")]:
        ctx = _ctx(status, action)
        with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
            assert _recover(ctx).state == "rejected"
            readback.assert_not_called()
        ctx.client.rpc.assert_not_called()


def test_authoritative_absence_is_recorded_as_failed_not_replayed():
    ctx = _ctx()
    with patch("app.services.write_recovery_service.reconcile_uncertain_write",
               return_value=ReconciliationResult(
                   "not_applied", "no_record_with_email",
                   evidence={"authoritative_absence": True, "verified": True},
               )):
        assert _recover(ctx).state == "not_applied"
    assert ctx.client.rpc.call_args.args[1]["p_status"] == "failed"


def test_concurrent_recovery_state_change_is_not_reported_as_success():
    ctx = _ctx()
    ctx.client.rpc.return_value.execute.return_value.data = {"outcome": "rejected", "reason": "not_uncertain"}
    with patch("app.services.write_recovery_service.reconcile_uncertain_write",
               return_value=ReconciliationResult("applied", "found_by_email", "contact-1",
                                                 evidence={"verified": True})):
        assert _recover(ctx).state == "rejected"


def test_recovery_without_durable_original_context_never_reads_provider():
    ctx = _ctx()
    ctx.client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        {"status": "uncertain", "invoke_action": "hubspot.contacts.create",
         "recovery_lease_token": "lease-1"}
    ]
    with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
        assert _recover(ctx).state == "unknown"
        readback.assert_not_called()
    ctx.client.rpc.assert_not_called()


def test_connector_mismatch_never_reads_provider():
    ctx = _ctx()
    ctx.connector_id = "other-connector"
    with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
        assert _recover(ctx).state == "rejected"
        readback.assert_not_called()
    ctx.client.rpc.assert_not_called()


def test_unleased_recovery_cannot_read_provider_or_ledger():
    """No recovery authority is granted by knowing an org/key/connector."""
    ctx = _ctx()
    with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
        outcome = recover_uncertain_write(
            ctx=ctx,
            idempotency_key="chat:key",
            invoke_action="hubspot.contacts.create",
            original_args={"email": "a@example.test", "_gravitre_recovery_environment": "staging"},
            recovery_lease_token=None,
        )
    assert outcome.state == "rejected"
    assert outcome.detail == "recovery_lease_required"
    ctx.client.table.assert_not_called()
    ctx.client.rpc.assert_not_called()
    readback.assert_not_called()


def test_stale_recovery_lease_never_reads_provider_or_settles():
    ctx = _ctx()
    ctx.client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        {
            "status": "uncertain",
            "invoke_action": "hubspot.contacts.create",
            "original_args": {"email": "a@example.test", "_gravitre_recovery_environment": "staging"},
            "connector_id": "connector-1",
            "recovery_lease_token": "newer-fenced-lease",
        },
    ]
    with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
        outcome = _recover(ctx)
    assert outcome.state == "rejected"
    assert outcome.detail == "recovery_lease_mismatch"
    readback.assert_not_called()
    ctx.client.rpc.assert_not_called()


def test_unverified_negative_provider_readback_keeps_claim_uncertain():
    ctx = _ctx()
    with patch("app.services.write_recovery_service.reconcile_uncertain_write",
               return_value=ReconciliationResult(
                   "not_applied", "no_record_with_email",
                   evidence={"verified": False, "method": "generic_list"},
               )) as readback:
        result = _recover(ctx)
    assert result.state == "unknown"
    assert result.detail == "absence_not_authoritative"
    readback.assert_called_once()
    ctx.client.rpc.assert_not_called()


@pytest.mark.parametrize("provider_applied", [False, True])
def test_committed_dispatch_negative_readback_cannot_unlock_retry(provider_applied):
    ctx = _ctx()
    row = ctx.client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data[0]
    row.update({"dispatch_claim_generation": 7, "claim_generation": 7})
    observation = ReconciliationResult(
        "applied" if provider_applied else "not_applied",
        "independent_readback",
        resource_id="verified-contact" if provider_applied else None,
        evidence={"verified": True, "authoritative_absence": not provider_applied},
    )
    with patch("app.services.write_recovery_service.reconcile_uncertain_write",
               return_value=observation):
        result = _recover(ctx)
    if provider_applied:
        assert result.state == "completed"
        assert ctx.client.rpc.call_args.args[1]["p_status"] == "completed"
    else:
        assert result.state == "unknown"
        assert result.detail == "committed_dispatch_non_delivery_unproven"
        ctx.client.rpc.assert_not_called()


def test_run_owned_receipt_does_not_reach_generic_provider_readback():
    ctx = _ctx()
    row = ctx.client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data[0]
    row["authority_run_id"] = "run-1"
    with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
        assert _recover(ctx).detail == "run_owned_recovery"
    readback.assert_not_called()
    ctx.client.rpc.assert_not_called()


@pytest.mark.parametrize("args,detail", [
    ({"email": "a@example.test"}, "persisted_recovery_environment_missing"),
    ({"email": "a@example.test", "_gravitre_recovery_environment": "staging", "connectorId": "wrong"}, "connector_identity_mismatch"),
    ({"email": "a@example.test", "_gravitre_recovery_environment": "production"}, "connector_environment_mismatch"),
    ({"email": "a@example.test", "_gravitre_recovery_environment": "staging", "password": "[REDACTED]"}, "redacted_recovery_context"),
    ({"email": "a@example.test", "_gravitre_recovery_environment": "staging", "connector_id": "wrong-connector"}, "connector_identity_mismatch"),
    ({"email": "a@example.test", "_gravitre_recovery_environment": "staging", "_approved_measurement_source": {}}, "governed_source_requires_run_recovery"),
])
def test_invalid_sealed_recovery_source_never_reads_provider(args, detail):
    ctx = _ctx()
    row = ctx.client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data[0]
    row["original_args"] = args
    with patch("app.services.write_recovery_service.reconcile_uncertain_write") as readback:
        result = recover_uncertain_write(ctx=ctx, idempotency_key="chat:key",
            invoke_action="hubspot.contacts.create", original_args=args, recovery_lease_token="lease-1")
    assert result.detail == detail
    readback.assert_not_called()
    ctx.client.rpc.assert_not_called()
