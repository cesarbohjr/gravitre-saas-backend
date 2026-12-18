"""Low-usage voice route (prototype, ``voice_low_usage_route_v1``, default off).

Picks one of three lanes for a confirmed spoken turn, before the brain runs:

- ``local``: an unambiguous social turn ("thanks", "hi", "no problem") that the
  Intent Gateway's own phrase bank answers. The bridge asks the gateway (the
  same policy point the brain uses, with the conversation's task state) and
  speaks its answer without starting the brain. Anything the gateway does not
  accept as a phrase-bank reply takes today's path.
- ``small``: a straightforward, content-only request ("rewrite this note
  warmer", "explain what a cohort is", "make it shorter" after such a reply).
  The brain still runs (governance, persistence, memory unchanged) in fast
  mode on the small model, with the last few messages only, and the brain
  keeps fast mode only while nothing is pending in the conversation.
- ``current``: everything else, exactly as today. Escalation is early and
  fails closed: pending approvals or offers, any action verb or connector
  write, named apps, business or personal data, research or live facts,
  multilingual text, high-stakes topics, ambiguous references, long or
  multi-part requests.

The cheap lanes never authorize anything, approve writes, invent outcomes or
change tenant scope: they only decide which model class answers a turn that
needs none of those, and the brain's own write gate still applies.

The decision is pure (text, history, tier, pending flag) so the speculative
run and the confirmed turn pick the same lane for the same inputs.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

LOCAL = "local"
SMALL = "small"
CURRENT = "current"

# Compact context for the small lane: the last two exchanges, each bounded.
SMALL_LANE_HISTORY_MESSAGES = 4
SMALL_LANE_MESSAGE_CHARS = 800
# Phrase-bank categories the local lane may speak. "banter" is left out: the
# bank answers it with "Ha, fair enough.", which also matches requests such
# as "tell me a joke" that deserve a real reply.
LOCAL_CATEGORIES = frozenset(
    {"greeting", "thanks", "how_are_you", "decline", "social_repair"}
)
# A request longer than this is not "straightforward".
SMALL_LANE_MAX_WORDS = 80

_NON_ASCII_LETTER = re.compile(r"[^\x00-\x7F]")
_LANGUAGE_CUE = re.compile(
    r"(?i)\b(?:translat\w*|in\s+(?:spanish|french|german|italian|portuguese|japanese|"
    r"chinese|mandarin|cantonese|korean|arabic|hindi|russian|dutch|polish|turkish|"
    r"vietnamese|thai|hebrew|greek|swedish)|en\s+espa\w+|auf\s+deutsch)\b"
)
_HIGH_STAKES = re.compile(
    r"(?i)\b(?:legal\w*|lawsuit|sue|liab\w+|contract\w*|medic\w+|diagnos\w+|dosage|"
    r"prescri\w+|tax(?:es)?|compliance|gdpr|hipaa|password\w*|credential\w*|"
    r"invest\w*|securit\w+)\b"
)
_LIVE_FACT = re.compile(
    r"(?i)\b(?:today|tonight|tomorrow|yesterday|right now|currently|latest|this week|"
    r"next week|news|weather|forecast|stock price|price of|exchange rate)\b"
)
_QUESTION_LEAD = re.compile(
    r"(?i)^\s*(?:what|how|when|where|who|which|why|tell me|give me|show me)\b"
)
_AMBIGUOUS_REF = re.compile(
    r"(?i)^\s*(?:(?:and|no|yeah|yes|so|ok(?:ay)?|hmm)[,.]?\s+)*"
    r"(?:the\s+other(?:\s+one)?|that\s+one|this\s+one|the\s+(?:first|second|third|last)\s+one|"
    r"which\s+one|the\s+one|it|that|those|these|them)\b"
)
_REVISION = re.compile(
    r"(?i)^\s*(?:(?:actually|no|hmm|ok(?:ay)?|but|and|now|please|can you|could you)[,.]?\s+)*"
    r"(?:make\s+(?:it|that|this)|keep\s+it|say\s+it|try\s+(?:it|again)|rewrite\s+(?:it|that)|"
    r"shorter|longer|warmer|simpler|friendlier)\b.*?"
    r"\b(?:short\w*|long\w*|warm\w*|simpl\w*|friendl\w*|formal|casual|punch\w*|clear\w*|"
    r"concise|tight\w*|again|one sentence|two sentences|less|more)\b"
)


@dataclass(frozen=True)
class LaneDecision:
    lane: str
    reason: str

    @property
    def cheap(self) -> bool:
        return self.lane in (LOCAL, SMALL)


def low_usage_route_enabled(settings: Any) -> bool:
    return getattr(settings, "voice_low_usage_route_v1", False) is True


def small_lane_model() -> str:
    """The low tier of the existing model catalog (org model policy still applies)."""
    from app.config import MODEL_TIERS

    return MODEL_TIERS["low"]["openai"]


def _words(text: str) -> int:
    return len(text.split())


def _last_user(history: list[dict[str, Any]] | None, skip_text: str) -> str:
    for message in reversed(history or []):
        if message.get("role") != "user":
            continue
        content = str(message.get("content") or "").strip()
        if content and content != skip_text:
            return content
    return ""


def is_local_candidate(text: str, history: list[dict[str, Any]] | None) -> bool:
    """The gateway's phrase bank would answer this, given no pending state.

    Pure and cheap; the bridge confirms with ``evaluate_intent_gateway`` and
    the conversation's real task state before anything is spoken.
    """
    try:
        from app.services.intent_gateway import GatewayContext, _propose_phrase_bank

        verdict = _propose_phrase_bank(
            GatewayContext(
                message=text,
                spoken_mode=True,
                conversation_history=history,
                task_state=None,
            )
        )
    except Exception:  # noqa: BLE001 - fail closed to today's path
        return False
    return local_verdict_allowed(verdict)


def local_verdict_allowed(verdict: Any) -> bool:
    """A phrase-bank verdict the local lane may speak (gateway or decision)."""
    if verdict is None or getattr(verdict, "candidate_id", None) != "phrase_bank":
        return False
    category = str((getattr(verdict, "extras", None) or {}).get("category") or "")
    return category in LOCAL_CATEGORIES and bool(
        str(getattr(verdict, "answer", "") or "").strip()
    )


def _escalation(text: str) -> str | None:
    """Why a turn must keep today's path, or None."""
    from app.services.conversation_tier import (
        _BUSINESS_NOUN_RE,
        _DATA_QUESTION_RE,
        _NAMED_APP_RE,
        _POSSESSIVE_RE,
        _RESEARCH_RE,
    )
    from app.services.conversational_planning_engine import (
        is_direct_connector_write_intent,
    )
    from app.services.pipecat_voice.spoken_repeat import _ACTION_VERB

    if _NON_ASCII_LETTER.search(text) or _LANGUAGE_CUE.search(text):
        return "multilingual"
    if _ACTION_VERB.search(text) or is_direct_connector_write_intent(text):
        return "action"
    if _NAMED_APP_RE.search(text):
        return "named_app"
    if _BUSINESS_NOUN_RE.search(text) and (
        _POSSESSIVE_RE.search(text) or _DATA_QUESTION_RE.search(text)
    ):
        return "business_data"
    if _POSSESSIVE_RE.search(text) and _QUESTION_LEAD.search(text) and ":" not in text:
        return "personal_data"
    if _RESEARCH_RE.search(text) or _LIVE_FACT.search(text):
        return "needs_grounding"
    if _HIGH_STAKES.search(text):
        return "high_stakes"
    if _words(text) > SMALL_LANE_MAX_WORDS:
        return "long_request"
    return None


