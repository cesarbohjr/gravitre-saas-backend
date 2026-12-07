"""Structured multi-turn task state within a conversation thread."""
from __future__ import annotations

import threading
from copy import deepcopy
from datetime import datetime, timezone
from collections.abc import Callable
from typing import Any

from postgrest.exceptions import APIError

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.core.logging import get_logger
from app.services.conversation_write_guard import (
    ConversationWriteBlockedError,
    assert_conversation_create_allowed,
)
from app.workflows.repository import get_supabase_client
from app.core.safe_dict import safe_normalize_stored_dict

logger = get_logger(__name__)

# Set while this service reads task_state to merge into and write back, so that
# read stays on the event loop with the write (see get_task_state).

# Striped locks: task_state read-merge-write for one conversation never
# interleaves with another in this process (writers run on the I/O pool).
_TASK_STATE_LOCKS = [threading.RLock() for _ in range(64)]


def _task_state_lock(conversation_id: str, org_id: str) -> threading.RLock:
    return _TASK_STATE_LOCKS[hash((conversation_id, org_id)) % len(_TASK_STATE_LOCKS)]


# A patch, or a function that builds one from the state read under the lock.
TaskStatePatch = dict[str, Any] | Callable[[dict[str, Any]], dict[str, Any] | None]


def _patch_keys(updates: TaskStatePatch) -> list[str]:
    if callable(updates):
        return [getattr(updates, "__name__", "patch_builder")]
    return sorted(updates)[:12]

DEFAULT_TASK_STATE: dict[str, Any] = {
    "clarified_params": {},
    "rejected_options": [],
    "approved_actions": [],
    "current_plan": None,
    "completed_steps": [],
    "pending_steps": [],
    "persona_override": None,
    "preferred_tone": None,
    "unresolved_tasks": [],
    "suppressed_suggestions": [],
    "pending_task": None,
    "connector_session": {},
    "resolved_entities": {},
    # Recent user turns for multi-turn param fill (Slack channel → body, etc.).
    "recent_user_messages": [],
    # Recent connector invokes so honesty can refuse "I don't have that action"
    # after the same conversation already ran it (including validation_error).
    "recent_connector_invocations": [],
    # Module B — conversation-scoped parameter ledger (canonical slot store).
    "parameter_ledger": {"slots": {}, "pending_missing": []},
    # Module D — last expression-range variant index per category (phrase variety).
    "voice_expression_last": {},
    # Structured continuation for a READ offer. Not a write pending_task.
    "offered_action": None,
    # People found by name for the email still collecting its details
    # ("two Stephanies... which one?"); see recipient_resolution.
    "recipient_candidates": [],
    # The file such an email carries ("the budget spreadsheet"): what was
    # searched, the files offered, the one chosen and checked.
    "file_resolution": {},
    # "Send it to Mike instead" waiting on which Mike or his address: the
    # name asked about and, after a send, where the first email went.
    "recipient_change": {},
    # Phase A — structured reference resolution (not prose history).
    "previous_option_set": [],
    "previous_result": None,
    "active_analysis": None,
    "resolution_trace": None,
    # Audit §34.4 — read-only projection of the current business task.
    "compiled_task": None,
    # Phase C/E5 — typed execution plan + normalized observations.
    "execution_plan": None,
    "execution_observations": [],
    # 3.0-D — WRITE checkpoint must survive get_task_state normalize or the
    # next persist writes a stripped snapshot and crash-resume loses plan_id.
    "durable_checkpoint": None,
    "durable_session": None,
    # 3.0-D — finished-work reports must survive GET /state and persist merge.
    "durable_deliverable": None,
    "work_artifacts": [],
    "diagnostic_conclusion": None,
    "repair_budget": None,
    "repair_error_memory": [],
    # Phase E5 — governance continuation (confirmation/clarification/approval).
    "pending_action": None,
    # Phase D — unified turn trace (gateway → compose).
    "cognitive_turn_trace": None,
    # 2.0-H — grounded READ proof must survive get_task_state normalize.
    "provider_result_evidence": None,
    "proactive_operator": [],
    "business_entity": None,
    "last_read_preflight": None,
    "capability_id": None,
    "capability_route_reason": None,
    "cognitive_resolution_message": None,
    # The message resolved on the turn before, so a follow-up can tell whether
    # the answer it edits was the last thing said.
    "previous_resolution_message": None,
    "cognitive_resolution_needs": None,
    # Website-traffic answer under discussion (period, sources, open offer), so
    # "no, last month" or "which pages did best?" edit it instead of starting over.
    "analytics_frame": None,
    # READ-only Chromium visits must survive get_task_state normalize.
    "computer_browser_evidence": None,
    # Objective-first: the conversation's current business objective (contract,
    # constraints, plan digest, revision). Written by the cognitive kernel on
    # every surface (text, voice, agents) so "actually, make that Canadian MSPs"
    # revises the same objective instead of starting over.
    "active_objective": None,
    # Unified lifecycle envelope (chat / voice / UI / ROI projector).
    "action_lifecycle": None,
    "lifecycle_envelope": None,
}


