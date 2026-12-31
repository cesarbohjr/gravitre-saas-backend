"""Intent Gateway — sole Policy Enforcement Point before CognitiveTurnKernel.

Industry pattern: one deterministic AI Gateway between every user turn and
full reasoning. Candidates may *propose*. Only this module may *accept*.

Phase 0 inventory (code search 2026-09-10, not memory):

  1. IA nav FAQ          frontend_ia_nav_faq.match_frontend_ia_nav_faq
  2. Response cache       assistant._RESPONSE_CACHE / _response_cache_eligible
  3. Ambiguous-open       conversational_turn_gate.ambiguous_open_clarify_reply
  4. Venting detector      conversational_turn_gate.is_human_moment_venting_no_ask
  5. Definition brief     conversational_turn_gate.definition_brief_reply
  6. Channel override      unified_turn_pending_live.resolve_unified_live_channel_override_reply
  7. Meta-capability       unified_turn_pending_live.resolve_unified_live_meta_capability_reply
  8. Spoken lite-path     operator_task_intent.use_spoken_lite_path (conversation_tier light only; skips enrichments, not the kernel)
  9. Spoken LIVE stream    operator_task_intent.spoken_should_stream_live_deltas (modality after kernel)
 10. KB-empty skip         cognitive_turn_kernel conversational spoken KNOWLEDGE skip
 11. Pending-reply         unified_turn_pending_live.resolve_unified_live_pending_reply
                           (kernel continuation, not a new-request shortcut)
 11b. Spoken yes-wait hold spoken_write_approval hold_commit (before kernel / PERCEIVE)
 12. Phrase-bank exit      agent_intelligence should_offer_conversational_path
 13. Correction recall    conversational_turn_gate.correction_recall_pushback_reply

Not shortcuts (do not answer without kernel): tool narrowing, sentiment,
speculative read-warm, retrieve_plan_gate, pack-common orch, connector mapper.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from app.services.approval_expectation import current_environment
from app.services.operator_task_intent import is_operator_task_shaped

logger = logging.getLogger(__name__)

# One threshold. Candidates do not get a private bar.
INTENT_GATEWAY_THRESHOLD = 0.92

# Exact matcher hits are high-confidence by construction (binary, narrow regex).
_MATCH_CONFIDENCE = 0.95
_CACHE_CONFIDENCE = 0.92
_PHRASE_BANK_CONFIDENCE = 0.93

_RESPONSE_CACHE_TTL = 300.0
_RESPONSE_CACHE: dict[str, tuple[float, str, list[str]]] = {}

_GREETING_BANK = {
    "greeting": "Hey! What's on your mind?",
    "thanks": "You're welcome.",
    "banter": "Ha, fair enough.",
    "how_are_you": "Doing well, thanks. How's your day going?",
    "decline": "No problem.",
}

_HOW_ARE_YOU_RE = re.compile(
    r"(?i)^\s*(?:(?:hey|hi|hello)[,.!\s]+)?(?:how'?s\s+it\s+going|"
    r"how\s+are\s+you|how\s+are\s+things|how(?:'s|\s+is)\s+your\s+day)[?!.\s]*$"
)


def _last_assistant_asked(history: list[dict[str, Any]] | None) -> bool:
    """True when the previous assistant turn ended on a question or an offer."""
    from app.services.offered_action_continuation import _OFFER_RE, last_assistant_text

    last = last_assistant_text(history).strip()
    if not last:
        return False
    tail = last.splitlines()[-1] if last.splitlines() else last
    return tail.rstrip().endswith("?") or bool(_OFFER_RE.search(tail))
_VENTING_REPLY = (
    "That sounds frustrating. When you're ready, tell me the specific thing you want done."
)


@dataclass(frozen=True)
class CandidateVerdict:
    candidate_id: str
    confidence: float
    answer: str
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GatewayContext:
    message: str
    spoken_mode: bool = False
    conversation_history: list[dict[str, Any]] | None = None
    task_state: dict[str, Any] | None = None
    org_id: str | None = None
    conversation_id: str | None = None
    user_id: str | None = None
    connected_integrations: list[str] | None = None
    client: Any = None
    settings: Any = None
    environment_name: str = "production"


@dataclass(frozen=True)
class GatewayDecision:
    action: Literal["shortcut", "fallthrough"]
    reason: str
    candidate_id: str | None = None
    confidence: float | None = None
    answer: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)


def _cache_key(org_id: str, conversation_id: str | None, question: str, user_id: str | None, environment: str | None) -> str:
    # Per person: an answer can come from a document that others may not read. And per environment.
    digest = hashlib.sha256(question.strip().lower().encode("utf-8")).hexdigest()[:16]
    conv = (conversation_id or "").strip() or "none"
    return f"{org_id}:{conv}:{user_id or 'none'}:{environment or current_environment()}:{digest}"


def response_cache_eligible(question: str) -> bool:
    from app.services.conversational_execution_service import CONFIRM_PATTERN, DECLINE_PATTERN

    text = (question or "").strip()
    if not text:
        return False
    from app.services.connector_discovery_context import is_inventory_followup

    if is_inventory_followup(text):
        return False
    if CONFIRM_PATTERN.match(text) or DECLINE_PATTERN.match(text):
        return False
    # Live account reads must revisit the connected source; an old refusal or
    # first-page response cannot stand in for a current provider total.
    from app.services.connector_semantic_registry import resolve_all_connectors_from_text
    business_records = re.search(r"(?i)\b(companies|contacts|leads|deals|invoices|tickets|records)\b", text)
    if (resolve_all_connectors_from_text(text) or business_records) and re.search(
        r"(?i)\b(how many|count|list|show|check|latest|current|refresh)\b", text
    ):
        return False
    if is_operator_task_shaped(text):
        return False
    from app.services.connector_status_reply_service import is_connector_status_question

    if is_connector_status_question(text):
        return False
    return True


def response_cache_put(
    org_id: str,
    conversation_id: str | None,
    question: str,
    answer: str,
    suggestions: list[str] | None = None,
    *,
    user_id: str | None = None,
    environment_name: str | None = None,
) -> None:
    if not response_cache_eligible(question):
        return
    _RESPONSE_CACHE[_cache_key(org_id, conversation_id, question, user_id, environment_name)] = (
        time.time(),
        answer,
        list(suggestions or []),
    )


def response_cache_get(
    org_id: str,
    conversation_id: str | None,
    question: str,
    *,
    user_id: str | None = None,
) -> tuple[str, list[str]] | None:
    if not response_cache_eligible(question):
        return None
    hit = _RESPONSE_CACHE.get(_cache_key(org_id, conversation_id, question, user_id, None))
    if not hit:
        return None
    ts, content, suggestions = hit
    if time.time() - ts >= _RESPONSE_CACHE_TTL:
        return None
    return content, suggestions


def response_cache_clear() -> None:
    _RESPONSE_CACHE.clear()


def _propose_nav_faq(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.frontend_ia_nav_faq import match_frontend_ia_nav_faq

    hit = match_frontend_ia_nav_faq(ctx.message)
    if not hit or not str(hit.get("answer") or "").strip():
        return None
    return CandidateVerdict(
        candidate_id="ia_nav_faq",
        confidence=_MATCH_CONFIDENCE,
        answer=str(hit["answer"]),
        extras={"hub": hit.get("hub")},
    )


def _is_immediate_resend(history: list[dict[str, Any]] | None, message: str, reply: str) -> bool:
    """True when history ends with (user: ``message``, assistant: ``reply``)."""
    rows = [r for r in (history or []) if isinstance(r, dict)]
    roles = [str(r.get("role") or "").strip().lower() for r in rows]
    if "assistant" not in roles:
        return False
    a = len(roles) - 1 - roles[::-1].index("assistant")
    if str(rows[a].get("content") or rows[a].get("text") or "").strip() != reply.strip():
        return False
    for i in range(a - 1, -1, -1):
        if roles[i] == "user":
            asked = str(rows[i].get("content") or rows[i].get("text") or "")
            # Same normalization as the cache key.
            return asked.strip().lower() == (message or "").strip().lower()
        if roles[i] == "assistant":
            return False
    return False


def _propose_response_cache(ctx: GatewayContext) -> CandidateVerdict | None:
    if not ctx.org_id:
        return None
    hit = response_cache_get(ctx.org_id, ctx.conversation_id, ctx.message, user_id=ctx.user_id)
    if not hit:
        return None
    content, suggestions = hit
    if not content.strip():
        return None
    # Only an immediate resend is absorbed: the last assistant message is the
    # cached reply AND the user message it answered is this same message. A
    # repeat after other turns runs a real turn (even if a later turn happened
    # to get the same text): the state may have changed, and replaying the old
    # reply skips the unified turn and its audit. No history means no hit.
    if not _is_immediate_resend(ctx.conversation_history, ctx.message, content):
        return None
    return CandidateVerdict(
        candidate_id="response_cache",
        confidence=_CACHE_CONFIDENCE,
        answer=content,
        extras={"suggestions": suggestions},
    )


def _propose_ambiguous_open(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.conversational_turn_gate import ambiguous_open_clarify_reply

    reply = ambiguous_open_clarify_reply(ctx.message)
    if not reply:
        return None
    return CandidateVerdict(
        candidate_id="ambiguous_open_clarify",
        confidence=_MATCH_CONFIDENCE,
        answer=reply,
    )


def _propose_definition_brief(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.conversational_turn_gate import definition_brief_reply

    reply = definition_brief_reply(ctx.message)
    if not reply:
        return None
    return CandidateVerdict(
        candidate_id="definition_brief",
        confidence=_MATCH_CONFIDENCE,
        answer=reply,
    )


def _propose_venting(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.conversational_turn_gate import is_human_moment_venting_no_ask

    if not is_human_moment_venting_no_ask(ctx.message):
        return None
    return CandidateVerdict(
        candidate_id="venting_no_ask",
        confidence=_MATCH_CONFIDENCE,
        answer=_VENTING_REPLY,
    )


def _propose_correction_recall(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.conversational_turn_gate import correction_recall_pushback_reply

    reply = correction_recall_pushback_reply(ctx.message, ctx.conversation_history)
    if not reply:
        return None
    return CandidateVerdict(
        candidate_id="correction_recall",
        confidence=_MATCH_CONFIDENCE,
        answer=reply,
    )


def _propose_phrase_bank(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.conversation_tier import is_social_repair
    from app.services.conversational_turn_gate import heuristic_turn_shape
    from app.services.pending_reply_classifier import has_pending_family

    from app.services.offered_action_continuation import is_confirm_utterance, is_decline_utterance

    # A pure apology acknowledges the person without revising, cancelling,
    # consuming approval, or executing the task they were discussing.
    if is_social_repair(ctx.message):
        answer = "No problem."
        if has_pending_family(ctx.task_state):
            # Say where the task stands so the person can pick it back up.
            from app.services.pending_reply_classifier import (
                build_pending_snapshot,
                format_pending_repair,
            )

            answer = format_pending_repair(build_pending_snapshot(ctx.task_state), "apology")
        return CandidateVerdict(
            candidate_id="phrase_bank",
            confidence=_PHRASE_BANK_CONFIDENCE,
            answer=answer,
            extras={"category": "social_repair", "provider_invoked": False},
        )
    if has_pending_family(ctx.task_state):
        return None
    decision = heuristic_turn_shape(ctx.message)
    if decision is None or decision.shape != "conversational":
        return None
    # "no thanks" / "sure" answer the question the assistant just asked; they
    # are not a greeting. Leave them to the offer / follow-up handling.
    replying = is_decline_utterance(ctx.message) or is_confirm_utterance(ctx.message)
    if replying and _last_assistant_asked(ctx.conversation_history):
        return None
    category = str(decision.category or "")
    if category in {"small_talk", "greeting"} and _HOW_ARE_YOU_RE.search(ctx.message or ""):
        category = "how_are_you"
    elif is_decline_utterance(ctx.message):
        category = "decline"
    elif category == "small_talk":
        # Open-ended social dialogue belongs to the existing reasoning path;
        # a greeting cannot answer a story, opinion, or personal follow-up.
        return None
    if category == "meta_capability":
        reply = "I can operate the tools connected in this workspace. Tell me the specific job."
    else:
        reply = _GREETING_BANK.get(category)
    if not reply:
        return None
    from app.services.offered_action_continuation import last_assistant_text

    if last_assistant_text(ctx.conversation_history).strip() == reply:
        return None
    if len((ctx.message or "").strip()) > 120:
        return None
    return CandidateVerdict(
        candidate_id="phrase_bank",
        confidence=_PHRASE_BANK_CONFIDENCE,
        answer=reply,
        extras={"category": category},
    )


async def _propose_channel_override(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.pending_reply_classifier import has_pending_family
    from app.services.unified_turn_pending_live import resolve_unified_live_channel_override_reply

    if has_pending_family(ctx.task_state):
        return None
    if not ctx.org_id:
        return None
    result = await resolve_unified_live_channel_override_reply(
        message=ctx.message,
        task_state=ctx.task_state,
        org_id=ctx.org_id,
        client=ctx.client,
        conversation_id=ctx.conversation_id,
        settings=ctx.settings,
    )
    text = str((result or {}).user_message or "").strip() if result is not None else ""
    if not text:
        return None
    return CandidateVerdict(
        candidate_id="channel_override",
        confidence=_MATCH_CONFIDENCE,
        answer=text,
    )


async def _propose_connector_status(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.connector_status_reply_service import answer_connector_status_question
    from app.services.pending_reply_classifier import has_pending_family

    if has_pending_family(ctx.task_state):
        return None
    if not ctx.org_id or ctx.client is None:
        return None
    settings = ctx.settings
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    try:
        result = answer_connector_status_question(
            ctx.message,
            client=ctx.client,
            org_id=ctx.org_id,
            settings=settings,
            connected_integrations=list(ctx.connected_integrations or []),
            conversation_history=ctx.conversation_history,
            environment_name=ctx.environment_name,
        )
    except Exception:  # noqa: BLE001
        return None
    text = str((result.text if result else "") or "").strip()
    if not text or result is None:
        return None
    return CandidateVerdict(
        candidate_id="connector_status",
        confidence=_MATCH_CONFIDENCE,
        answer=text,
        extras={
            "vendor_slug": result.vendor_slug,
            "state": result.state.value if result.state else None,
            "question_kind": result.kind.value,
            "status_tool_invoked": True,
            "verified_tool": result.source if result.source == "getConnectorStatus" else None,
            "returned_connector_types": (
                list(result.returned_connector_types)
                if result.returned_connector_types is not None
                else None
            ),
            "returned_connector_count": result.returned_connector_count,
        },
    )


async def _propose_goal_status(ctx: GatewayContext) -> GatewayDecision | None:
    """A plain question about one named Goal, answered from its record. Every other question about it is the model's."""
    from app.services.goal_status_reply_service import goal_asked_about

    answered = await _goal_status(ctx, ctx.message) if goal_asked_about(ctx.message) is not None else None
    if answered is None:
        return None
    return GatewayDecision(
        action="shortcut", reason="candidate_accepted", candidate_id="goal_status", confidence=_MATCH_CONFIDENCE,
        answer=answered[0], extras={"goal_progress": answered[1]},
    )


