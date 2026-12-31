"""3.0-I governed spoken WRITE — confirm vs yes-wait, bound to PendingAction.

Never invoke a WRITE on hold, stale, foreign, or ambiguous speech.
Typed and spoken share this classifier. Not a second voice runtime.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import uuid4

from app.services.approval_expectation import OTHER_ENVIRONMENT, OTHER_ENVIRONMENT_MESSAGE, from_other_environment

SpokenWriteDecision = Literal[
    "confirm",
    "hold_commit",
    "reject",
    "clarify",
    "stale",
    "none",
]

AUDIT_SPOKEN_WRITE = "spoken_write.classified"
PENDING_WRITE_TTL_SECONDS = 30 * 60
_TERMINAL = frozenset(
    {
        "cancelled",
        "declined",
        "rejected",
        "completed",
        "executed",
        "verified",
        "expired",
        "failed",
    }
)


def is_unfinished(pending: dict[str, Any]) -> bool:
    """Whether it may still run or be answered. A plan no app here can do, or whose step failed, is over."""
    status = str(pending.get("status") or "").strip().lower()
    return status not in _TERMINAL and status != "blocked" and not pending.get("step_failed")


_IN_FLIGHT = frozenset({"executing", "claimed"})
_AWAITING = frozenset(
    {
        "awaiting_confirm",
        "awaiting_admin_approval",
        "awaiting_user",
        "awaiting_user_confirmation",
        "awaiting_approval",
    }
)

# "yes wait" / "yeah, hold on" is not approval. Bare "wait" stays DECLINE.
_YES_WAIT_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|y|ok|okay|sure)[,.\s]+"
    r"(?:wait|hold(?:\s+on)?|not\s+yet|pause|hang\s+on)"
    r"(?:\s+(?:a\s+)?(?:second|minute|moment|please))?\s*[.!]?\s*$",
    re.I,
)
_NATURAL_CONFIRM_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|y|ok|okay|sure)[,.\s]+"
    r"(?:please\s+)?(?:create|do|send|approve|run|execute)(?:\s+it)?(?:\s+now)?"
    r"(?:\s+the\s+\w+)?"
    r"\s*[.!]?\s*$"
    # "Okay, go ahead." / "Sounds good, send it." / "Yes please." / "Yeah, go for it."
    r"|^\s*(?:(?:yes|yeah|yep|ok|okay|sure|alright|all right|great|perfect|"
    r"sounds good|looks good|that'?s (?:good|great|fine|perfect))[,.!\s]+)?"
    r"(?:go ahead|go for it|send it|ship it|do it|please do|"
    r"that works|looks good|sounds good)(?:\s+(?:and\s+)?send it)?(?:\s+now)?"
    r"(?:,?\s+(?:please|thanks|thank you))?\s*[.!]?\s*$"
    r"|^\s*(?:yes|yeah|yep|ok|okay|sure)[,\s]+please\s*[.!]?\s*$",
    re.I,
)
_AMBIGUOUS_RE = re.compile(
    r"(?is)\b("
    r"maybe|i think|not sure|inaudible|kind of|sort of|"
    r"if you want|whatever|i guess|probably"
    r")\b|^\s*(?:uh|um|huh|err)\s*[.?!]?\s*$"
)
_BARE_CONFIRM = frozenset(
    {
        "yes",
        "y",
        "yeah",
        "yep",
        "ok",
        "okay",
        "confirm",
        "run",
        "execute",
        "approve",
    }
)
_VENDORS = (
    "hubspot",
    "gmail",
    "apollo",
    "slack",
    "zendesk",
    "quickbooks",
    "google ads",
    "google_ads",
)


@dataclass(frozen=True)
class SpokenWriteApproval:
    decision: SpokenWriteDecision
    invoke_allowed: bool
    pending_action_id: str | None
    pending_target: str | None
    reason: str
    matched: bool
    invoke_action: str | None = None
    org_id: str | None = None
    actor_id: str | None = None
    conversation_id: str | None = None

    def as_trace(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "invoke_allowed": self.invoke_allowed,
            "pending_action_id": self.pending_action_id,
            "pending_target": self.pending_target,
            "reason": self.reason,
            "matched": self.matched,
            "invoke_action": self.invoke_action,
            "org_id": self.org_id,
            "actor_id": self.actor_id,
            "conversation_id": self.conversation_id,
            "provider_invoked": False if not self.invoke_allowed else None,
        }


def pending_write_row(task_state: dict[str, Any] | None) -> dict[str, Any]:
    state = task_state if isinstance(task_state, dict) else {}
    for key in ("pending_action", "pending_task", "offered_action"):
        row = state.get(key)
        if isinstance(row, dict) and row:
            return row
    return {}


def pending_write_action_id(task_state: dict[str, Any] | None) -> str | None:
    state = task_state if isinstance(task_state, dict) else {}
    row = pending_write_row(state)
    for field in ("id", "pending_action_id", "action_id"):
        value = row.get(field)
        if value:
            return str(value)
    plan = state.get("execution_plan") if isinstance(state.get("execution_plan"), dict) else {}
    if plan.get("pending_action_id"):
        return str(plan.get("pending_action_id"))
    return None


def stamp_pending_write_binding(
    pending: dict[str, Any] | None,
    *,
    org_id: str,
    actor_id: str | None,
    conversation_id: str | None,
    invoke_action: str | None = None,
) -> dict[str, Any]:
    """Attach org/actor/conversation/expiry onto an existing pending_task. No new store."""
    out = dict(pending) if isinstance(pending, dict) else {}
    if not out.get("id") and not out.get("pending_action_id"):
        out["id"] = str(uuid4())
    out["org_id"] = str(org_id or out.get("org_id") or "")
    if actor_id:
        out["actor_id"] = str(actor_id)
    if conversation_id:
        out["conversation_id"] = str(conversation_id)
    action = str(invoke_action or out.get("invoke_action") or "").strip()
    from app.core.safe_dict import safe_normalize_stored_dict

    params = safe_normalize_stored_dict(out, key="params")
    if not action:
        action = str(params.get("invoke_action") or "").strip()
    if action:
        out["invoke_action"] = action
        params.setdefault("invoke_action", action)
        out["params"] = params
    if not out.get("expires_at"):
        out["expires_at"] = (
            datetime.now(timezone.utc) + timedelta(seconds=PENDING_WRITE_TTL_SECONDS)
        ).isoformat()
    return out


def format_spoken_hold_commit(*, pending_action_id: str | None = None) -> str:
    del pending_action_id  # kept for callers; ids never go in spoken copy
    return "I'm holding off on this. I won't send or change anything until you say **yes**."


def format_spoken_clarify() -> str:
    return (
        "I'm not sure that was a yes. Say yes and I'll go ahead, "
        "or tell me what to change. I won't do anything until then."
    )


def format_spoken_stale(*, reason: str) -> str:
    if reason in {"already_done", "pending_completed"}:
        return "That's already been taken care of, so I won't run it again."
    if reason in {"already_claimed", "pending_in_flight"}:
        return "That's already running, so I won't start it a second time."
    if reason in {"pending_expired", "expired"}:
        return "That approval expired. I can set it up again if you still want it."
    if reason == "approval_revised":
        return (
            "The draft changed after I read it to you, so I haven't sent it. "
            "Ask me to read it again, or say what to change."
        )
    if reason == OTHER_ENVIRONMENT:
        return OTHER_ENVIRONMENT_MESSAGE
    if reason == "approval_not_read_back":
        return "I haven't read you that draft yet, so I haven't sent it. Ask me to read it to you first."
    return "That isn't waiting on your okay anymore, so I won't run it."


def format_spoken_unauthorized() -> str:
    return "You can't approve this action for another person or organization."


def _parse_expiry(raw: str | None) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


# Statuses in which the pending write waits for the user's own yes. A write
# queued for an admin has its own approval lifecycle and is not covered here.
_USER_CONFIRM_STATUSES = frozenset({"awaiting_confirm", "awaiting_plan_confirm", "awaiting_step_confirm"})


def confirm_target_refusal(pending: dict[str, Any] | None, expected_pending_id: str | None) -> str | None:
    """Why an explicit confirm may not act on ``pending`` (C04 a1), or None.

    ``pending_action_mismatch``: the confirm names a proposal other than the one
    pending now (a newer or revised proposal, or a pending task without an id).
    ``pending_other_environment``: it was prepared in another environment.
    ``pending_expired``: the proposal waits for the user's yes past ``expires_at``.
    """
    if from_other_environment(pending):
        return OTHER_ENVIRONMENT
    row = pending if isinstance(pending, dict) else {}
    expected = str(expected_pending_id or "").strip()
    if expected:
        current = str(row.get("id") or row.get("pending_action_id") or "").strip()
        if current != expected:
            return "pending_action_mismatch"
    if str(row.get("status") or "") in _USER_CONFIRM_STATUSES:
        expiry = _parse_expiry(str(row.get("expires_at") or "") or None)
        if expiry is not None and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry is not None and expiry <= datetime.now(timezone.utc):
            return "pending_expired"
    return None


CONFIRM_TARGET_REFUSAL_MESSAGES = {
    OTHER_ENVIRONMENT: OTHER_ENVIRONMENT_MESSAGE,
    "pending_action_mismatch": "That approval is for an earlier version of this action. Review the current one and approve it again.",
    "pending_expired": "That approval has expired. Ask me to prepare the action again.",
}


def _pending_invoke_action(row: dict[str, Any]) -> str | None:
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    for key in ("invoke_action", "action", "action_key"):
        value = row.get(key) or params.get(key)
        if value:
            return str(value)
    return None


def _pending_integration(row: dict[str, Any]) -> str:
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    return str(row.get("integration") or params.get("integration") or "").strip().lower()


def _mentions_unrelated_vendor(text: str, pending_integration: str) -> bool:
    lowered = (text or "").lower()
    mentioned = [vendor for vendor in _VENDORS if vendor in lowered]
    if not mentioned or not pending_integration:
        return False
    pending = pending_integration.replace("_", " ")
    return all(pending not in vendor and vendor not in pending for vendor in mentioned)


def classify_spoken_write_approval(
    message: str,
    *,
    task_state: dict[str, Any] | None = None,
    expected_pending_id: str | None = None,
    expected_org_id: str | None = None,
    expected_actor_id: str | None = None,
    expected_conversation_id: str | None = None,
) -> SpokenWriteApproval:
    """Bind confirm/hold to the staged PendingAction. Hold never allows invoke."""
    from app.services.conversational_execution_service import CONFIRM_PATTERN, DECLINE_PATTERN
    from app.services.reference_resolver import _pending_confirmation_target

    text = (message or "").strip()
    state = task_state if isinstance(task_state, dict) else {}
    row = pending_write_row(state)
    pending_id = pending_write_action_id(state)
    pending_target = _pending_confirmation_target(state)
    invoke_action = _pending_invoke_action(row)
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    pending_org = str(row.get("org_id") or params.get("org_id") or "").strip() or None
    pending_actor = str(row.get("actor_id") or params.get("actor_id") or "").strip() or None
    pending_conv = str(row.get("conversation_id") or params.get("conversation_id") or "").strip() or None
    expected = str(expected_pending_id or pending_id or "").strip() or None
    status = str(row.get("status") or "").strip().lower()

    def _result(
        decision: SpokenWriteDecision,
        *,
        invoke_allowed: bool,
        reason: str,
        matched: bool,
    ) -> SpokenWriteApproval:
        return SpokenWriteApproval(
            decision=decision,
            invoke_allowed=invoke_allowed,
            pending_action_id=expected,
            pending_target=pending_target,
            reason=reason,
            matched=matched,
            invoke_action=invoke_action,
            org_id=pending_org,
            actor_id=pending_actor,
            conversation_id=pending_conv,
        )

    if not text:
        return _result("none", invoke_allowed=False, reason="empty_message", matched=False)

    # A control clause remains authoritative when STT appends another sentence:
    # "Yes, wait. Hold on." must hold the pending write, never become approval.
    control_clause = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    if _YES_WAIT_RE.match(text) or _YES_WAIT_RE.match(control_clause):
        return _result("hold_commit", invoke_allowed=False, reason="yes_wait_hold_commit", matched=True)

    # A later hesitation or stop clause vetoes an earlier affirmative.
    # Fail closed on natural STT punctuation and filler variants.
    normalized = re.sub(r"[^a-z0-9']+", " ", text.lower().replace("’", "'").replace("‘", "'")).strip()
    affirmative_prefix = re.match(r"^(?:yes|yeah|yep|y|ok|okay|sure)\b", normalized)
    hold_words = re.search(
        r"\b(?:wait|hold on|hold up|pause|hang on|not yet|one second|"
        r"just a second|give me a second|stop|don't|do not)\b", normalized
    )
    if affirmative_prefix and hold_words:
        return _result("hold_commit", invoke_allowed=False,
                       reason="yes_wait_hold_commit", matched=True)

    # STT may omit punctuation between two explicit negative clauses:
    # "Cancel it do not send anything" must retain the same veto as the
    # punctuated recording. Match only bounded, explicit negative commands;
    # this never expands the affirmative/authorization path.
    negative_control = re.fullmatch(
        r"(?:(?:cancel|abort|stop) (?:it|that|this) )?"
        r"(?:please )?(?:do not|don't|dont) (?:send|run|execute|create|approve)"
        r"(?: (?:it|that|this|anything))?(?: please)?",
        normalized,
    )
    if negative_control or DECLINE_PATTERN.match(text) or DECLINE_PATTERN.match(control_clause):
        return _result("reject", invoke_allowed=False, reason="spoken_reject", matched=bool(pending_target))

    if _AMBIGUOUS_RE.search(text) and re.match(r"(?i)^\s*(?:yes|yeah|yep|ok|okay|sure)\b", text):
        return _result("clarify", invoke_allowed=False, reason="ambiguous_spoken_confirm", matched=True)

    looks_confirm = bool(
        CONFIRM_PATTERN.match(text)
        or _NATURAL_CONFIRM_RE.match(text)
        or text.lower() in _BARE_CONFIRM
    )
    if not looks_confirm:
        return _result("none", invoke_allowed=False, reason="no_spoken_write_match", matched=False)

    if _AMBIGUOUS_RE.search(text):
        return _result("clarify", invoke_allowed=False, reason="ambiguous_spoken_confirm", matched=True)

    if expected_pending_id and pending_id and str(pending_id) != str(expected_pending_id):
        return _result("none", invoke_allowed=False, reason="pending_action_mismatch", matched=False)

    if expected_org_id and pending_org and str(pending_org) != str(expected_org_id):
        return _result("stale", invoke_allowed=False, reason="foreign_org", matched=True)
    if expected_actor_id and pending_actor and str(pending_actor) != str(expected_actor_id):
        return _result("stale", invoke_allowed=False, reason="foreign_actor", matched=True)
    if expected_conversation_id and pending_conv and str(pending_conv) != str(expected_conversation_id):
        return _result("stale", invoke_allowed=False, reason="foreign_conversation", matched=True)

    expiry = _parse_expiry(str(row.get("expires_at") or "") or None)
    if expiry is not None and expiry <= datetime.now(timezone.utc):
        return _result("stale", invoke_allowed=False, reason="pending_expired", matched=True)

    if status in _TERMINAL:
        reason = "already_done" if status in {"completed", "executed", "verified"} else f"pending_{status}"
        return _result("stale", invoke_allowed=False, reason=reason, matched=True)
    if status in _IN_FLIGHT:
        return _result("stale", invoke_allowed=False, reason="already_claimed", matched=True)
    if status == "awaiting_params":
        # Still collecting details: a "yes" here approves nothing and is not
        # stale either. The draft's own repair path answers it (what is still
        # missing), so it is not this classifier's to refuse.
        return _result("none", invoke_allowed=False, reason="pending_collecting_details", matched=False)
    if status and status not in _AWAITING:
        return _result("stale", invoke_allowed=False, reason=f"pending_{status}", matched=True)

    if _mentions_unrelated_vendor(text, _pending_integration(row)):
        return _result("clarify", invoke_allowed=False, reason="unrelated_vendor_confirm", matched=True)

    # Nothing is staged, so this yes answers whatever was just said, in Voice as in Chat. It approves nothing: anything staged
    # while the turn runs is still checked against the version that was read back before it can go ahead.
    if not pending_target and not row:
        return _result("confirm", invoke_allowed=False, reason="no_pending_confirmation", matched=False)

    from app.services.approval_expectation import approval_mismatch_reason

    # The confirmation answers the version that was read back (bound by the
    # voice turn), not whatever is staged now.
    mismatch = approval_mismatch_reason(row)
    if mismatch is not None:
        return _result("stale", invoke_allowed=False, reason=mismatch, matched=True)

    if not pending_target:
        return _result("confirm", invoke_allowed=False, reason="no_pending_confirmation", matched=False)

    return _result("confirm", invoke_allowed=True, reason=f"confirm_{pending_target}", matched=True)

