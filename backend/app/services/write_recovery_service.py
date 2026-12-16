"""Explicit, fail-closed recovery of an uncertain provider write.

Recovery is a separate operator/worker action, never an implicit retry in
invoke_tool. Readback must be performed using the original connector context.
The database CAS transition prevents concurrent recovery workers from
overwriting a newly changed ledger state.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from app.services.outcome_reconciliation import reconcile_uncertain_write

RecoveryState = Literal["completed", "not_applied", "unknown", "rejected", "error"]


@dataclass(frozen=True)
class RecoveryResult:
    state: RecoveryState
    detail: str


def _contains_redaction(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_contains_redaction(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_redaction(item) for item in value)
    return value == "[REDACTED]"


def recover_uncertain_write(
    *,
    ctx: Any,
    idempotency_key: str,
    invoke_action: str,
    original_args: dict[str, Any],
    recovery_lease_token: str | None = None,
) -> RecoveryResult:
    """Read provider state and durably settle one *already uncertain* claim.

    This does not dispatch a write. A verified absence moves the claim to
    failed, where a subsequent *separately authorized* invocation can claim
    it. An inconclusive read leaves the claim uncertain and blocked.
    """
    if not idempotency_key or not invoke_action or not isinstance(original_args, dict):
        return RecoveryResult("rejected", "missing_recovery_identity")
    if not getattr(ctx, "org_id", None) or getattr(ctx, "client", None) is None:
        return RecoveryResult("rejected", "missing_tenant_or_ledger")
    # Readback itself is a privileged, tenant-connector-scoped operation.
    # Require a recovery lease before consulting provider state; a caller
    # without a fenced lease must not initiate an independent provider read.
    if not recovery_lease_token:
        return RecoveryResult("rejected", "recovery_lease_required")
    try:
        response = (
            ctx.client.table("write_invoke_idempotency")
            .select("*")
            .eq("org_id", ctx.org_id)
            .eq("idempotency_key", idempotency_key)
            .limit(1)
            .execute()
        )
        rows = response.data if isinstance(response.data, list) else []
        if len(rows) != 1 or rows[0].get("status") != "uncertain":
            return RecoveryResult("rejected", "ledger_not_uncertain")
        if rows[0].get("invoke_action") != invoke_action:
            return RecoveryResult("rejected", "action_mismatch")
        # Newer development owns run-bound receipts and their continuation.
        # A background generic worker must not settle one out from under it.
        if rows[0].get("authority_run_id") is not None:
            return RecoveryResult("rejected", "run_owned_recovery")
        # A token's mere presence is not recovery authority. A stale worker
        # that lost the SQL lease must not even reach the external readback
        # boundary. Settlement still independently checks this token via CAS.
        if str(rows[0].get("recovery_lease_token") or "") != str(recovery_lease_token):
            return RecoveryResult("rejected", "recovery_lease_mismatch")
        # Until the ledger durably records the original request payload and
        # connector identity, recovery must not trust caller-supplied arguments.
        # A guessed natural key could otherwise certify an unrelated record.
        stored_args = rows[0].get("original_args")
        stored_connector = rows[0].get("connector_id")
        if not isinstance(stored_args, dict) or not stored_connector:
            return RecoveryResult("unknown", "persisted_recovery_context_missing")
        bound_at = rows[0].get("recovery_context_bound_at")
        if not bound_at:
            return RecoveryResult("unknown", "persisted_recovery_context_missing")
        if stored_args != original_args:
            return RecoveryResult("rejected", "original_arguments_mismatch")
        if str(stored_connector) != str(getattr(ctx, "connector_id", "") or ""):
            return RecoveryResult("rejected", "connector_identity_mismatch")
        # SQL also fences settlement by expiry. A matching token alone must
        # not let an expired worker initiate privileged provider readback.
        try:
            expires_at = datetime.fromisoformat(str(rows[0].get("recovery_lease_expires_at") or ""))
            if expires_at.tzinfo is None or expires_at <= datetime.now(timezone.utc):
                return RecoveryResult("rejected", "recovery_lease_expired_or_invalid")
        except (TypeError, ValueError):
            return RecoveryResult("rejected", "recovery_lease_expired_or_invalid")
    except Exception:
        return RecoveryResult("error", "ledger_read_unavailable")

    # The restored queue cannot weaken the newer sealed readback contract.
    # A natural-key match alone can belong to an unrelated older record.
    # New generic claims also seal their environment; never read in another one.
    expected_environment = original_args.get("_gravitre_recovery_environment")
    if not isinstance(expected_environment, str) or not expected_environment.strip():
        return RecoveryResult("unknown", "persisted_recovery_environment_missing")
    if expected_environment != getattr(ctx, "environment_name", None):
        return RecoveryResult("rejected", "connector_environment_mismatch")
    if _contains_redaction(original_args):
        return RecoveryResult("unknown", "redacted_recovery_context")
    read_args = {key: value for key, value in original_args.items()
                 if key != "_gravitre_recovery_environment"}
    if any(str(read_args[k]) != str(ctx.connector_id) for k in ("connector_id", "connectorId") if read_args.get(k) is not None):
        return RecoveryResult("rejected", "connector_identity_mismatch")
    # Provenance-bearing receipts are governed by the existing run recovery.
    if "_approved_measurement_source" in read_args:
        return RecoveryResult("unknown", "governed_source_requires_run_recovery")
    try:
        observed = reconcile_uncertain_write(
            ctx=ctx, invoke_action=invoke_action, args=read_args,
            confirm_sealed_values=True,
            created_not_before=rows[0].get("dispatch_committed_at") or bound_at,
        )
    except Exception:
        return RecoveryResult("unknown", "provider_readback_unavailable")
    if observed.state not in ("applied", "not_applied"):
        return RecoveryResult("unknown", observed.detail)

    status = "completed" if observed.state == "applied" else "failed"
    # Never fabricate a replayable completed result: only a provider-backed
    # verified receipt may be replayed. Absent receipts remain uncertain.
    if status == "completed":
        if observed.evidence.get("verified") is not True or not observed.resource_id:
            return RecoveryResult("unknown", "provider_evidence_not_verified")
        payload = {
            "success": True,
            "action": invoke_action,
            "connector_id": str(ctx.connector_id),
            "data": {"id": observed.resource_id} if observed.resource_id else {},
            "verification": observed.as_dict(),
        }
    else:
        # A negative result is actionable only when the read is authoritative.
        # In particular, list pagination and unsupported action shapes cannot
        # establish absence.
        if observed.evidence.get("authoritative_absence") is not True or observed.evidence.get("verified") is not True:
            return RecoveryResult("unknown", "absence_not_authoritative")
        # An expired lease does not prove the committed worker stopped.
        # A negative readback can race its delayed provider request. Keep
        # this generation uncertain; SQL independently rejects failed
        # settlement for a committed generation, including stale readbacks.
        if rows[0].get("dispatch_claim_generation") is not None and (
            rows[0].get("dispatch_claim_generation") == rows[0].get("claim_generation")
        ):
            return RecoveryResult("unknown", "committed_dispatch_non_delivery_unproven")
        payload = {
            "success": False, "action": invoke_action,
            "error_code": "provider_effect_not_applied",
            "verification": observed.as_dict(),
        }
    try:
        res = ctx.client.rpc("settle_leased_write_recovery", {
            "p_org_id": ctx.org_id,
            "p_key": idempotency_key,
            "p_status": status,
            "p_lease_token": recovery_lease_token,
            "p_result": payload,
        }).execute()
        body = res.data if isinstance(res.data, dict) else {}
        if body.get("outcome") != "reconciled":
            return RecoveryResult("rejected", str(body.get("reason") or "ledger_state_changed"))
        return RecoveryResult("completed" if status == "completed" else "not_applied", observed.detail)
    except Exception:
        return RecoveryResult("error", "ledger_reconciliation_unavailable")