class ConversationStateService:
    """Manages structured task state — distinct from message history and org memory."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _client(self, client: Any | None = None) -> Any:
        return client or get_supabase_client(self.settings)

    @staticmethod
    def _normalize_state(raw: dict[str, Any] | None, *, keep_unknown: bool = False) -> dict[str, Any]:
        """Known keys with their defaults filled in.

        ``keep_unknown`` also keeps keys outside DEFAULT_TASK_STATE (for
        example ``conversation_memory``). The read-merge-write uses it: the
        update replaces the whole column, so a key dropped here would be
        erased from the row by any later save.
        """
        state = deepcopy(DEFAULT_TASK_STATE)
        if not raw:
            return state
        if keep_unknown:
            for key, value in raw.items():
                if key not in DEFAULT_TASK_STATE:
                    state[key] = deepcopy(value)
        for key in DEFAULT_TASK_STATE:
            if key in raw and raw[key] is not None:
                state[key] = raw[key]
        clarified = raw.get("clarified_params")
        if isinstance(clarified, dict):
            state["clarified_params"] = {**state.get("clarified_params", {}), **clarified}
        return state

    async def get_task_state(
        self,
        conversation_id: str,
        org_id: str,
        *,
        client: Any | None = None,
        strict: bool = False,
        memory_owner_id: str | None = None,
    ) -> dict[str, Any]:
        """The conversation's task_state.

        A failed read returns the default state, unless ``strict``: then it
        raises, so a caller that must tell "no state" from "unknown state"
        (speculative adoption) can.
        """
        if not conversation_id or not org_id:
            return deepcopy(DEFAULT_TASK_STATE)
        from app.services.speculative_execution import current_scope

        scope = current_scope()
        if scope is not None and memory_owner_id is None:
            # A speculative run reads back what it would have written (its writes
            # are deferred until adoption), so it behaves like a confirmed run.
            overlay = scope.task_state_overlay.get((conversation_id, org_id))
            if overlay is not None:
                return deepcopy(overlay)
        try:
            query = (
                self._client(client)
                .table("conversations")
                .select("task_state")
                .eq("id", conversation_id)
                .eq("org_id", org_id)
                .limit(1)
            )
            if memory_owner_id is not None:
                if not memory_owner_id:
                    return deepcopy(DEFAULT_TASK_STATE)
                query = query.eq("user_id", memory_owner_id)
            # Keep the blocking round trip off the event loop.
            rows = (await run_io(query.execute)).data or []
            if rows:
                raw = rows[0].get("task_state")
                state = self._normalize_state(raw)
                if memory_owner_id is not None and isinstance(raw, dict) and isinstance(
                    raw.get("conversation_memory"), dict,
                ):
                    state["conversation_memory"] = deepcopy(raw["conversation_memory"])
                return state
        except Exception as exc:
            if strict:
                raise
            logger.debug(
                "get_task_state fallback conversation_id=%s error=%s",
                conversation_id,
                exc,
            )
        return deepcopy(DEFAULT_TASK_STATE)

    @staticmethod
    def _merge_task_state(current: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
        merged = deepcopy(current)
        for key, value in updates.items():
            if key == "clarified_params" and isinstance(value, dict):
                merged["clarified_params"] = {
                    **(merged.get("clarified_params") or {}),
                    **value,
                }
            elif key == "rejected_options" and isinstance(value, list):
                existing = list(merged.get("rejected_options") or [])
                merged["rejected_options"] = list(dict.fromkeys(existing + value))
            elif key == "suppressed_suggestions" and isinstance(value, list):
                existing = list(merged.get("suppressed_suggestions") or [])
                merged["suppressed_suggestions"] = list(dict.fromkeys(existing + value))
            elif key == "connector_session" and isinstance(value, dict):
                merged["connector_session"] = {
                    **(merged.get("connector_session") or {}),
                    **value,
                }
            elif key == "resolved_entities" and isinstance(value, dict):
                merged["resolved_entities"] = {
                    **(merged.get("resolved_entities") or {}),
                    **value,
                }
            elif key == "parameter_ledger" and isinstance(value, dict):
                # Deep-merge slots; pending_missing replaces when provided.
                current_ledger = (
                    merged.get("parameter_ledger")
                    if isinstance(merged.get("parameter_ledger"), dict)
                    else {}
                )
                current_slots = (
                    safe_normalize_stored_dict(current_ledger, key="slots")
                    if isinstance(current_ledger.get("slots"), dict)
                    else {}
                )
                incoming_slots = (
                    safe_normalize_stored_dict(value, key="slots")
                    if isinstance(value.get("slots"), dict)
                    else {}
                )
                merged["parameter_ledger"] = {
                    "slots": {**current_slots, **incoming_slots},
                    "pending_missing": list(
                        value["pending_missing"]
                        if "pending_missing" in value
                        else (current_ledger.get("pending_missing") or [])
                    ),
                }
            elif key == "recent_user_messages" and isinstance(value, list):
                existing = list(merged.get("recent_user_messages") or [])
                merged["recent_user_messages"] = (existing + list(value))[-12:]
            elif key == "recent_connector_invocations" and isinstance(value, list):
                existing = list(merged.get("recent_connector_invocations") or [])
                combined = [row for row in list(value) + existing if isinstance(row, dict)]
                deduped: list[dict[str, Any]] = []
                seen: set[str] = set()
                for row in combined:
                    vendor = str(row.get("vendor") or "").strip().lower()
                    action = str(row.get("action") or "").strip().lower()
                    marker = f"{vendor}:{action}"
                    if not vendor or marker in seen:
                        continue
                    seen.add(marker)
                    deduped.append(
                        {
                            "vendor": vendor,
                            "action": action,
                            "error_code": str(row.get("error_code") or "")[:80],
                        }
                    )
                    if len(deduped) >= 8:
                        break
                merged["recent_connector_invocations"] = deduped
            else:
                merged[key] = value
        return merged

    async def _persist_state(
        self,
        conversation_id: str,
        org_id: str,
        updates: TaskStatePatch,
        *,
        client: Any | None = None,
        effect_record: bool = False,
        memory_owner_id: str | None = None,
    ) -> bool | None:
        if not conversation_id or not org_id:
            return
        # The read-merge-write is synchronous I/O: it runs on the I/O pool, in
        # a copy of this context (speculative scope, turn token), so a slow
        # database never stalls the voice event loop. A per-conversation lock
        # keeps concurrent writers in this process from losing each other's
        # updates, as running it on the loop with no await used to.
        return await run_io(
            self._persist_state_sync, conversation_id, org_id, updates, client, effect_record,
            memory_owner_id=memory_owner_id,
        )

    def _read_task_state_sync(
        self, conversation_id: str, org_id: str, client: Any | None, *, memory_owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        from app.services.speculative_execution import current_scope

        scope = current_scope()
        if scope is not None and memory_owner_id is None:
            overlay = scope.task_state_overlay.get((conversation_id, org_id))
            if overlay is not None:
                return deepcopy(overlay)
        query = (
            self._client(client)
            .table("conversations")
            .select("task_state")
            .eq("id", conversation_id)
            .eq("org_id", org_id)
            .limit(1)
        )
        if memory_owner_id is not None:
            if not memory_owner_id:
                return None
            query = query.eq("user_id", memory_owner_id)
        rows = query.execute().data or []
        if not rows and memory_owner_id is not None:
            return None
        return (
            self._normalize_state(rows[0].get("task_state"), keep_unknown=True)
            if rows
            else deepcopy(DEFAULT_TASK_STATE)
        )

    def _persist_state_sync(
        self,
        conversation_id: str,
        org_id: str,
        updates: TaskStatePatch,
        client: Any | None,
        effect_record: bool = False,
        _attempt: int = 0,
        *,
        memory_owner_id: str | None = None,
    ) -> bool | None:
        original_updates = updates
        try:
            with _task_state_lock(conversation_id, org_id):
                # The write replaces the whole column, so it must merge into the
                # stored state. A failed read is unknown state, not an empty one:
                # retry once, then drop this patch rather than erase the pending
                # task and memory with defaults.
                current = None
                for attempt in (1, 2):
                    try:
                        current = self._read_task_state_sync(
                            conversation_id, org_id, client, **(
                                {"memory_owner_id": memory_owner_id} if memory_owner_id is not None else {}
                            ),
                        )
                        break
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "persist_task_state_read_failed conversation_id=%s attempt=%s error=%s",
                            conversation_id,
                            attempt,
                            exc,
                        )
                if current is None:
                    logger.warning(
                        "persist_task_state_skipped_unknown_state conversation_id=%s keys=%s",
                        conversation_id,
                        _patch_keys(original_updates),
                    )
                    return
                if callable(updates):
                    # A patch built from the state read under this lock, so it
                    # never rebuilds whole keys from a snapshot read earlier
                    # (stale) or from defaults (a failed read).
                    updates = updates(deepcopy(current))
                    if not updates:
                        return
                from app.services.execution_plan_adapters import enrich_task_state_patch

                updates = enrich_task_state_patch(updates, current_state=current)
                merged = self._merge_task_state(current, updates)
                # Server-owned revision: ignore a revision supplied in the patch.
                # This orders persisted snapshots for clients within this writer.
                previous_revision = current.get("task_revision")
                try:
                    merged["task_revision"] = int(previous_revision or 0) + 1
                except (TypeError, ValueError):
                    merged["task_revision"] = 1
                from app.services.lifecycle_envelope import (
                    enrich_task_state_with_lifecycle_envelope,
                    patch_needs_lifecycle_refresh,
                )

                if patch_needs_lifecycle_refresh(updates) or merged.get("lifecycle_envelope") is None:
                    merged = enrich_task_state_with_lifecycle_envelope(
                        merged,
                        org_id=org_id,
                        conversation_id=conversation_id,
                    )
                from app.services.speculative_execution import current_scope

                scope = current_scope()
                if scope is None:
                    from app.services.turn_cancellation import current_turn_cancelled

                    if not effect_record and current_turn_cancelled():
                        # Fence: the turn this write belongs to was cancelled
                        # (stopped, cut off, superseded). Its state must not
                        # overwrite what the user did next, even when a
                        # background replay lands late. Checked under the lock,
                        # right before the write. The record of an external
                        # effect that really happened is exempt: cancelling the
                        # turn does not undo the send, and losing its record is
                        # what lets a retry send it twice.
                        logger.info(
                            "persist_task_state_dropped_for_cancelled_turn conversation_id=%s keys=%s",
                            conversation_id,
                            _patch_keys(original_updates),
                        )
                        return
                    query = self._client(client).table("conversations").update(
                        {"task_state": merged}
                    ).eq("id", conversation_id).eq("org_id", org_id)
                    if memory_owner_id is not None:
                        query = query.eq("user_id", memory_owner_id)
                    # Fence competing replicas as well as the in-process lock.
                    if previous_revision is None:
                        query = query.filter("task_state->>task_revision", "is", "null")
                    else:
                        query = query.eq("task_state->>task_revision", str(previous_revision))
                    response = query.execute()
                    if getattr(response, "data", None):
                        return True
                    if _attempt < 4:
                        return self._persist_state_sync(
                            conversation_id, org_id, original_updates, client,
                            effect_record=effect_record, _attempt=_attempt + 1, memory_owner_id=memory_owner_id,
                        )
                    logger.error("persist_task_state_revision_conflict conversation_id=%s", conversation_id)
                    return
                # Speculative (unconfirmed) run: keep the result for its own reads
                # and replay the original patch only if the run is adopted. The
                # replay is queued under the same lock as the overlay, so
                # concurrent writers replay in the order their overlays merged.
                scope.task_state_overlay[(conversation_id, org_id)] = deepcopy(merged)
                try:
                    patch = deepcopy(original_updates)
                except Exception:  # noqa: BLE001 - non-copyable value: keep the reference
                    patch = dict(original_updates)

                def replay() -> Any:
                    return self._persist_state(
                        conversation_id, org_id, patch, client=client, effect_record=effect_record,
                        memory_owner_id=memory_owner_id,
                    )

                if scope.defer_queued("conversation.task_state", replay):
                    return
            # The replay already finished: write late, outside the lock (the
            # late write takes it, and this thread waits for that write).
            scope.defer("conversation.task_state", replay)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "persist_task_state failed conversation_id=%s error=%s",
                conversation_id,
                exc,
            )

    async def update_task_state(
        self,
        conversation_id: str,
        org_id: str,
        updates: dict[str, Any],
        *,
        client: Any | None = None,
        effect_record: bool = False,
    ) -> None:
        await self._persist_state(
            conversation_id, org_id, updates, client=client, effect_record=effect_record
        )

    async def update_task_state_from(
        self,
        conversation_id: str,
        org_id: str,
        build_patch: Callable[[dict[str, Any]], dict[str, Any] | None],
        *,
        client: Any | None = None,
        effect_record: bool = False,
        memory_owner_id: str | None = None,
    ) -> bool | None:
        """Save a patch built from the stored state, under the conversation lock.

        ``build_patch(state)`` gets a fresh copy of the stored state and returns
        the patch (or None to skip). Use it instead of read-then-update when the
        patch rebuilds whole keys from what was stored: a read made earlier can
        be stale, and a failed read returns defaults. Unknown state skips the
        save rather than build the patch from defaults.

        ``effect_record`` marks the record of an external effect that already
        happened (a send that went out): it is kept even when the turn was
        cancelled. It never bypasses the lock or the unknown-state rule.
        """
        return await self._persist_state(
            conversation_id, org_id, build_patch, client=client, effect_record=effect_record,
            memory_owner_id=memory_owner_id,
        )

    async def compare_and_set_pending_status(
        self,
        conversation_id: str,
        org_id: str,
        *,
        expected_status: str,
        updates: dict[str, Any],
        client: Any | None = None,
        actor_id: str | None = None,
    ) -> bool:
        """SQL compare-and-set on pending_task.status (not a process lock)."""
        from app.services.speculative_execution import block_if_speculative

        # Claiming a pending task consumes an approval: never on unconfirmed speech.
        block_if_speculative("approval.compare_and_set_pending_status")
        if not conversation_id or not org_id:
            return False
        # Off the event loop, under the same per-conversation lock as every
        # other task_state save, so a save cannot land between this read and
        # this write (and wipe the claim, or be wiped by it).
        return await run_io(
            self._compare_and_set_pending_status_sync,
            conversation_id,
            org_id,
            expected_status,
            updates,
            client,
            actor_id,
        )

    def _compare_and_set_pending_status_sync(
        self,
        conversation_id: str,
        org_id: str,
        expected_status: str,
        updates: dict[str, Any],
        client: Any | None,
        actor_id: str | None,
    ) -> bool:
        with _task_state_lock(conversation_id, org_id):
            try:
                current = self._read_task_state_sync(conversation_id, org_id, client)
            except Exception as exc:  # noqa: BLE001 - unknown state never claims
                logger.debug("cas_pending_status read failed conversation_id=%s error=%s", conversation_id, exc)
                return False
            pending = current.get("pending_task") if isinstance(current.get("pending_task"), dict) else {}
            if str(pending.get("status") or "") != str(expected_status or ""):
                return False
            from app.services.approval_expectation import approval_mismatch_reason

            if approval_mismatch_reason(pending) is not None:
                # Re-checked under the lock: the draft was revised between the
                # caller's read and this claim.
                return False
            bound = str(pending.get("actor_id") or "").strip()
            requester = str(actor_id or "").strip()
            if bound and requester and bound != requester:
                return False
            claimed = updates.get("pending_task") if isinstance(updates.get("pending_task"), dict) else {}
            claim_id = str(claimed.get("execution_claim_id") or "")
            claimed_at = str(claimed.get("claimed_at") or "")
            db = self._client(client)
            if claim_id:
                try:
                    resp = db.rpc(
                        "claim_pending_connector_write",
                        {
                            "p_conversation_id": conversation_id,
                            "p_org_id": org_id,
                            "p_actor_id": requester,
                            "p_expected_status": expected_status,
                            "p_claim_id": claim_id,
                            "p_claimed_at": claimed_at,
                        },
                    ).execute()
                    return bool(resp.data)
                except APIError as exc:
                    if exc.code != "PGRST202":
                        return False
                except Exception as exc:  # noqa: BLE001 - ambiguous claim outcome
                    logger.warning("claim_pending_rpc_failed conversation_id=%s error=%s", conversation_id, exc)
                    return False
            from app.services.execution_plan_adapters import enrich_task_state_patch

            original_plan = current.get("execution_plan")
            try:
                for attempt in range(5):
                    if attempt:
                        current = self._read_task_state_sync(conversation_id, org_id, client)
                        # Retry unrelated edits only. The original status, actor
                        # and approved draft must still match the validated task.
                        if current.get("pending_task") != pending or current.get("execution_plan") != original_plan:
                            return False
                    revision = current.get("task_revision")
                    patch = enrich_task_state_patch(updates, current_state=current)
                    merged = {**current, **patch, "task_revision": int(revision or 0) + 1}
                    query = (
                        db.table("conversations")
                        .update({"task_state": merged})
                        .eq("id", conversation_id)
                        .eq("org_id", org_id)
                        .filter("task_state->pending_task->>status", "eq", expected_status)
                    )
                    if revision is None:
                        query = query.filter("task_state->>task_revision", "is", "null")
                    else:
                        query = query.eq("task_state->>task_revision", str(revision))
                    if query.execute().data:
                        return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("cas_pending_status failed conversation_id=%s error=%s", conversation_id, exc)
            return False

    def apply_task_state_change_sync(
        self,
        conversation_id: str,
        org_id: str,
        change: Any,
        *,
        client: Any | None = None,
        extra_columns: dict[str, Any] | None = None,
    ) -> bool:
        """Read, change and save task_state under the per-conversation lock.

        ``change(state)`` edits a fresh copy of the stored state in place. For
        sync writers that used to save a snapshot read earlier in the turn,
        which could overwrite whatever was saved since. False: not saved.
        """
        if not conversation_id or not org_id:
            return False
        from app.services.turn_cancellation import current_turn_cancelled

        with _task_state_lock(conversation_id, org_id):
            for _ in range(5):
                state = self._read_task_state_sync(conversation_id, org_id, client)
                revision = state.get("task_revision")
                change(state)
                if current_turn_cancelled():
                    return False
                try:
                    state["task_revision"] = int(revision or 0) + 1
                except (TypeError, ValueError):
                    state["task_revision"] = 1
                query = self._client(client).table("conversations").update(
                    {**(extra_columns or {}), "task_state": state}
                ).eq("id", conversation_id).eq("org_id", org_id)
                if revision is None:
                    query = query.filter("task_state->>task_revision", "is", "null")
                else:
                    query = query.eq("task_state->>task_revision", str(revision))
                if query.execute().data:
                    return True
        return False

    async def ensure_owned_conversation(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str | None,
        title: str = "New conversation",
        client: Any | None = None,
    ) -> str | None:
        """Ensure a conversations row exists for mid-stream task_state writes (STA-306).

        Client-supplied UUIDs are inserted with that id when missing so ReAct write-gate
        persistence is not a silent no-op UPDATE against zero rows.
        """
        conv_id = (conversation_id or "").strip() or None
        uid = (user_id or "").strip()
        if not conv_id or not uid or not org_id:
            return conv_id
        try:
            db = self._client(client)
            # Both round trips run off the event loop (they ran on it, in front
            # of every text turn's first byte); the create guard stays on it.
            owned = await run_io(
                db.table("conversations")
                .select("id")
                .eq("id", conv_id)
                .eq("org_id", org_id)
                .eq("user_id", uid)
                .limit(1)
                .execute
            )
            if owned.data:
                return conv_id
            # Create path only — test credentials default-deny outside isolated org.
            assert_conversation_create_allowed(org_id, actor_id=uid)
            from app.services.speculative_execution import current_scope

            scope = current_scope()
            if scope is not None:
                # Unconfirmed speech never creates a conversation row; adoption replays this.
                scope.defer(
                    "conversation.create",
                    lambda: self.ensure_owned_conversation(
                        org_id=org_id, user_id=uid, conversation_id=conv_id, title=title, client=client
                    ),
                )
                return conv_id
            now = datetime.now(timezone.utc).isoformat()
            safe_title = (title or "New conversation").strip()[:80] or "New conversation"
            await run_io(
                db.table("conversations").insert(
                    {
                        "id": conv_id,
                        "org_id": org_id,
                        "user_id": uid,
                        "title": safe_title,
                        "preview": safe_title[:200],
                        "message_count": 0,
                        "task_state": dict(DEFAULT_TASK_STATE),
                        "created_at": now,
                        "updated_at": now,
                    }
                ).execute
            )
            return conv_id
        except ConversationWriteBlockedError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "ensure_owned_conversation failed conversation_id=%s error=%s",
                conv_id,
                exc,
            )
            return conv_id

    async def remember_clarification(
        self,
        conversation_id: str,
        org_id: str,
        parameter: str,
        value: str,
    ) -> None:
        await self.update_task_state(
            conversation_id,
            org_id,
            {"clarified_params": {parameter: value}},
        )

    async def remember_rejected_option(
        self,
        conversation_id: str,
        org_id: str,
        option: str,
    ) -> None:
        await self.update_task_state(
            conversation_id,
            org_id,
            {"rejected_options": [option]},
        )

    async def get_current_plan(
        self,
        conversation_id: str,
        org_id: str,
    ) -> dict[str, Any] | None:
        state = await self.get_task_state(conversation_id, org_id)
        plan = state.get("current_plan")
        return plan if isinstance(plan, dict) else None


_conversation_state_service: ConversationStateService | None = None


def get_conversation_state_service(settings: Settings | None = None) -> ConversationStateService:
    global _conversation_state_service
    if _conversation_state_service is None or settings is not None:
        _conversation_state_service = ConversationStateService(settings)
    return _conversation_state_service