def _small_shape(text: str, tier: Any) -> str | None:
    from app.services.pipecat_voice.spoken_repeat import is_content_request

    if is_content_request(text):
        return "content_request"
    if (
        getattr(tier, "tier", None) == "medium"
        and getattr(tier, "reason", None)
        in {
            "general",
            "definitional_question",
        }
        and _words(text) >= 3
        and _QUESTION_LEAD.search(text)
    ):
        return "straightforward_question"
    return None


def decide_lane(
    user_text: str,
    history: list[dict[str, Any]] | None,
    *,
    tier: Any,
    has_pending: bool,
) -> LaneDecision:
    """The lane for one confirmed turn. Pure; fails closed to ``current``."""
    text = (user_text or "").strip()
    if not text:
        return LaneDecision(CURRENT, "empty")
    if has_pending:
        return LaneDecision(CURRENT, "pending_state")
    reason = str(getattr(tier, "reason", "") or "")
    tier_name = getattr(tier, "tier", None)
    if (
        tier_name == "light"
        and reason in {"social", "continuation_decline"}
        and is_local_candidate(text, history)
    ):
        return LaneDecision(LOCAL, "phrase_bank")
    escalation = _escalation(text)
    if escalation:
        return LaneDecision(CURRENT, escalation)
    prior = _last_user(history, text)
    if (
        _REVISION.search(text)
        and prior
        and _escalation(prior) is None
        and _small_shape(prior, None)
    ):
        # "Make it shorter" right after a content answer: the same content
        # task, revised. The compact context carries the answer it revises.
        return LaneDecision(SMALL, "content_revision")
    if reason.startswith(("continuation", "followup_of_deep", "light_demoted")):
        return LaneDecision(CURRENT, "continuation")
    if _words(text) <= 6 and _AMBIGUOUS_REF.search(text):
        return LaneDecision(CURRENT, "ambiguous_reference")
    shape = _small_shape(text, tier)
    if shape:
        return LaneDecision(SMALL, shape)
    return LaneDecision(CURRENT, "not_straightforward")


