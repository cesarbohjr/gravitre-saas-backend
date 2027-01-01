"""Durable write invoke claims and replay (Release 2).

Uses a service-role-only ledger and ``claim_write_invoke_idempotency`` for atomic
reservation before provider invocation. Completed-result caching alone is not
sufficient under concurrency or crash-between-commit scenarios.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Literal

from app.core.logging import get_logger
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.action_lifecycle import logical_action_id
from app.services.tool_types import NormalizedResult, ToolContext, ToolError

logger = get_logger(__name__)

TABLE = "write_invoke_idempotency"
ClaimOutcome = Literal["claimed", "replay", "blocked", "error"]
FinalizeOutcome = Literal["finalized", "rejected", "error"]


@dataclass(frozen=True)
class WriteClaimResult:
    outcome: ClaimOutcome
    status: str | None = None
    replay: NormalizedResult | None = None
    reason: str | None = None
    claim_token: str | None = None
    claim_generation: int | None = None


@dataclass(frozen=True)
class WriteFinalizeResult:
    outcome: FinalizeOutcome
    reason: str | None = None


def _missing_table(exc: Exception) -> bool:
    text = str(exc)
    return TABLE in text and ("42P01" in text or "PGRST205" in text or "does not exist" in text.lower())


def build_write_idempotency_key(
    ctx: ToolContext,
    action: str,
    params: dict[str, Any] | None,
    *,
    _without_step: bool = False,
) -> tuple[str, str | None]:
    """Return (idempotency_key, logical_action_id)."""
    params = params if isinstance(params, dict) else {}
    # Provider-facing deduplication metadata is an output of this calculation,
    # never part of the input identity. Retaining it allows the same logical
    # write to mint distinct ledger claims across an injected/replayed call.
    params = {key: value for key, value in params.items() if key != "_gravitre_idempotency_key"}
    nonce = str(params.get("_write_idempotency_nonce") or params.get("write_idempotency_nonce") or "").strip()
    connector = str(params.get("connector_id") or ctx.connector_id or "")
    logical_id: str | None = None
    if ctx.conversation_id:
        pending_id = str(params.get("pending_action_id") or params.get("pendingActionId") or "")
        turn = str(ctx.turn_id or params.get("turn_id") or "")
        logical_id = logical_action_id(
            org_id=ctx.org_id,
            conversation_id=str(ctx.conversation_id),
            invoke_action=action,
            pending_action_id=pending_id or turn or None,
            args=(
                {k: v for k, v in params.items() if k not in {"turn_id", "_turn_id"}}
                if pending_id else params
            ),
        )
        # A pending approval identifies the same logical WRITE across chat,
        # voice and replayed turns. Including the latest turn ID would mint a
        # fresh claim after a crash or repeated confirmation, permitting a
        # second provider side effect. Use turn only when no stable pending
        # action identity is available.
        parts = ["chat", logical_id, "" if pending_id else turn, connector, nonce]
        if ctx.run_id and ctx.step_id and not pending_id and not _without_step:
            # Two steps of a run that ask for the same change are two changes, each shown to the approver. Without this
            # the second was answered with the first one's result. A step tried again keeps its key.
            parts += ["step", str(ctx.run_id), str(ctx.step_id)]
        key = hashlib.sha256(":".join(p for p in parts if p).encode()).hexdigest()
        return f"chat:{key}", logical_id
    lineage = {
        "org_id": ctx.org_id,
        "action": action,
        "run_id": str(ctx.run_id or ""),
        "step_id": str(ctx.step_id or ""),
        "turn_id": str(ctx.turn_id or ""),
        "connector_id": connector,
        "nonce": nonce,
        "args": safe_normalize_stored_dict(params),
    }
    raw = json.dumps(lineage, sort_keys=True, default=str)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"invoke:{digest}", logical_id


def begun_under_older_key(ctx: ToolContext, action: str, params: dict[str, Any] | None, key: str) -> bool:
    """Whether this run already claimed this write before keys named the step.

    Only a server from before that made such a claim, so the write began there and may have been sent. Without this a run
    handed from that server to this one could send it a second time.
    """
    older, _ = build_write_idempotency_key(ctx, action, params, _without_step=True)
    if older == key or not ctx.run_id:
        return False
    return bool(ctx.client.table("write_invoke_idempotency").select("idempotency_key").eq("org_id", ctx.org_id)
                .eq("idempotency_key", older).eq("authority_run_id", str(ctx.run_id)).limit(1).execute().data)


def _row_to_result(payload: dict[str, Any] | None) -> NormalizedResult | None:
    if not isinstance(payload, dict) or not payload:
        return None
    return NormalizedResult(
        success=bool(payload.get("success")),
        action=str(payload.get("action") or ""),
        data=payload.get("data") if isinstance(payload.get("data"), dict) else {},
        error_code=payload.get("error_code"),
        error_message=payload.get("error_message"),
        connector_id=payload.get("connector_id"),
        latency_ms=payload.get("latency_ms"),
    )


def claim_write_invoke(
    client: Any,
    *,
    org_id: str,
    idempotency_key: str,
    invoke_action: str,
    logical_action_id_value: str | None,
    lease_seconds: int = 300,
) -> WriteClaimResult:
    try:
        res = client.rpc(
            "claim_write_invoke_idempotency",
            {
                "p_org_id": org_id,
                "p_key": idempotency_key,
                "p_invoke_action": invoke_action,
                "p_logical_action_id": logical_action_id_value,
                "p_lease_seconds": lease_seconds,
            },
        ).execute()
    except Exception as exc:  # noqa: BLE001
        if _missing_table(exc):
            return WriteClaimResult(outcome="error", reason="ledger_missing")
        logger.warning("write_idempotency_claim_failed org_id=%s error=%s", org_id, exc)
        return WriteClaimResult(outcome="error", reason="claim_failed")
    body = res.data if isinstance(res.data, dict) else {}
    outcome = str(body.get("outcome") or "error")
    if outcome == "replay":
        replay = _row_to_result(body.get("result") if isinstance(body.get("result"), dict) else None)
        if replay and replay.success:
            logger.info(
                "write_idempotency_replay org_id=%s key=%s action=%s",
                org_id,
                idempotency_key[:16],
                replay.action,
            )
            return WriteClaimResult(outcome="replay", status="completed", replay=replay)
        return WriteClaimResult(outcome="blocked", status="completed", reason="invalid_replay_payload")
    if outcome == "claimed":
        token = str(body.get("claim_token") or "") or None
        if not token:
            logger.warning("write_idempotency_claim_missing_token org_id=%s key=%s", org_id, idempotency_key[:16])
            return WriteClaimResult(outcome="error", reason="missing_claim_token")
        generation_raw = body.get("claim_generation")
        generation = int(generation_raw) if generation_raw is not None else None
        return WriteClaimResult(
            outcome="claimed",
            status="in_progress",
            claim_token=token,
            claim_generation=generation,
        )
    return WriteClaimResult(
        outcome="blocked",
        status=str(body.get("status") or ""),
        reason=str(body.get("reason") or outcome),
    )


def claim_approved_autonomous_write(
    client: Any, *, org_id: str, run_id: str | None,
    idempotency_key: str, invoke_action: str,
    logical_action_id_value: str | None,
    lease_seconds: int = 300,
) -> WriteClaimResult:
    """Atomic workflow-approval check and write claim in PostgreSQL.

    Never fall back to the non-atomic legacy claim when the migration is absent.
    The database serializes approval revocations with this reservation.
    """
    if not run_id:
        return WriteClaimResult(outcome="blocked", reason="missing_run_id")
    try:
        res = client.rpc("claim_approved_autonomous_write", {
            "p_org_id": org_id,
            "p_run_id": run_id,
            "p_key": idempotency_key,
            "p_invoke_action": invoke_action,
            "p_logical_action_id": logical_action_id_value,
            "p_lease_seconds": lease_seconds,
        }).execute()
    except Exception:
        logger.exception("autonomous_atomic_claim_failed org_id=%s", org_id)
        return WriteClaimResult(outcome="error", reason="atomic_claim_unavailable")
    body = res.data if isinstance(res.data, dict) else {}
    outcome = body.get("outcome")
    if outcome == "claimed":
        token = str(body.get("claim_token") or "") or None
        if not token:
            return WriteClaimResult(outcome="error", reason="missing_claim_token")
        return WriteClaimResult(
            outcome="claimed", claim_token=token, status="in_progress",
            claim_generation=int(body["claim_generation"]) if body.get("claim_generation") is not None else None,
        )
    if outcome == "replay":
        replay = _row_to_result(body.get("result"))
        if replay and replay.success:
            return WriteClaimResult(outcome="replay", status="completed", replay=replay)
        return WriteClaimResult(outcome="blocked", reason="invalid_replay_payload")
    return WriteClaimResult(
        outcome="blocked" if outcome == "blocked" else "error",
        status=str(body.get("status") or ""),
        reason=str(body.get("reason") or outcome or "unknown"),
    )


@dataclass(frozen=True)
class WriteDispatchResult:
    outcome: Literal["committed", "denied", "uncertain"]
    reason: str | None = None


# The commit fence's refusals (Nexus N4 gaps 1-3): no permission was granted and nothing was
# sent, so the write is refused cleanly instead of fenced as uncertain.
DISPATCH_DENIAL_REASONS = frozenset({
    "approval_revoked_or_missing", "run_not_dispatchable", "authority_unresolved",
    "role_permissions_changed", "approval_policy_tightened", "trigger_not_member",
    "approvals_not_eligible",
})


def commit_run_write_dispatch(
    client: Any, *, org_id: str, run_id: str | None, idempotency_key: str,
    claim_token: str | None, claim_generation: int | None, invoke_action: str,
    authority: Any,
) -> WriteDispatchResult:
    """Consume a prepared run claim exactly once, serialized with revocation.

    ``authority`` (``run_dispatch_authority.DispatchAuthority``) carries the org's current
    required approvals and the roles holding approve_writes, which the database re-checks
    against current membership and approvals under the run lock.

    A missing acknowledgement, malformed result or stale claim never grants
    dispatch permission. It also cannot authorize safe-to-retry finalization.
    """
    if not run_id or not claim_token or type(claim_generation) is not int or claim_generation < 1:
        return WriteDispatchResult("uncertain", "invalid_dispatch_fence")
    try:
        res = client.rpc("commit_run_write_dispatch", {
            "p_org_id": org_id, "p_run_id": run_id, "p_key": idempotency_key,
            "p_claim_token": claim_token, "p_claim_generation": claim_generation,
            "p_invoke_action": invoke_action,
            "p_required_approvals": authority.required_approvals,
            "p_capable_roles": list(authority.capable_roles),
            "p_role_settings": authority.role_settings,
        }).execute()
    except Exception:
        logger.warning("run_dispatch_commit_unconfirmed org_id=%s", org_id)
        return WriteDispatchResult("uncertain", "dispatch_commit_unconfirmed")
    body = res.data if isinstance(res.data, dict) else {}
    if body.get("outcome") == "committed" and type(body.get("claim_generation")) is int and body["claim_generation"] == claim_generation:
        return WriteDispatchResult("committed")
    if body.get("outcome") == "denied" and body.get("reason") in DISPATCH_DENIAL_REASONS:
        return WriteDispatchResult("denied", str(body["reason"]))
    return WriteDispatchResult("uncertain", str(body.get("reason") or "dispatch_commit_unconfirmed"))


def settle_reconciled_run_write(
    client: Any, *, org_id: str, run_id: str | None, invoke_action: str, evidence: dict[str, Any] | None,
    idempotency_key: str | None = None,
) -> str:
    """Settle a run's committed, uncertain write as completed after a positive source read-back.

    Called only once reconciliation shows the requested change is present in
    the source of record. Exactly one uncertain receipt of this org, run and
    action whose dispatch was committed in its own claim generation qualifies;
    anything else is left untouched (no guessing between receipts, and a write
    that never crossed the dispatch fence is never promoted). With
    ``idempotency_key``, only that receipt can qualify. The transition
    itself is the existing service-role ``reconcile_write_invoke_idempotency``,
    which only moves ``uncertain`` rows. Returns ``settled``, ``no_receipt`` or
    ``unconfirmed``. Never raises.
    """
    if not run_id or not invoke_action:
        return "no_receipt"
    try:
        rows = (
            client.table("write_invoke_idempotency")
            .select("idempotency_key,org_id,status,claim_generation,dispatch_claim_generation,"
                    "dispatch_committed_at,authority_run_id,invoke_action")
            .eq("org_id", org_id).eq("authority_run_id", run_id).eq("invoke_action", invoke_action)
            .execute().data
            or []
        )
    except Exception:  # noqa: BLE001
        logger.warning("reconciled_write_settle_unreadable org_id=%s", org_id)
        return "unconfirmed"
    matches = [
        row for row in rows
        if row.get("status") == "uncertain"
        and row.get("dispatch_committed_at")
        and row.get("dispatch_claim_generation") is not None
        and row.get("dispatch_claim_generation") == row.get("claim_generation")
        and str(row.get("org_id")) == str(org_id)
        and str(row.get("authority_run_id")) == str(run_id)
        and (idempotency_key is None or row.get("idempotency_key") == idempotency_key)
    ]
    if len(matches) != 1:
        return "no_receipt"
    try:
        res = client.rpc("reconcile_write_invoke_idempotency", {
            "p_org_id": org_id, "p_key": matches[0]["idempotency_key"], "p_status": "completed",
            # Shaped like a finalized result so a later replay returns a success
            # for this action instead of re-dispatching or failing.
            "p_result": {"success": True, "action": invoke_action, "settlement": "reconciliation",
                         "data": {"reconciliation": dict(evidence or {})}},
        }).execute()
    except Exception:  # noqa: BLE001
        logger.warning("reconciled_write_settle_unconfirmed org_id=%s", org_id)
        return "unconfirmed"
    body = res.data if isinstance(res.data, dict) else {}
    return "settled" if body.get("outcome") == "reconciled" and body.get("status") == "completed" else "unconfirmed"


def finalize_write_invoke(
    client: Any,
    *,
    org_id: str,
    idempotency_key: str,
    claim_token: str | None,
    status: Literal["completed", "failed", "uncertain"],
    result: NormalizedResult | None = None,
) -> WriteFinalizeResult:
    if not claim_token:
        logger.warning(
            "write_idempotency_finalize_missing_token org_id=%s key=%s status=%s",
            org_id,
            idempotency_key[:16],
            status,
        )
        return WriteFinalizeResult(outcome="rejected", reason="missing_claim_token")
    payload: dict[str, Any] = {}
    if result is not None:
        payload = {
            "success": result.success,
            "action": result.action,
            "data": result.data,
            "error_code": result.error_code,
            "error_message": result.error_message,
            "connector_id": result.connector_id,
            "latency_ms": result.latency_ms,
        }
    try:
        res = client.rpc(
            "finalize_write_invoke_idempotency",
            {
                "p_org_id": org_id,
                "p_key": idempotency_key,
                "p_claim_token": claim_token,
                "p_status": status,
                "p_result": payload,
            },
        ).execute()
    except Exception as exc:  # noqa: BLE001
        if _missing_table(exc):
            return WriteFinalizeResult(outcome="error", reason="ledger_missing")
        logger.warning(
            "write_idempotency_finalize_failed org_id=%s key=%s status=%s error=%s",
            org_id,
            idempotency_key[:16],
            status,
            exc,
        )
        return WriteFinalizeResult(outcome="error", reason="finalize_failed")
    body = res.data if isinstance(res.data, dict) else {}
    outcome = str(body.get("outcome") or "error")
    if outcome == "finalized":
        return WriteFinalizeResult(outcome="finalized")
    return WriteFinalizeResult(outcome="rejected", reason=str(body.get("reason") or outcome))


_RECOVERY_SECRET_FIELDS = frozenset({
    "authorization", "cookie", "set_cookie", "password", "api_key",
    "apikey", "access_token", "refresh_token", "client_secret",
    "private_key", "secret", "bearer_token",
})


def _redact_recovery_args(value: Any) -> Any:
    """Do not persist auth material supplied alongside a provider write.

    Keep business-object fields for readback, but remove provider credentials
    and transport metadata from the recovery payload.
    """
    if isinstance(value, dict):
        return {
            str(key): ("[REDACTED]" if str(key).lower().replace("-", "_") in _RECOVERY_SECRET_FIELDS
                       else _redact_recovery_args(item))
            for key, item in value.items()
            if str(key) != "_gravitre_idempotency_key"
        }
    if isinstance(value, list):
        return [_redact_recovery_args(item) for item in value]
    return value


def bind_write_recovery_context(
    client: Any, *, org_id: str, idempotency_key: str,
    claim_token: str, invoke_action: str, connector_id: str,
    original_args: dict[str, Any],
) -> bool:
    """Fenced, service-role-only original-request binding before dispatch."""
    if not connector_id or not claim_token or not isinstance(original_args, dict):
        return False
    try:
        res = client.rpc("bind_write_recovery_context", {
            "p_org_id": org_id, "p_key": idempotency_key,
            "p_claim_token": claim_token, "p_invoke_action": invoke_action,
            "p_connector_id": connector_id,
            "p_original_args": safe_normalize_stored_dict(_redact_recovery_args(original_args)),
        }).execute()
        return isinstance(res.data, dict) and res.data.get("outcome") == "bound"
    except Exception:
        logger.exception("write_recovery_context_bind_failed org_id=%s", org_id)
        return False


def inject_provider_idempotency(params: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
    # The provider must receive the exact key reserved in the canonical ledger.
    # A caller-supplied value must never override the computed claim identity:
    # mismatched provider/ledger keys can defeat crash/retry deduplication.
    out = dict(params)
    out["_gravitre_idempotency_key"] = idempotency_key
    return out


class WriteIdempotencyUnavailable(ToolError):
    code = "write_idempotency_unavailable"


class WriteReconciliationRequired(WriteIdempotencyUnavailable):
    """A run's own durable write receipt is ``uncertain``: dispatch stays blocked; reconcile it.

    Raised only for the atomic run claim's ``blocked``/``reconciliation_required``
    verdict on an ``uncertain`` receipt (an earlier attempt's dispatch may have
    reached the provider). ``details`` carries the receipt's idempotency key, so
    the workflow runtime's existing reconciliation can settle exactly that receipt
    after an independent read-back. Every other refusal stays a plain
    ``WriteIdempotencyUnavailable``.
    """

    code = "write_reconciliation_required"


def record_verified_create(client: Any, *, org_id: str, idempotency_key: str, claim_generation: Any,
                           record_id: Any) -> bool:
    """Record, once, the record a governed create made, after its verified sealed read-back.

    A9 for creates (Core ruling, #638 7686358689): receipt provenance under the generation that
    completed the receipt; ``original_args`` stays immutable. True only when the ledger recorded this
    id (or already held exactly it). Never raises.
    """
    if not idempotency_key or claim_generation is None or record_id in (None, ""):
        return False
    try:
        res = client.rpc("record_verified_create", {
            "p_org_id": org_id, "p_key": idempotency_key,
            "p_claim_generation": int(claim_generation), "p_record_id": str(record_id),
        }).execute()
        return isinstance(res.data, dict) and res.data.get("outcome") == "recorded"
    except Exception:  # noqa: BLE001
        logger.warning("verified_create_record_failed org_id=%s", org_id)
        return False