async def goal_status_said_first(ctx: GatewayContext) -> tuple[str, str, dict[str, Any]] | None:
    """``(question, answer, the read)`` for a message that opens with a plain Goal question and asks for more. The rest stays the model's."""
    from app.services.goal_status_reply_service import goal_asked_first

    asked = goal_asked_first(ctx.message)
    answered = await _goal_status(ctx, asked) if asked else None
    return (asked, *answered) if asked and answered else None


async def _goal_status(ctx: GatewayContext, question: str) -> tuple[str, dict[str, Any]] | None:
    from app.services.goal_status_reply_service import goal_status_answer
    from app.services.pending_reply_classifier import has_pending_family

    if ctx.client is None or has_pending_family(ctx.task_state):
        return None
    from app.core.io_pool import run_io
    from app.services.cost_attribution import attribution_fields

    try:
        return await run_io(
            goal_status_answer, question, client=ctx.client, org_id=str(ctx.org_id or ""), user_id=ctx.user_id,
            conversation_id=ctx.conversation_id, turn_id=attribution_fields().get("turn_id"),
            environment_name=ctx.environment_name, spoken=ctx.spoken_mode,
        )
    except Exception as exc:  # noqa: BLE001 - the model can still ask for the same read
        logger.warning("goal_status_answer_failed org_id=%s error_type=%s", ctx.org_id, type(exc).__name__)
        return None