def compact_history(history: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The last two exchanges, each message bounded; roles and order kept."""
    kept: list[dict[str, Any]] = []
    for message in list(history or [])[-SMALL_LANE_HISTORY_MESSAGES:]:
        content = str(message.get("content") or "")
        if len(content) > SMALL_LANE_MESSAGE_CHARS:
            content = content[: SMALL_LANE_MESSAGE_CHARS - 1].rstrip() + "…"
        kept.append({**message, "content": content})
    return kept


def brain_overrides(decision: LaneDecision) -> dict[str, Any]:
    """Keyword overrides for ``execute_task_streaming`` on the small lane."""
    if decision.lane != SMALL:
        return {}
    return {"mode": "fast", "model_override": small_lane_model(), "voice_lane": SMALL}


def small_lane_block_reason(
    agent: dict[str, Any] | None,
    *,
    org_id: str,
    client: Any = None,
    client_factory: Callable[[], Any] | None = None,
) -> str | None:
    """Why this turn may not use the small lane, or None when it may.

    The small lane pins a model, so it is only for agents left on auto with
    no fine-tuned model, and only when the org's model policy allows the
    small model. A pinned or fine-tuned agent keeps its own model, and a
    policy that blocks the small model (or cannot be read) keeps today's path:
    a blocked model would otherwise fail inside the brain as an error result
    that never falls back. Blocking I/O (policy read): call off the loop.
    """
    from app.services.agent_finetune_service import explicit_agent_model

    agent = agent if isinstance(agent, dict) else {}
    if explicit_agent_model(agent):
        return "agent_model_pinned"
    config = agent.get("config") if isinstance(agent.get("config"), dict) else {}
    if str(agent.get("trained_model_id") or config.get("trained_model_id") or "").strip():
        return "agent_fine_tuned"
    if str(config.get("model") or "").strip() and explicit_agent_model({"model": config.get("model")}):
        return "agent_model_pinned"
    if agent.get("id") and "model" not in agent:
        return "agent_model_unknown"
    try:
        from app.services.ai_guardrails import AIModelPolicyError
        from app.services.model_policy_service import (
            assert_model_allowed,
            load_org_model_policy,
        )
        from app.services.providers.provider_tool_router import (
            resolve_provider_for_model,
        )

        model = small_lane_model()
        if client is None and client_factory is not None:
            client = client_factory()
        policy = load_org_model_policy(client, org_id)
        try:
            assert_model_allowed(policy, provider=resolve_provider_for_model(model), model=model)
        except AIModelPolicyError:
            return "policy_blocked"
    except Exception:
        logger.debug("pipecat_voice_low_usage_policy_unreadable", exc_info=True)
        return "policy_unreadable"
    return None


def gate_small_lane(decision: LaneDecision, block_reason: str | None) -> LaneDecision:
    """Today's path when the small lane is not allowed for this agent or org."""
    if decision.lane != SMALL or block_reason is None:
        return decision
    return LaneDecision(CURRENT, f"small_blocked:{block_reason}")


def adoption_tier(tier: str | None, decision: LaneDecision | None) -> str | None:
    """Tier label a speculative run is matched on; a different lane never adopts."""
    if decision is None or tier is None:
        return tier
    return f"{tier}|{decision.lane}"


async def local_reply_events(answer: str) -> AsyncIterator[Any]:
    """The gateway's phrase-bank answer as a brain-shaped event stream.

    Downstream handling (speech, transcript, persistence, completion marker)
    is the same code a brain answer goes through.
    """
    from app.operators.stream_events import (
        AssistantStreamComplete,
        AssistantStreamEvent,
    )

    text_id = f"local-{uuid.uuid4().hex[:8]}"
    yield AssistantStreamEvent(sse_type="text-start", payload={"id": text_id})
    yield AssistantStreamEvent(
        sse_type="text-delta", payload={"id": text_id, "delta": answer}
    )
    yield AssistantStreamEvent(sse_type="text-end", payload={"id": text_id})
    yield AssistantStreamComplete(
        full_content=answer,
        tool_results=[],
        react_result=None,
        model="local_phrase_bank",
        message_id=str(uuid.uuid4()),
    )


async def small_lane_events(
    small: Callable[[], AsyncIterator[Any]],
    current: Callable[[], AsyncIterator[Any]],
    *,
    on_fallback: Callable[[str], None] | None = None,
) -> AsyncIterator[Any]:
    """Run the small lane; fall back to today's path before any answer text.

    Falls back (once) when the small run fails before it produced text, when
    it reaches for a tool before answering (a turn that needs a tool was not
    straightforward), or when it hit a side effect a dry run may not do.

    The small attempt runs inside a :class:`SpeculativeScope`, as the aside
    does: its durable writes are deferred, committed at its first answer text
    (or when it completes), and dropped on fallback, so today's path never
    runs on top of writes from an attempt that was thrown away.

    Once answer text has been yielded nothing restarts, so the user never
    hears an answer twice. A tool the run asks for *after* text is not a
    fallback: by then the attempt is committed and the tool goes through the
    brain's own governance exactly as on today's path (approvals, tenant
    scope, write gates); the small lane adds no shortcut there.
    """
    from app.operators.stream_events import AssistantStreamComplete
    from app.services.speculative_execution import (
        SpeculativeScope,
        SpeculativeSideEffectBlocked,
        speculative_scope,
        unadopted_scope,
    )

    # Inside a speculative run already (voice prefetch), that run's scope
    # governs; a nested one would commit its writes early.
    scope = None if unadopted_scope() is not None else SpeculativeScope()
    answered = False
    committed = scope is None
    stream = small()
    iterator = stream.__aiter__()
    reason: str | None = None
    exhausted = False

    async def _commit() -> None:
        nonlocal committed
        if not committed:
            committed = True
            await scope.commit()

    try:
        while True:
            try:
                if scope is None:
                    event = await iterator.__anext__()
                else:
                    with speculative_scope(scope):
                        event = await iterator.__anext__()
            except StopAsyncIteration:
                exhausted = True
                break
            if not answered and scope is not None and scope.blocked:
                reason = "side_effect_blocked"
                break
            sse_type = str(getattr(event, "sse_type", "") or "")
            if not answered and sse_type in {
                "tool-input-start",
                "tool-input-available",
            }:
                reason = "tool_requested"
                break
            if not answered and (
                (
                    sse_type == "text-delta"
                    and str((getattr(event, "payload", None) or {}).get("delta") or "")
                )
                or isinstance(event, AssistantStreamComplete)
            ):
                # Adopt before anything of the attempt is used.
                await _commit()
                answered = True
            yield event
        if exhausted and reason is None:
            await _commit()
    except SpeculativeSideEffectBlocked:
        if answered:
            raise
        reason = "side_effect_blocked"
    except Exception as exc:
        if answered:
            raise
        reason = f"error:{type(exc).__name__}"
    finally:
        if not exhausted:
            # Fallback, error, or the consumer stopped (barge-in): close the
            # small run now instead of leaving it to the garbage collector.
            # Its cleanup still runs under the scope when nothing was adopted.
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                try:
                    if scope is not None and not committed:
                        with speculative_scope(scope):
                            await aclose()
                    else:
                        await aclose()
                except Exception:
                    logger.debug("pipecat_voice_low_usage_close_failed", exc_info=True)
        if scope is not None and not committed:
            # Fallback, or stopped before any answer: nothing of it is kept.
            scope.discard()
    if reason is None:
        return
    logger.info("pipecat_voice_low_usage_fallback reason=%s", reason.split(":")[0])
    if on_fallback is not None:
        on_fallback(reason)
    async for event in current():
        yield event
