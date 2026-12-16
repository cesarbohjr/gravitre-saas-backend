"""Which voice connection owns a conversation, and what a new one recovers.

A browser that drops and reconnects opens a second socket on the same
conversation while the first one's work may still be running (a dropped
socket does not cancel an approved write that already reached its provider).
Three rules keep that safe:

* Ownership. The newest connection owns the conversation. Claiming it marks
  the older connection in this process ``superseded``: its speech and audio
  are no longer delivered and its client is told so. Its uncommitted turn
  work is cancelled. This does not cancel a provider call already dispatched
  or discard records of effects that really occurred.
* Stop markers carry the connection token (``chat_turn_cancel_service``), so
  the old socket closing cannot clear a "cancel" the new connection armed.
* Recovery. A turn that reached a write and ended while its connection was
  gone or superseded leaves ``voice_undelivered_outcome`` in task_state. The
  next connection classifies the conversation's write as completed, failed,
  pending, cancelled, in progress or unknown from the existing records and
  tells the user once. Nothing is ever re-run: an unknown outcome goes
  through the existing reconcile-before-claim path if the user asks again.

The registry is process-local (a socket's turns run in its process); the
Redis key lets a connection on another worker see it was superseded.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

OWNER_TTL_SECONDS = 6 * 60 * 60
_KEY_PREFIX = "voice:conn:"
_SEQ_KEY = "voice:conn-seq"

#: task_state key a connection leaves when a write outcome was not delivered.
UNDELIVERED_KEY = "voice_undelivered_outcome"

#: A claimed write younger than this is reported as still in progress; older
#: and still without an outcome, it is unknown (its worker may have died).
IN_PROGRESS_MAX_AGE_S = 120.0

COMPLETED = "completed"
FAILED = "failed"
PENDING = "pending"
CANCELLED = "cancelled"
IN_PROGRESS = "in_progress"
UNKNOWN = "unknown"
NOTHING = "none"

_DONE = frozenset({"executed", "completed", "verified"})
_FAILED = frozenset({"failed"})
_AWAITING = frozenset({"awaiting_confirm", "awaiting_params", "awaiting_admin_approval", "awaiting_user"})
_CLAIMED = frozenset({"executing", "claimed"})
_UNCERTAIN = frozenset({"outcome_uncertain", "awaiting_reconciliation", "verification_inconclusive", "flagged_for_review"})
_CANCELLED = frozenset({"cancelled", "canceled", "withdrawn", "rejected"})


@dataclass
class _Holder:
    token: str
    session: Any
    on_superseded: Callable[[], Any] | None
    claimed_at: float
    #: Claim sequence from Redis (INCR, so unique and ordered across
    #: workers); None when the claim never reached Redis.
    seq: int | None = None


_lock = threading.Lock()
_owners: dict[str, _Holder] = {}
# Older connections of a conversation still alive in this process.
_superseded: dict[str, list[_Holder]] = {}


def _key(org_id: str, conversation_id: str) -> str:
    return f"{org_id}:{conversation_id}"


# Set the owner only if no later claim got there first; returns the previous value.
_CLAIM_IF_NEWER = """
local cur = redis.call('GET', KEYS[1])
if cur then
  local s = tonumber(string.match(cur, '@(%d+)$')) or 0
  if s > tonumber(ARGV[2]) then return cur end
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
return cur
"""


def _parse_owner(value: Any) -> tuple[str, int]:
    """(token, claim sequence) from the shared key; 0 when it carries none."""
    text = value.decode() if isinstance(value, bytes) else str(value)
    token, _, stamp = text.partition("@")
    try:
        return token, int(stamp)
    except ValueError:
        return token, 0


def _redis(settings: Any | None) -> Any | None:
    try:
        from app.config import get_settings
        from app.core.redis_client import get_redis_client

        return get_redis_client(settings or get_settings())
    except Exception:  # noqa: BLE001
        return None


def claim_conversation(
    org_id: str | None,
    conversation_id: str | None,
    session: Any,
    *,
    settings: Any | None = None,
    on_superseded: Callable[[], Any] | None = None,
) -> str | None:
    """Claim ownership, or fence this session if a newer shared claim won.

    Returns the previous or winning owner's token, if known.
    """
    oid = str(org_id or "").strip()
    cid = str(conversation_id or "").strip()
    token = str(getattr(session, "connection_token", "") or "")
    if not oid or not cid or not token:
        return None
    key = _key(oid, cid)
    with _lock:
        previous = _owners.get(key)
        holder = _Holder(token, session, on_superseded, time.monotonic())
        _owners[key] = holder
        if previous is not None and previous.token != token:
            _superseded.setdefault(key, []).append(previous)
            _superseded[key] = _superseded[key][-4:]
    previous_token = previous.token if previous is not None else None
    # Fence the old local turn before any Redis round trip. Its provider I/O
    # may run on a worker thread even while this connection claim is blocked.
    replaced = previous if previous is not None and previous.token != token else None
    notify_replaced = replaced is not None and _fence_superseded_turn(replaced)
    redis = _redis(settings)
    if redis is not None:
        try:
            # One global counter that never expires: a sequence never restarts,
            # so a later claim always carries a higher number than any live one.
            seq = int(redis.incr(_SEQ_KEY))
            old = redis.eval(
                _CLAIM_IF_NEWER, 1, _KEY_PREFIX + key, f"{token}@{seq}", seq, OWNER_TTL_SECONDS
            )
            holder.seq = seq
            if old is not None:
                shared_owner, shared_seq = _parse_owner(old)
                if shared_owner != token and shared_seq > seq:
                    # The Lua script did not install us. A reconnect that
                    # spent longer in flight must not start recovery or leave
                    # an active local turn for the newer owner to overtake.
                    previous_token = shared_owner
                    if _fence_superseded_turn(holder):
                        _notify_superseded(holder)
                elif previous_token is None:
                    previous_token = shared_owner
        except Exception as exc:  # noqa: BLE001
            logger.debug("voice_connection_claim_redis_failed error=%s", exc)
    if notify_replaced and replaced is not None:
        _notify_superseded(replaced)
    logger.info(
        "voice_connection_claimed conversation_id=%s superseded=%s", cid, bool(previous_token)
    )
    return previous_token


def _fence_superseded_turn(holder: _Holder) -> bool:
    session = holder.session
    if session is None:
        return False
    try:
        with _lock:
            if getattr(session, "superseded", False):
                return False
            session.superseded = True
    except Exception:
        logger.debug("voice_connection_supersede_marker_failed", exc_info=True)
        return False
    try:
        cancel = getattr(session, "cancel_turn_work", None)
        if callable(cancel):
            cancel("connection_superseded")
    except Exception:
        logger.debug("voice_connection_supersede_fence_failed", exc_info=True)
    return True


def _notify_superseded(holder: _Holder) -> None:
    if holder.on_superseded is not None:
        try:
            holder.on_superseded()
        except Exception:
            logger.debug("voice_connection_superseded_callback_failed", exc_info=True)


def is_current_connection(
    org_id: str | None,
    conversation_id: str | None,
    token: str | None,
    *,
    settings: Any | None = None,
) -> bool:
    """False once a newer connection claimed the conversation (any worker)."""
    oid = str(org_id or "").strip()
    cid = str(conversation_id or "").strip()
    if not oid or not cid or not token:
        return True
    key = _key(oid, cid)
    with _lock:
        holder = _owners.get(key)
    if holder is not None and (
        holder.token != token or getattr(holder.session, "superseded", False)
    ):
        return False
    redis = _redis(settings)
    if redis is not None:
        try:
            value = redis.get(_KEY_PREFIX + key)
            if value is not None:
                owner, seq = _parse_owner(value)
                if owner == token:
                    return True
                if holder is None:
                    return False
                if holder.seq is None:
                    # Our claim never reached Redis: its value says nothing
                    # about us. Ownership is in-process only until reconnect.
                    return True
                # Claims only ever replace a lower sequence, so another token
                # there with a higher one is a newer connection.
                if seq <= holder.seq:
                    return True
                # Once loss is witnessed, retire the old work locally. A
                # subsequent shared-store outage cannot revive its turn.
                if _fence_superseded_turn(holder):
                    _notify_superseded(holder)
                return False
        except Exception:
            logger.debug("voice_connection_owner_read_failed", exc_info=True)
    return True


def release_conversation(org_id: str | None, conversation_id: str | None, token: str | None) -> None:
    """Socket closed: forget it. Never removes a newer owner."""
    oid = str(org_id or "").strip()
    cid = str(conversation_id or "").strip()
    if not oid or not cid or not token:
        return
    key = _key(oid, cid)
    with _lock:
        holder = _owners.get(key)
        if holder is not None and holder.token == token:
            _owners.pop(key, None)
        older = [h for h in _superseded.get(key, []) if h.token != token]
        if older:
            _superseded[key] = older
        else:
            _superseded.pop(key, None)


def cancel_superseded_work(org_id: str | None, conversation_id: str | None, reason: str) -> float | None:
    """Cancel the uncommitted work of older connections in this process.

    Called when the user cancels on the replacement connection: the work the
    old connection is still running gets its turn token cancelled, so a write
    that has not committed is refused. A write that already committed is not
    undone (nothing can). Returns the earliest claim time of those connections
    (monotonic), for reading their write effects, or None.
    """
    oid = str(org_id or "").strip()
    cid = str(conversation_id or "").strip()
    if not oid or not cid:
        return None
    with _lock:
        holders = list(_superseded.get(_key(oid, cid), []))
    earliest: float | None = None
    for holder in holders:
        earliest = holder.claimed_at if earliest is None else min(earliest, holder.claimed_at)
        token = getattr(holder.session, "turn_cancellation", None)
        cancel = getattr(token, "cancel", None)
        if callable(cancel):
            try:
                cancel(reason)
            except Exception:
                logger.debug("voice_superseded_cancel_failed", exc_info=True)
    return earliest


def has_superseded_work(org_id: str | None, conversation_id: str | None) -> bool:
    """An older connection of this conversation is still running a turn in this process."""
    oid = str(org_id or "").strip()
    cid = str(conversation_id or "").strip()
    if not oid or not cid:
        return False
    with _lock:
        holders = list(_superseded.get(_key(oid, cid), []))
    return any(bool(getattr(h.session, "work_active", False)) for h in holders)


def reset_for_tests() -> None:
    with _lock:
        _owners.clear()
        _superseded.clear()


@dataclass(frozen=True)
class RecoveredOutcome:
    kind: str
    label: str = ""
    summary: str = ""
    #: True when the user has not been told yet (announce once).
    undelivered: bool = False
    outcome_verified: bool = False
    verification_pending: bool = False

    @property
    def should_announce(self) -> bool:
        if self.kind in (UNKNOWN, IN_PROGRESS):
            return True
        return self.undelivered and self.kind in (COMPLETED, FAILED, CANCELLED)


def _parse_ts(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def _label(pending: dict[str, Any]) -> str:
    result = pending.get("result") if isinstance(pending.get("result"), dict) else {}
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    for source in (result, pending, params):
        for field in ("task_label", "title", "label"):
            value = str(source.get(field) or "").strip()
            if value:
                return value
    return ""


def classify_recovery(
    task_state: dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> RecoveredOutcome:
    """What happened to the conversation's latest write, from existing records only."""
    state = task_state if isinstance(task_state, dict) else {}
    if state.get("_unavailable"):
        return RecoveredOutcome(NOTHING)
    marker = state.get(UNDELIVERED_KEY) if isinstance(state.get(UNDELIVERED_KEY), dict) else None
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else None
    if pending is None:
        if marker and str(marker.get("status") or "") in _CANCELLED:
            return RecoveredOutcome(CANCELLED, label=str(marker.get("label") or ""), undelivered=True)
        return RecoveredOutcome(NOTHING)
    status = str(pending.get("status") or "").strip().lower()
    label = _label(pending)
    result = pending.get("result") if isinstance(pending.get("result"), dict) else {}
    summary = str(result.get("body") or "").strip()
    undelivered = marker is not None
    if status in _DONE:
        from app.services.outcome_verification import evidence_is_verified

        return RecoveredOutcome(COMPLETED, label, summary, undelivered, outcome_verified=evidence_is_verified(result))
    if status in _FAILED:
        return RecoveredOutcome(FAILED, label, summary, undelivered)
    if status in _AWAITING:
        return RecoveredOutcome(PENDING, label, "", undelivered)
    if status in _CANCELLED:
        return RecoveredOutcome(CANCELLED, label, "", undelivered)
    if status == "verifying":
        return RecoveredOutcome(IN_PROGRESS, label, "", True, verification_pending=True)
    if status in _UNCERTAIN:
        return RecoveredOutcome(UNKNOWN, label, "", True)
    if status in _CLAIMED:
        claimed = _parse_ts(pending.get("claimed_at"))
        clock = now or datetime.now(UTC)
        if clock.tzinfo is None:
            clock = clock.replace(tzinfo=UTC)
        if claimed is not None and (clock - claimed).total_seconds() < IN_PROGRESS_MAX_AGE_S:
            return RecoveredOutcome(IN_PROGRESS, label, "", True)
        return RecoveredOutcome(UNKNOWN, label, "", True)
    return RecoveredOutcome(NOTHING)