async def _propose_meta_capability(ctx: GatewayContext) -> CandidateVerdict | None:
    from app.services.pending_reply_classifier import has_pending_family
    from app.services.unified_turn_pending_live import resolve_unified_live_meta_capability_reply

    if has_pending_family(ctx.task_state):
        return None
    if not ctx.org_id:
        return None
    result = await resolve_unified_live_meta_capability_reply(
        message=ctx.message,
        task_state=ctx.task_state,
        org_id=ctx.org_id,
        connected_integrations=ctx.connected_integrations,
        client=ctx.client,
        settings=ctx.settings,
    )
    text = str((result or {}).user_message or "").strip() if result is not None else ""
    if not text:
        return None
    return CandidateVerdict(
        candidate_id="meta_capability",
        confidence=_MATCH_CONFIDENCE,
        answer=text,
    )


_SYNC_CANDIDATES: tuple[Callable[[GatewayContext], CandidateVerdict | None], ...] = (
    _propose_nav_faq,
    _propose_response_cache,
    _propose_ambiguous_open,
    _propose_definition_brief,
    _propose_venting,
    _propose_correction_recall,
    _propose_phrase_bank,
)


def _propose_spoken_hold_commit(ctx: GatewayContext) -> CandidateVerdict | None:
    """Yes-wait / stale / ambiguous spoken WRITE never reaches the kernel as confirm."""
    from app.services.spoken_write_approval import (
        classify_spoken_write_approval,
        format_spoken_clarify,
        format_spoken_hold_commit,
        format_spoken_stale,
        format_spoken_unauthorized,
    )

    spoken = classify_spoken_write_approval(
        ctx.message,
        task_state=ctx.task_state,
        expected_org_id=ctx.org_id,
        expected_actor_id=ctx.user_id,
        expected_conversation_id=ctx.conversation_id,
    )
    if spoken.decision == "hold_commit":
        return CandidateVerdict(
            candidate_id="spoken_hold_commit",
            confidence=_MATCH_CONFIDENCE,
            answer=format_spoken_hold_commit(pending_action_id=spoken.pending_action_id),
            extras={
                "pending_reply_intent": "hold_commit",
                "spoken_write_decision": "hold_commit",
                "provider_invoked": False,
                "pending_action_id": spoken.pending_action_id,
            },
        )
    if spoken.decision == "clarify":
        return CandidateVerdict(
            candidate_id="spoken_write_clarify",
            confidence=_MATCH_CONFIDENCE,
            answer=format_spoken_clarify(),
            extras={
                "spoken_write_decision": "clarify",
                "provider_invoked": False,
                "pending_action_id": spoken.pending_action_id,
            },
        )
    if spoken.decision == "stale":
        body = (
            format_spoken_unauthorized()
            if spoken.reason in {"foreign_org", "foreign_actor", "foreign_conversation"}
            else format_spoken_stale(reason=spoken.reason)
        )
        return CandidateVerdict(
            candidate_id="spoken_write_stale",
            confidence=_MATCH_CONFIDENCE,
            answer=body,
            extras={
                "spoken_write_decision": spoken.reason,
                "provider_invoked": False,
                "pending_action_id": spoken.pending_action_id,
            },
        )
    return None


