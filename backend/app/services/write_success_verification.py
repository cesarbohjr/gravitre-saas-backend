"""Phase 3 — catalog-wide declared write success verification (F6 generalized).

Every mutating ActionSpec must declare how success is independently confirmed.
Follow-up reads reuse F6 settle/retry. Chat path schedules verification AFTER
the user-visible response is produced so TTFT is not blocked.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.connectors.action_catalog.registry import all_catalog_action_specs
from app.services.catalog_write_authority import catalog_action_requires_write_approval
from app.services.collection_population_verify import (
    POPULATION_ACTIONS,
    apply_population_verify_to_status,
    is_population_write_action,
)

logger = logging.getLogger(__name__)

VerificationMode = Literal[
    "follow_up_membership",
    "follow_up_entity_get",
    # State changes, where reading the id back proves existence but not that the
    # change applied — the stored value has to be compared to the requested one.
    "follow_up_field_assert",
    "accepted_async",
]

# Modes whose proof is a vendor re-read *after* the write returns, so a caller
# has to schedule them explicitly. Membership is excluded: it has its own
# inline-then-settle path in collection_population_verify.
_FOLLOW_UP_READ_MODES: frozenset[str] = frozenset(
    {"follow_up_entity_get", "follow_up_field_assert"}
)

_DATA_PATH = (
    Path(__file__).resolve().parents[1]
    / "connectors"
    / "action_catalog"
    / "data"
    / "success_verification_catalog.json"
)

# Known membership write → follow-up read (F6 class).
_MEMBERSHIP_FOLLOW_UPS: dict[str, str] = {
    "apollo.lists.add": "apollo.lists.list",
    "hubspot.lists.add_contact": "hubspot.lists.get",
    "marketo.lists.add_to_static_list": "marketo.lists.get_leads",
}


@dataclass(frozen=True)
class SuccessVerification:
    action: str
    mode: VerificationMode
    read_action: str | None = None
    assert_field: str | None = None
    reason: str | None = None
    # follow_up_field_assert only: which write parameter carries the requested
    # value, when it is not named the same as the field being asserted.
    request_field: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"action": self.action, "mode": self.mode}
        if self.read_action:
            out["read_action"] = self.read_action
        if self.assert_field:
            out["assert_field"] = self.assert_field
        if self.request_field:
            out["request_field"] = self.request_field
        if self.reason:
            out["reason"] = self.reason
        return out


def _mutating_specs() -> list[Any]:
    return [
        s
        for s in all_catalog_action_specs()
        if catalog_action_requires_write_approval(
            kind=s.kind,
            destructive=bool(s.destructive),
            requires_approval=bool(s.requires_approval),
            scopes=s.scopes,
        )
    ]


def _infer_entity_get(action: str, all_ids: set[str]) -> str | None:
    """Best-effort sibling GET for create/update writes (vendor.resource.get)."""
    parts = action.split(".")
    if len(parts) < 3:
        return None
    vendor, resource, verb = parts[0], parts[1], parts[-1]
    if verb not in {
        "create",
        "update",
        "upsert",
        "patch",
        "add",
        "add_contact",
        "add_member",
        "add_contacts",
        "send",
        "post",
        "post_message",
    }:
        return None
    candidates = [
        f"{vendor}.{resource}.get",
        f"{vendor}.{resource}.retrieve",
        f"{vendor}.{resource}.read",
    ]
    for cand in candidates:
        if cand in all_ids:
            return cand
    return None


def build_default_verification(action: str, *, all_ids: set[str] | None = None) -> SuccessVerification:
    key = str(action or "").strip().lower()
    from app.connectors.sdk.registry import get_public_partner_action, get_public_partner_verification

    if get_public_partner_action(key) is not None:
        proof = get_public_partner_verification(key)
        if proof is not None:
            return SuccessVerification(key, "follow_up_field_assert",
                                       read_action=f"{key.split('.', 1)[0]}.{proof.read_action}",
                                       reason="SDK exact approved record and field readback")
        return SuccessVerification(key, "accepted_async", reason="SDK has no explicit proof contract")
    ids = all_ids if all_ids is not None else {s.id.lower() for s in all_catalog_action_specs()}
    if key in POPULATION_ACTIONS or key in _MEMBERSHIP_FOLLOW_UPS:
        return SuccessVerification(
            action=key,
            mode="follow_up_membership",
            read_action=_MEMBERSHIP_FOLLOW_UPS.get(key),
            assert_field="membership_count",
            reason="F6 collection population membership proof",
        )
    sibling = _infer_entity_get(key, ids)
    if sibling:
        return SuccessVerification(
            action=key,
            mode="follow_up_entity_get",
            read_action=sibling,
            assert_field="id",
            reason="Sibling GET must return the written entity id/field",
        )
    return SuccessVerification(
        action=key,
        mode="accepted_async",
        reason=(
            "No catalog sibling GET declared for independent confirmation; "
            "outcome stays accepted_async until a follow-up read is wired"
        ),
    )


@lru_cache(maxsize=1)
def success_verification_catalog() -> dict[str, dict[str, Any]]:
    if not _DATA_PATH.is_file():
        return {}
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    actions = raw.get("actions") if isinstance(raw.get("actions"), dict) else raw
    return {str(k).lower(): v for k, v in (actions or {}).items() if isinstance(v, dict)}


def resolve_success_verification(action: str) -> SuccessVerification:
    key = str(action or "").strip().lower()
    if key == "googleads.campaigns.update_budget_split":  # Run by this name, listed by the other.
        key = "google_ads.campaigns.update_budget_split"
    from app.connectors.sdk.registry import get_public_partner_action

    if get_public_partner_action(key) is not None:
        return build_default_verification(key)
    row = success_verification_catalog().get(key)
    if row:
        mode = str(row.get("mode") or "accepted_async")
        if mode not in {
            "follow_up_membership",
            "follow_up_entity_get",
            "follow_up_field_assert",
            "accepted_async",
        }:
            mode = "accepted_async"
        return SuccessVerification(
            action=key,
            mode=mode,  # type: ignore[arg-type]
            read_action=(str(row["read_action"]) if row.get("read_action") else None),
            assert_field=(str(row["assert_field"]) if row.get("assert_field") else None),
            request_field=(str(row["request_field"]) if row.get("request_field") else None),
            reason=(str(row["reason"]) if row.get("reason") else None),
        )
    return build_default_verification(key)


def action_requires_followup_read(action: str) -> bool:
    """Whether this action's proof only arrives from a post-write vendor re-read.

    Call sites that execute writes must consult this: declaring a mode in the
    catalog does nothing on its own, and an unscheduled action is reported at
    full confidence with nothing having checked it.
    """
    return resolve_success_verification(action).mode in _FOLLOW_UP_READ_MODES


def coverage_report() -> dict[str, Any]:
    specs = _mutating_specs()
    cat = success_verification_catalog()
    by_mode: dict[str, int] = {}
    missing: list[str] = []
    examples: dict[str, list[dict[str, Any]]] = {
        "follow_up_membership": [],
        "follow_up_entity_get": [],
        "accepted_async": [],
    }
    from app.connectors.sdk.registry import get_public_partner_action, get_public_partner_verification

    for spec in specs:
        key = spec.id.lower()
        if get_public_partner_action(key) is not None:
            # An undeclared SDK write is safely inconclusive, not proof coverage.
            if get_public_partner_verification(key) is None:
                missing.append(key)
            ver = resolve_success_verification(key)
        elif key not in cat:
            missing.append(key)
            ver = build_default_verification(key)
        else:
            ver = resolve_success_verification(key)
        by_mode[ver.mode] = by_mode.get(ver.mode, 0) + 1
        bucket = examples.get(ver.mode)
        if bucket is not None and len(bucket) < 8:
            bucket.append(ver.as_dict())
    total = len(specs)
    declared = total - len(missing)
    return {
        "mutating_action_count": total,
        "declared_count": declared if cat else 0,
        "catalog_path_exists": _DATA_PATH.is_file(),
        "coverage_pct": round(100.0 * (declared / total), 2) if total and cat else 0.0,
        "full_coverage": bool(cat) and not missing,
        "missing_count": len(missing),
        "missing_sample": missing[:20],
        "by_mode": by_mode,
        "examples": examples,
        "population_actions": sorted(POPULATION_ACTIONS),
    }


def generate_success_verification_catalog() -> dict[str, Any]:
    """Build complete catalog for all mutating actions (generator / CI seed)."""
    all_ids = {s.id.lower() for s in all_catalog_action_specs()}
    actions: dict[str, dict[str, Any]] = {}
    for spec in _mutating_specs():
        ver = build_default_verification(spec.id, all_ids=all_ids)
        actions[ver.action] = {
            k: v for k, v in ver.as_dict().items() if k != "action"
        }
    payload = {
        "version": 1,
        "generated_by": "write_success_verification.generate_success_verification_catalog",
        "mutating_action_count": len(actions),
        "actions": actions,
    }
    _DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    _DATA_PATH.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    success_verification_catalog.cache_clear()
    return payload


def schedule_write_success_verification(
    *,
    client: Any,
    org_id: str,
    run_id: str | None,
    invoke_action: str,
    result_data: dict[str, Any] | None,
    settings: Any,
    ctx: Any = None,
    environment_name: str = "production",
    request_params: dict[str, Any] | None = None,
) -> None:
    """Fire-and-forget post-stream verification (must not block TTFT)."""
    if not run_id or ctx is None:
        return
    from app.connectors.sdk.registry import get_public_partner_action

    if get_public_partner_action(invoke_action) is not None and (
        getattr(ctx, "org_id", None) != org_id
        or getattr(ctx, "environment_name", None) != environment_name
        or not getattr(ctx, "connector_id", None)
    ):
        return
    if not is_population_write_action(invoke_action):
        mode = resolve_success_verification(invoke_action).mode
        if mode == "follow_up_entity_get":
            _schedule_entity_get_verification(
                client=client,
                org_id=org_id,
                run_id=run_id,
                invoke_action=invoke_action,
                result_data=result_data,
                ctx=ctx,
            )
        elif mode == "follow_up_field_assert":
            _schedule_field_assert_verification(
                client=client,
                org_id=org_id,
                run_id=run_id,
                invoke_action=invoke_action,
                result_data=result_data,
                request_params=request_params,
                ctx=ctx,
            )
        return

    def _work() -> None:
        try:
            status, effect, verify = apply_population_verify_to_status(
                status="completed",
                invoke_action=invoke_action,
                result_data=result_data,
                client=client,
                org_id=org_id,
                settings=settings,
                environment_name=environment_name,
                ctx=ctx,
            )
            if verify is None:
                return
            from app.workflows.repository import merge_run_parameters

            # Stamp verify evidence always. Never terminalize an in-flight multi-step
            # execute — mid-step writes (e.g. apollo.lists.add) used to mark the whole
            # run ``completed`` while later agent/Clay/HubSpot steps were still pending.
            current_status = ""
            try:
                row = (
                    client.table("workflow_runs")
                    .select("status")
                    .eq("id", run_id)
                    .limit(1)
                    .execute()
                )
                current_status = str(((row.data or [{}])[0] or {}).get("status") or "")
            except Exception:  # noqa: BLE001
                current_status = ""

            merge_run_parameters(
                client,
                run_id,
                {
                    "outcome_effect": effect or ("created" if verify.verified else verify.effect),
                    "population_verify": {
                        "verified": verify.verified,
                        "effect": verify.effect,
                        "membership_count": verify.membership_count,
                        "detail": verify.detail,
                        "async": True,
                    },
                },
            )
            _finalize_verified_write_run(
                client=client,
                org_id=org_id,
                run_id=run_id,
                invoke_action=invoke_action,
                verification_kind="membership",
                verification={
                    "verified": verify.verified,
                    "effect": verify.effect,
                    "membership_count": verify.membership_count,
                    "detail": verify.detail,
                    "follow_up_attempted": verify.follow_up_attempted,
                },
            )
            logger.info(
                "async_write_success_verify run_id=%s action=%s verified=%s detail=%s",
                run_id,
                invoke_action,
                verify.verified,
                verify.detail,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "async_write_success_verify_failed run_id=%s action=%s err=%s",
                run_id,
                invoke_action,
                exc,
            )

    _dispatch_background(_work, "write-success-verify")


def _dispatch_background(work: Any, name: str) -> None:
    try:
        loop = asyncio.get_running_loop()

        async def _ago() -> None:
            await asyncio.to_thread(work)

        loop.create_task(_ago())
    except RuntimeError:
        threading.Thread(target=work, name=name, daemon=True).start()


def _update_conversation_after_verification(
    *,
    client: Any,
    org_id: str,
    conversation_id: str | None,
    run_id: str,
    invoke_action: str,
    provider_record: str | None,
    terminal: str,
    verification: dict[str, Any],
    summary: str,
) -> None:
    """Carry a background read-back result into the conversation (never raises).

    Runs on the background thread, so it uses the state service's lock-holding
    save through a private event loop. The patch builder skips the save when the
    conversation has moved on to another task.
    """
    if not conversation_id:
        return
    try:
        from app.services.action_lifecycle import background_verification_patch
        from app.services.conversation_state_service import get_conversation_state_service

        def _build(state: dict[str, Any]) -> dict[str, Any] | None:
            return background_verification_patch(
                state,
                invoke_action=invoke_action,
                run_id=run_id,
                provider_record=provider_record,
                terminal=terminal,
                verification=verification,
                summary=summary,
            )

        service = get_conversation_state_service()
        save = service.update_task_state_from(
            conversation_id, org_id, _build, client=client, effect_record=True
        )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            # Called on an event loop thread: schedule the save instead of blocking.
            loop.create_task(save)
        else:
            asyncio.run(save)
        logger.info(
            "write_verify_conversation_updated conversation_id=%s action=%s terminal=%s",
            conversation_id,
            invoke_action,
            terminal,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "write_verify_conversation_update_failed conversation_id=%s action=%s err=%s",
            conversation_id,
            invoke_action,
            exc,
        )


def _verification_terminal_status(*, verified: bool, effect: str | None, detail: str | None) -> str:
    """Map proof to a truthful terminal. Only positive source proof may complete."""
    if verified:
        return "completed"
    normalized_detail = str(detail or "").strip().lower()
    normalized_effect = str(effect or "").strip().lower()
    if normalized_detail.startswith("entity_id_mismatch") or normalized_detail == "field_value_mismatch":
        return "failed"
    if normalized_effect == "unknown":
        return "failed"
    return "verification_inconclusive"


def project_committed_chat_run(
    *, client: Any, org_id: str, run_id: str, invoke_action: str,
    conversation_id: str | None = None, row: dict[str, Any] | None = None,
) -> None:
    """Project only first-committed, scope-bound readback; never run a provider.

    Called by both the verifier and the initial session writer, so their
    ordering cannot strand an already acknowledged run in VERIFYING.
    """
    from app.services.outcome_verification import evidence_is_verified

    try:
        if row is None:
            rows = (client.table("workflow_runs").select("status, triggered_by, parameters")
                    .eq("id", run_id).eq("org_id", org_id).limit(1).execute().data)
            if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
                return
            row = rows[0]
        params = row.get("parameters")
        terminal = row.get("status")
        if not isinstance(params, dict) or terminal not in {"completed", "failed", "verification_inconclusive"}:
            return
        bound_conversation = params.get("conversation_id")
        proof = params.get("verification")
        if (params.get("verification_owns_terminal") is not True
                or params.get("terminal_outcome_version") != 2
                or params.get("invoke_action") != invoke_action
                or not bound_conversation or (conversation_id and bound_conversation != conversation_id)
                or not params.get("outcome_actor_id") or params.get("outcome_actor_id") != row.get("triggered_by")
                or not isinstance(proof, dict)
                or (terminal == "completed" and not evidence_is_verified(proof))):
            return
        output = params.get("verified_output") if isinstance(params.get("verified_output"), dict) else {}
        _update_conversation_after_verification(
            client=client, org_id=org_id, conversation_id=bound_conversation, run_id=run_id,
            invoke_action=invoke_action,
            provider_record=str(proof.get("entity_id") or params.get("provider_record_id") or "").strip() or None,
            terminal=terminal, verification=proof,
            summary=str(output.get("summary") or params.get("summary") or ""),
        )
    except Exception:
        logger.warning("committed_chat_run_projection_unavailable run_id=%s", run_id)


def _finalize_verified_write_run(
    *,
    client: Any,
    org_id: str,
    run_id: str,
    invoke_action: str,
    verification_kind: str,
    verification: dict[str, Any],
) -> None:
    """Terminalize a verifying write only after source-of-record proof returns."""
    from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome, is_terminal_run_status

    row = (
        client.table("workflow_runs")
        .select("status, triggered_by, parameters")
        .eq("id", run_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    data = (row.data or [{}])[0] or {}
    current_status = str(data.get("status") or "").strip().lower()
    params = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
    if is_terminal_run_status(current_status):
        # A resumed callback may finish delivery of the first committed proof.
        # Never re-execute the provider or replace evidence on a terminal run.
        from app.services.outcome_verification import evidence_is_verified

        if (current_status == "completed"
                and params.get("terminal_outcome_version") == 2
                and params.get("outcome_fanout_version") == 1
                and not params.get("outcome_finalized")
                and params.get("verification_owns_terminal") is True
                and params.get("invoke_action") == invoke_action
                and params.get("outcome_actor_id")
                and params.get("outcome_actor_id") == data.get("triggered_by")
                and isinstance(params.get("verified_output"), dict)
                and evidence_is_verified(params.get("verification"))):
            finalize_execution_outcome(
                client, org_id=org_id, run_id=run_id, status="completed",
                source="assistant_chat", actor_id=params["outcome_actor_id"],
                require_chat_election=True, verified_output=params["verified_output"],
                metadata={key: params[key] for key in (
                    "conversation_id", "invoke_action", "tool_name", "integration",
                    "action_args", "outcome_effect", "verification",
                ) if key in params},
            )
        project_committed_chat_run(client=client, org_id=org_id, run_id=run_id,
                                   invoke_action=invoke_action, row=data)
        logger.info(
            "write_verify_terminal_skip run_id=%s action=%s current_status=%s",
            run_id,
            invoke_action,
            current_status,
        )
        return

    # Multi-step executes stay running until the workflow engine terminalizes.
    # Only chat lightweight writes (verification_owns_terminal) parked in
    # verifying — or still running because persist raced — may be terminalized here.
    mid_step = current_status in {
        "running",
        "pending_approval",
        "awaiting_approval",
        "queued",
        "paused",
        "approved",
    }
    owns_terminal = bool(params.get("verification_owns_terminal"))
    if mid_step and not owns_terminal:
        logger.info(
            "write_verify_params_only run_id=%s action=%s current_status=%s",
            run_id,
            invoke_action,
            current_status,
        )
        return
    if current_status not in {"verifying", "running"} and not owns_terminal:
        logger.info(
            "write_verify_evidence_only run_id=%s action=%s current_status=%s",
            run_id,
            invoke_action,
            current_status,
        )
        return
    verified = bool(verification.get("verified"))
    detail = str(verification.get("detail") or "")
    effect = str(verification.get("effect") or "")
    terminal = _verification_terminal_status(
        verified=verified,
        effect=effect,
        detail=detail,
    )
    verification_payload = {
        **verification,
        "kind": verification_kind,
        "async": True,
        "status": "verified" if verified else (
            "failed" if terminal == "failed" else "inconclusive"
        ),
    }

    from app.workflows.repository import merge_run_parameters

    atomic_chat = owns_terminal and terminal == "completed"
    if not atomic_chat:
        merge_run_parameters(
            client,
            run_id,
            {
                "execution_lifecycle": (
                    "completed"
                    if terminal == "completed"
                    else ("failed" if terminal == "failed" else "verification_inconclusive")
                ),
                "verification_status": verification_payload["status"],
                "verification": verification_payload,
                "outcome_effect": effect or params.get("outcome_effect"),
            },
        )



    if not owns_terminal:
        logger.info(
            "write_verify_evidence_only run_id=%s action=%s terminal_candidate=%s",
            run_id,
            invoke_action,
            terminal,
        )
        return

    integration = str(params.get("integration") or "").strip() or None
    label = str(params.get("label") or invoke_action).strip()
    entity_id = str(
        verification.get("entity_id")
        or verification.get("list_id")
        or ""
    ).strip() or None
    if terminal == "completed":
        body = f"{label} is verified in the source system."
        error_summary = None
    elif terminal == "failed":
        body = f"{label} was accepted by the provider, but source verification showed the requested change did not take effect."
        error_summary = detail or "Source-of-record verification failed."
    else:
        body = f"{label} was accepted by the provider, but Gravitre could not independently verify the final source state."
        error_summary = detail or "Source-of-record verification was inconclusive."

    settled = finalize_execution_outcome(
        client,
        org_id=org_id,
        status=terminal,
        source="assistant_chat",
        actor_id=str(data.get("triggered_by") or "").strip() or None,
        run_id=run_id,
        persist_run=True,
        require_chat_election=atomic_chat,
        error_summary=error_summary,
        verified_output=VerifiedOutputRef(
            summary=body,
            result_url=f"/runs/{run_id}",
            entity_type="connector",
            entity_id=entity_id or run_id,
            integration=integration,
        ),
        notification_body=body,
        metadata={
            "conversation_id": params.get("conversation_id"),
            "invoke_action": invoke_action,
            "tool_name": params.get("tool_name"),
            "integration": integration,
            "action_args": params.get("action_args"),
            "outcome_effect": effect or params.get("outcome_effect"),
            "verification": verification_payload,
            "provider_acceptance_is_terminal_success": False,
        },
    )
    if (settled.run_id == run_id and settled.status == terminal
            and settled.fanout.get("run_persisted") is True
            and not settled.fanout.get("terminal_conflict")
            and not settled.fanout.get("persistence_failed")):
        project_committed_chat_run(client=client, org_id=org_id, run_id=run_id,
                                   invoke_action=invoke_action)



def _schedule_field_assert_verification(
    *,
    client: Any,
    org_id: str,
    run_id: str,
    invoke_action: str,
    result_data: dict[str, Any] | None,
    request_params: dict[str, Any] | None,
    ctx: Any,
) -> None:
    """Read the changed field back and compare it to what was requested."""

    def _work() -> None:
        try:
            from app.services.field_assert_verify import verify_field_assert

            from app.connectors.sdk.registry import get_public_partner_action

            if get_public_partner_action(invoke_action) is not None:
                from app.connectors.sdk.verification import verify_partner_write
                verify = verify_partner_write(action=invoke_action, ctx=ctx, request_params=request_params,
                                             result_data=result_data)
            else:
                verify = verify_field_assert(
                    invoke_action=invoke_action,
                    result_data=result_data,
                    request_params=request_params,
                    ctx=ctx,
                )
            from app.workflows.repository import merge_run_parameters

            merge_run_parameters(
                client,
                run_id,
                {
                    "outcome_effect": verify.effect,
                    "field_assert_verify": {**verify.as_dict(), "async": True},
                },
            )
            _finalize_verified_write_run(
                client=client,
                org_id=org_id,
                run_id=run_id,
                invoke_action=invoke_action,
                verification_kind="field_assert",
                verification=verify.as_dict(),
            )
            logger.info(
                "async_field_assert_verify run_id=%s action=%s verified=%s detail=%s",
                run_id,
                invoke_action,
                verify.verified,
                verify.detail,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "async_field_assert_verify_failed run_id=%s action=%s err=%s",
                run_id,
                invoke_action,
                exc,
            )

    _dispatch_background(_work, "field-assert-verify")


def _schedule_entity_get_verification(
    *,
    client: Any,
    org_id: str,
    run_id: str,
    invoke_action: str,
    result_data: dict[str, Any] | None,
    ctx: Any,
) -> None:
    """Run the declared sibling GET and stamp the evidence on the run."""

    def _work() -> None:
        try:
            from app.services.entity_get_verify import verify_entity_get

            verify = verify_entity_get(
                invoke_action=invoke_action, result_data=result_data, ctx=ctx
            )
            from app.workflows.repository import merge_run_parameters

            merge_run_parameters(
                client,
                run_id,
                {
                    "outcome_effect": verify.effect,
                    "entity_get_verify": {**verify.as_dict(), "async": True},
                },
            )
            _finalize_verified_write_run(
                client=client,
                org_id=org_id,
                run_id=run_id,
                invoke_action=invoke_action,
                verification_kind="entity_get",
                verification=verify.as_dict(),
            )
            logger.info(
                "async_entity_get_verify run_id=%s action=%s verified=%s detail=%s",
                run_id,
                invoke_action,
                verify.verified,
                verify.detail,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "async_entity_get_verify_failed run_id=%s action=%s err=%s",
                run_id,
                invoke_action,
                exc,
            )

    _dispatch_background(_work, "entity-get-verify")