def _named(label: str, fallback: str) -> str:
    text = (label or "").strip().rstrip(".")
    return f"\"{text}\"" if text else fallback


def recovery_line(outcome: RecoveredOutcome) -> str:
    """One spoken line telling the user what happened while they were away."""
    what = _named(outcome.label, "the action you approved")
    if outcome.kind == COMPLETED:
        if outcome.outcome_verified:
            return f"Before we got cut off, {what} went through."
        return f"I can't confirm whether {what} went through before we got cut off."
    if outcome.kind == FAILED:
        return f"The task was marked failed. I can't confirm whether {what} went through."
    if outcome.kind == CANCELLED:
        return f"{what} was marked cancelled. I can't confirm whether it had already gone through."
    if outcome.kind == IN_PROGRESS and outcome.verification_pending:
        return f"The provider accepted {what}, but independent confirmation is pending. I won't send it again."
    if outcome.kind == IN_PROGRESS:
        return f"{what[0].upper()}{what[1:]} is still going out. Ask me in a moment and I'll confirm it."
    if outcome.kind == UNKNOWN:
        return (
            f"We got cut off while {what} was being sent, and I can't confirm whether it went through. "
            "I won't send it again unless you ask me to check."
        )
    return ""


def undelivered_marker(*, status: str, label: str, connection: str) -> dict[str, Any]:
    return {
        "status": status,
        "label": label,
        "connection": connection,
        "at": datetime.now(UTC).isoformat(),
    }