async def evaluate_intent_gateway(ctx: GatewayContext) -> GatewayDecision:
    """Sole decision: accept a candidate or fall through to CognitiveTurnKernel."""
    text = (ctx.message or "").strip()
    if not text:
        return GatewayDecision(action="fallthrough", reason="empty")
    from app.services.conversational_execution_service import CONFIRM_PATTERN

    pending = (ctx.task_state or {}).get("pending_task") if isinstance(ctx.task_state, dict) else None
    pending_status = str((pending or {}).get("status") or "") if isinstance(pending, dict) else ""
    if CONFIRM_PATTERN.match(text) and pending_status in {
        "awaiting_confirm",
        "awaiting_admin_approval",
        "awaiting_user_confirmation",
    }:
        return GatewayDecision(action="fallthrough", reason="pending_write_confirm")
    hold = _propose_spoken_hold_commit(ctx)
    if hold is not None:
        return GatewayDecision(
            action="shortcut",
            reason="candidate_accepted",
            candidate_id=hold.candidate_id,
            confidence=hold.confidence,
            answer=hold.answer,
            extras=hold.extras,
        )
    goal = await _propose_goal_status(ctx)
    if goal is not None:
        return goal
    if is_operator_task_shaped(text):
        status = await _propose_connector_status(ctx)
        if status is not None and (status.answer or "").strip():
            return GatewayDecision(
                action="shortcut",
                reason="candidate_accepted",
                candidate_id=status.candidate_id,
                confidence=status.confidence,
                answer=status.answer,
                extras=status.extras,
            )
        return GatewayDecision(action="fallthrough", reason="operator_task_shaped")

    # Contextual inventory follows the same pending-state and live-read checks
    # as explicit status questions, before a context-free cache can answer it.
    status = await _propose_connector_status(ctx)
    if status is not None and status.confidence >= INTENT_GATEWAY_THRESHOLD:
        return GatewayDecision(
            action="shortcut", reason="candidate_accepted", candidate_id=status.candidate_id,
            confidence=status.confidence, answer=status.answer, extras=status.extras,
        )

    proposals: list[CandidateVerdict] = []
    for propose in _SYNC_CANDIDATES:
        try:
            verdict = propose(ctx)
        except Exception:  # noqa: BLE001
            continue
        if verdict is not None:
            proposals.append(verdict)

    for propose_async in (
        _propose_channel_override,
        _propose_meta_capability,
    ):
        try:
            verdict = await propose_async(ctx)
        except Exception:  # noqa: BLE001
            continue
        if verdict is not None:
            proposals.append(verdict)

    eligible = [p for p in proposals if p.confidence >= INTENT_GATEWAY_THRESHOLD]
    if not eligible:
        return GatewayDecision(action="fallthrough", reason="below_threshold")
    best = max(eligible, key=lambda p: p.confidence)
    return GatewayDecision(
        action="shortcut",
        reason="candidate_accepted",
        candidate_id=best.candidate_id,
        confidence=best.confidence,
        answer=best.answer,
        extras=best.extras,
    )

