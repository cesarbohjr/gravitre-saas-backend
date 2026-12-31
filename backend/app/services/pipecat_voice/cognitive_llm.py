"""GravitreCognitiveLLMService — Pipecat LLM bridge to CognitiveTurnKernel.

Never uses Pipecat's default OpenAI LLM. All reasoning goes through
`execute_task_streaming(..., spoken_mode=True)` so write governance, memory,
Knowledge Fabric depth tiering, Module C honesty, and spoken register stay intact.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from collections.abc import AsyncIterator, Awaitable
from types import SimpleNamespace
from typing import Any, Callable

from pipecat.frames.frames import (
    AggregatedTextFrame,
    EndWorkerFrame,
    ErrorFrame,
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    OutputTransportMessageUrgentFrame,
    TTSUpdateSettingsFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.llm_service import LLMService
from pipecat.utils.text.base_text_aggregator import AggregationType

from app.auth.dependencies import _OrgContextForbidden
from app.core.logging import get_logger
from app.services.approval_expectation import from_other_environment
from app.services.conversation_tier import should_acknowledge_turn
from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services.spoken_write_approval import is_unfinished
from app.services.pipecat_voice.backchannel_classifier import (
    InterruptIntent,
    classify_interrupt_intent,
    is_bare_confirmation,
    is_resume_request,
    is_syntactically_incomplete,
)
from app.services.pipecat_voice.llm_context_utils import turn_from_context
from app.services.pipecat_voice.low_usage_route import (
    CURRENT,
    LOCAL,
    SMALL,
    LaneDecision,
    adoption_tier,
    brain_overrides,
    compact_history,
    decide_lane,
    gate_small_lane,
    local_reply_events,
    local_verdict_allowed,
    low_usage_route_enabled,
    small_lane_block_reason,
    small_lane_events,
)
from app.services.pipecat_voice.speculative_generation import (
    SpeculativeGenerationCoordinator,
    compute_revision_versions,
    load_revision_task_state,
    with_turn_inputs,
)
from app.services.speculative_execution import SpeculativeSideEffectBlocked
from app.services.pipecat_voice.spoken_stream_filter import SpokenMarkdownStreamFilter
from app.services.pipecat_voice.utterance_gate import is_filler_only
from app.services.pipecat_voice.voice_delivery_tags import strip_and_validate_delivery_tags
from app.services.pipecat_voice.voice_latency_metrics import record_voice_llm_stage_sample
from app.services.pipecat_voice.voice_latency_tuning import (
    resolve_voice_speculative_tuning,
    resolve_voice_tts_chunk_tuning,
    voice_request_revisions_enabled,
)
from app.services.pipecat_voice.voice_answer_first import RESULT_LINE_GRACE_S, AnswerFirstSpeech
from app.services.pipecat_voice.voice_reply_playback import (
    ANSWER,
    FILLER,
    PROGRESS,
    strip_non_answer_speech,
)
from app.services.pipecat_voice.spoken_repeat import (
    is_spoken_repeat,
    without_answers_to_repeat,
)
from app.services.pipecat_voice.voice_silence_guard import (
    ACK_DUE,
    SILENCE_TICK,
    TURN_CANCELLED,
    SlowToolNotices,
    deep_ack_seconds,
    pick_deep_acknowledgement,
    slow_tool_notice_seconds,
    with_ack_deadline,
    with_silence_ticks,
)
from app.services.pipecat_voice.voice_goal_claim_gate import GoalClaimGate, without_goal_claims
from app.services.pipecat_voice.voice_goal_readback import is_goal_progress_tool, render_goal_progress
from app.services.pipecat_voice.voice_tool_narration import (
    narrate_tool_completed,
    narrate_tool_started,
    narrate_tool_still_running,
    skip_spoken_tool_progress,
)
from app.services.pipecat_voice.voice_turn_usage import TurnUsage, bound_turn_usage
from app.services.voice_session_service import (
    normalize_spoken_text,
    reconstitute_spoken_identity_fields,
    split_speakable_chunks,
)
from app.services.chat_turn_cancel_service import is_stop_requested
from app.services.turn_cancellation import TurnCancellation, bound_turn_cancellation
from app.workflows.policy import ACCESS_REMOVED_MESSAGE

logger = get_logger(__name__)

# How often a streaming voice turn re-checks the conversation stop marker.
STOP_POLL_INTERVAL_S = 0.25
# After "cancel it", a draft that appears within this belongs to the work that was cancelled; one that appears later is new.
CANCELLED_DRAFT_SETTLES_S = 3.0
# A new turn waits this long at most for the interrupted reply to be ended. It takes a few milliseconds.
CUT_OFF_WAIT_S = 0.5

# Appended to the voice turn's base prompt. Business context, memory and
# history ride along on every turn; this keeps them background.
# A cached voice system prompt is rebuilt after this long (text rebuilds per turn).
BASE_PROMPT_MAX_AGE_S = 300.0
# The speculative run and its confirmed turn both ask for the durable tail.
DURABLE_REFRESH_MIN_INTERVAL_S = 0.5

VOICE_NO_VOLUNTEERED_DATA_NOTE = (
    "Treat business context, memory and earlier conversation as background: never volunteer "
    "figures from them or run connector tools unless the user's current message asks for that "
    "or accepts your offer."
)

# voice_interrupt_intents_v1: the user cut in to ask what something just said means.
VOICE_EXPLAIN_INTERRUPTION_NOTE = (
    "The user interrupted your last reply to ask what part of it means, or why (\"why?\", "
    "\"how come?\"). Explain that part, or the reason for what you said or are doing, briefly "
    "from the conversation so far and the active task below. Do not start, change or cancel any "
    "task, and do not repeat the whole reply. If a request is paused, end by asking in a few "
    "words whether to carry on with it."
)
# voice_explain_aside_v1: "what does that mean?" while a task still runs.
VOICE_EXPLAIN_ASIDE_NOTE = (
    "The user asked this while a task you are doing for them is still running. Answer the "
    "question briefly from the conversation and the task facts below. If the answer depends on "
    "results that are not in yet, say so plainly and say you are still working on it. Do not "
    "start, change or cancel any task, and do not give the task's full answer."
)
# Said when the aside itself fails; the task goes on either way.
VOICE_EXPLAIN_ASIDE_FAILED = "I couldn't answer that just now. I'm still working on your request."
# An aside that has not finished by then is cut off (the task's reply waits for it).
EXPLAIN_ASIDE_MAX_S = 20.0
# Bounds on the running task's facts handed to the aside.
_ASIDE_FACT_CHARS = 800
_ASIDE_ANSWER_CHARS = 2000
# How long a "cancel it" waits for a write already at the provider to report back.
TASK_CANCEL_SETTLE_WAIT_S = 1.5
# voice_incomplete_turn_hold_v1: hard ceiling on the hold, whatever the setting.
INCOMPLETE_TURN_HOLD_MAX_S = 0.7
_INCOMPLETE_HOLD_POLL_S = 0.02
# Stream events whose handling can put speech (or text) in front of the user.
_OUTPUT_EVENT_TYPES = frozenset({"text-delta", "tool-input-available", "tool-output-available"})


class _TurnYieldedToUser(Exception):
    """The user resumed during an incomplete turn's hold; the fragment is carried."""

    def __init__(self, user_text: str) -> None:
        super().__init__("incomplete turn yielded to the user")
        self.user_text = user_text


def incomplete_turn_hold_seconds(settings: Any) -> float:
    """Hold for a syntactically incomplete final, in seconds (0 when off)."""
    if not bool(getattr(settings, "voice_incomplete_turn_hold_v1", False)):
        return 0.0
    try:
        ms = float(getattr(settings, "voice_incomplete_turn_hold_ms", 600) or 0)
    except (TypeError, ValueError):
        ms = 600.0
    return max(0.0, min(INCOMPLETE_TURN_HOLD_MAX_S, ms / 1000.0))


#: _approval_expectation_for_yes read the staged approval back instead of approving.
#: How long the first turn after connect waits for connection recovery.
RECOVERY_WAIT_S = 1.5
_REREAD_APPROVAL = object()

# voice_confirmation_hold_v1: once the user resumed, how long the go-ahead may
# wait for them to finish before it is set aside (never sent while they talk),
# and how long after they stop for the turn strategy's verdict to land.
CONFIRMATION_HOLD_MAX_WAIT_S = 8.0
CONFIRMATION_HOLD_SETTLE_S = 0.1


def confirmation_hold_seconds(settings: Any) -> float:
    """Hold before acting on a bare go-ahead, in seconds (0 when off)."""
    if not bool(getattr(settings, "voice_confirmation_hold_v1", True)):
        return 0.0
    try:
        ms = float(getattr(settings, "voice_incomplete_turn_hold_ms", 600) or 0)
    except (TypeError, ValueError):
        ms = 600.0
    return max(0.0, min(INCOMPLETE_TURN_HOLD_MAX_S, ms / 1000.0))


def answers_assistant_question(user_text: str, history: list[dict[str, Any]] | None) -> bool:
    """A bare go-ahead ("yes", "send it") replying to an assistant turn that asked something."""
    if not is_bare_confirmation(user_text):
        return False
    for message in reversed(list(history or [])):
        if not isinstance(message, dict):
            continue
        role = str(message.get("role") or "")
        if role == "user":
            continue
        if role != "assistant":
            return False
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text") or "") for part in content if isinstance(part, dict)
            )
        from app.services.pipecat_voice.backchannel_classifier import ends_with_question

        # "Should I send it? Say yes, or tell me what to change." asks too.
        return ends_with_question(str(content or ""))
    return False


_CONTINUES_PREVIOUS_RE = re.compile(
    r"(?i)^\s*(?:and|also|plus|but|with|without|for|to|or|then|cc|bcc|including|except|"
    r"only|just|in|on|from|by|via|about|same|make\s+it|over|during|since|between|"
    r"(?:can|could|would|will)\s+you\s+(?:also|then)|do\s+(?:it|that|this|the\s+same))\b"
)
# "also"/"as well" anywhere, or a closing "too" ("can you cc Mike too"), ties
# the utterance to the request it interrupted. A "too" mid-sentence is a degree
# word ("is that too high?") and "instead" usually changes topic, so neither counts.
_ADDS_TO_PREVIOUS_RE = re.compile(r"(?i)\b(?:also|as\s+well)\b|\btoo\s*[.!?]*\s*$")
_STANDALONE_ASK_RE = re.compile(
    r"(?i)^\s*(?:who|what|which|when|where|why|how|can|could|would|will|do|does|did|is|are|"
    r"show|tell|create|send|draft|find|list|give|pull|check|schedule|book|add|update)\b"
)


def _replaces_unanswered_turn(text: str) -> bool:
    """True when the new utterance is its own request, not the rest of the last one.

    "and cc Mike" or "for last month" finish the interrupted request; "who
    owns the Acme account?" is a different question and must be answered as
    asked, not glued onto the request it interrupted.
    """
    if _CONTINUES_PREVIOUS_RE.match(text) or _ADDS_TO_PREVIOUS_RE.search(text):
        return False
    from app.services.conversation_tier import _content_tier

    if _content_tier(text).tier == "deep":
        return True
    return bool(_STANDALONE_ASK_RE.match(text)) and len(text.split()) >= 3


def merge_unanswered_turn(
    carried: str,
    user_text: str,
    history: list[dict[str, Any]],
    *,
    revision: bool = False,
    fragment: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """Fold a request cancelled before any answer into the next utterance.

    The cancelled utterance is still the last user message in the context;
    it is removed from history and joined to the new text, so "Email Sarah the
    deck" + "and cc Mike" is answered as one request. Backing off ("never
    mind", "stop") withdraws it, an exact repeat is not doubled, and a new,
    self-contained request replaces it rather than being merged into it.

    ``revision`` (an interrupting correction: "use last quarter instead",
    "no, Acme not Northwind") always revises the carried request, however
    self-contained the correction sounds.

    ``fragment`` (the carried text was cut off mid-thought, "I want to
    check") always continues into the new text: "last month's traffic" is
    the rest of that sentence, not a request that replaces it.
    """
    from app.services.conversation_tier import _DECLINE_CONTINUATION_RE

    carried = (carried or "").strip()
    text = (user_text or "").strip()
    if not carried or not text or _DECLINE_CONTINUATION_RE.match(text):
        return user_text, history

    def _norm(value: str) -> str:
        return " ".join(re.sub(r"[^\w\s]", " ", value.casefold()).split())

    trimmed = list(history or [])
    for idx in range(len(trimmed) - 1, -1, -1):
        row = trimmed[idx]
        if str(row.get("role") or "") == "assistant":
            break
        if str(row.get("role") or "") == "user" and _norm(str(row.get("content") or "")) == _norm(carried):
            trimmed.pop(idx)
            break
    if _norm(carried) == _norm(text) or _norm(text).startswith(_norm(carried)):
        return text, trimmed
    if revision:
        return f"{carried.rstrip(' .,')} (correction: {text})", trimmed
    if fragment:
        return f"{carried.rstrip(' .,-').rstrip('.').rstrip()} {text}", trimmed
    if _replaces_unanswered_turn(text):
        # The cancelled, unanswered request is superseded. Keeping it in
        # history lets session-continuity compilation copy it back into the
        # new turn, defeating the replacement decision made here. Retain all
        # earlier answered exchanges, but drop this trailing abandoned turn.
        return user_text, trimmed
    joiner = " " if carried[-1] in ".!?," else ", "
    return f"{carried}{joiner}{text}", trimmed


def _action_label(action: str) -> str:
    """'email.send' -> 'email send', 'hubspot.create_contact' -> 'hubspot create contact'."""
    return " ".join(re.split(r"[._\-]+", str(action or "").strip())).strip() or "an action"


def _join_labels(actions: list[str]) -> str:
    labels = list(dict.fromkeys(_action_label(a) for a in actions))
    if len(labels) <= 1:
        return labels[0] if labels else ""
    return ", ".join(labels[:-1]) + " and " + labels[-1]


# How long a write's result line waits for the answer that reports it.
WRITE_RESULT_LINE_HOLD_S = 2.5


def _reports_write_outcome(tool_name: str, output: Any) -> bool:
    """A successful write: the answer that follows states its outcome."""
    from app.services.pipecat_voice.voice_tool_narration import is_write_shaped_tool_name

    return bool(tool_name) and is_write_shaped_tool_name(tool_name) and isinstance(output, dict) and (
        output.get("success") is True
    )


def describe_cancelled_work(
    *, completed: list[str], unconfirmed: list[str], blocked: list[str]
) -> str:
    """What a "cancel it" can truthfully say, from recorded write effects only.

    Cancelling the turn never undoes a write that already reached the
    provider, so a finished write is reported as done, one still in flight
    as unconfirmed, and only a write the stop refused as stopped.
    """
    parts: list[str] = []
    if completed:
        parts.append(
            f"Okay, I've stopped. One thing had already gone through before you said that: "
            f"{_join_labels(completed)}. Stopping now doesn't undo it."
            if len(set(completed)) == 1
            else f"Okay, I've stopped. These had already gone through before you said that: "
            f"{_join_labels(completed)}. Stopping now doesn't undo them."
        )
    if unconfirmed:
        parts.append(
            f"{'Also, ' if parts else 'Okay, I stopped what I could. '}"
            f"{_join_labels(unconfirmed)} was already in progress, and I can't confirm yet whether it went through."
        )
    if blocked:
        parts.append(
            f"{'I' if parts else 'Okay, cancelled. I'} stopped {_join_labels(blocked)} before it was sent."
        )
    if not parts:
        return "Okay, cancelled. Nothing had been sent or changed yet."
    return " ".join(parts)


# What a withdrawn pending write is called when the cancel report mentions it.
_PENDING_WRITE_THING = {"messages.send": "the email", "chat.post_message": "the message"}


# Everything a later "yes" could still approve: a staged write, one still
# collecting details, and a multi-step plan or its next step (OC-2).
_WITHDRAWABLE_STATUSES = frozenset(
    {
        "awaiting_confirm",
        "awaiting_params",
        "awaiting_plan_confirm",
        "awaiting_step_confirm",
        "awaiting_user_confirmation",
        "awaiting_approval",
        "awaiting_admin_approval",
    }
)


def withdraw_unclaimed_pending_write(state: dict[str, Any]) -> dict[str, Any] | None:
    """The patch that drops a staged write still waiting on the user, or None.

    "Cancel it" said over the reply must also withdraw a write that was
    waiting for approval or details; otherwise a later "yes" approves the
    draft the user just heard cancelled. A write already claimed for
    execution is left to finish and record its outcome, and so is one waiting
    in another environment: it can only be dropped from there.
    """
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else None
    if not pending or pending.get("execution_claim_id"):
        return None
    if str(pending.get("status") or "") not in _WITHDRAWABLE_STATUSES or from_other_environment(pending):
        return None
    return {
        "current_plan": None,
        "pending_task": None,
        "pending_hold_prompt": False,
        "pending_steps": [],
        "completed_steps": [],
        "recipient_candidates": [],
        "file_resolution": {},
    }


def draft_identity(state: dict[str, Any]) -> str:
    """Which draft waits for approval, "" for none: a new one or a changed one is another."""
    pending = state.get("pending_task")
    if not isinstance(pending, dict) or not pending:
        return ""
    return json.dumps([pending.get("type"), pending.get("id"), pending.get("params")], sort_keys=True, default=str)


_WITHDRAW_FAILED = "_withdraw_failed"
_WAITS_ELSEWHERE = "_waits_elsewhere"
WAITS_ELSEWHERE_LINE = "What's waiting in your other environment is still there. Switch back to that environment to cancel it."


def _withdrawn_write_line(pending: dict[str, Any]) -> str:
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    action = str(params.get("invoke_action") or "")
    thing = next((name for suffix, name in _PENDING_WRITE_THING.items() if action.endswith(suffix)), "that")
    return f"I've dropped {thing} too, so nothing will be sent." if thing != "that" else (
        "I've dropped what was waiting for your approval too."
    )


async def adopt_or_fresh(adopted: Any, fresh: Any):
    """Drain an adopted speculative run; if it was cancelled empty, run fresh.

    A speculative run that hit a stop marker (or any other early cancel) ends
    with an empty ``cancelled`` completion and no text. Adopting that verbatim
    meant the user's turn got no answer at all, so the confirmed turn falls
    back to the same fresh call it would have made without speculation.

    The same fallback applies when the adopted run turns out to have hit a
    side effect it may not perform unconfirmed (SpeculativeSideEffectBlocked
    from the commit of its deferred writes): nothing was replayed, so the turn
    is redone on the normal path.
    """
    produced_text = False
    produced_any = False
    try:
        async for event in adopted:
            if isinstance(event, AssistantStreamComplete):
                if (
                    not produced_text
                    and str(getattr(event, "model", "") or "") == "cancelled"
                    and not str(getattr(event, "full_content", "") or "").strip()
                ):
                    logger.info("pipecat_voice_speculative_cancelled_fallback_fresh")
                    async for fresh_event in fresh():
                        yield fresh_event
                    return
                produced_any = True
                yield event
                continue
            if isinstance(event, AssistantStreamEvent) and event.sse_type == "text-delta":
                produced_text = True
            produced_any = True
            yield event
    except SpeculativeSideEffectBlocked:
        if produced_any:
            raise
        logger.info("pipecat_voice_speculative_blocked_fallback_fresh")
        async for fresh_event in fresh():
            yield fresh_event


def says_go_ahead(text: str) -> bool:
    """Whether these words could approve what is waiting, by the rules that approve it: "yes" and also "yes, send the email"."""
    from app.services.conversational_execution_service import CONFIRM_PATTERN
    from app.services.spoken_write_approval import _BARE_CONFIRM, _NATURAL_CONFIRM_RE

    said = (text or "").strip()
    return is_bare_confirmation(said) or said.lower() in _BARE_CONFIRM or bool(CONFIRM_PATTERN.match(said) or _NATURAL_CONFIRM_RE.match(said))


class GravitreCognitiveLLMService(LLMService):
    """Pipecat LLMService that delegates to Gravitre One Brain."""

    def __init__(
        self,
        *,
        app_settings: Any,
        org_id: str,
        user_id: str,
        agent: dict[str, Any] | None = None,
        conversation_id: str | None = None,
        speculative_coordinator: SpeculativeGenerationCoordinator | None = None,
        require_history_access: Callable[[], Awaitable[None]] | None = None,
        environment_name: str = "production",
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._dispatch_diagnostic_sink = None
        # Never assign to self._settings — AIService owns that for Pipecat ServiceSettings.
        self._require_history_access = require_history_access
        self.access_removed = False
        self._app_settings = app_settings
        self._org_id = org_id
        self._user_id = user_id
        self._agent = agent
        self._conversation_id = conversation_id
        self._environment_name = environment_name
        # Voice-SLO follow-up (2026-09-05): shared with SpeculativePrefetchProcessor
        # via pipeline.py so a speculative run started on probable-EOT can be
        # adopted here at confirmed end-of-turn instead of re-running the call.
        self._speculative_coordinator = speculative_coordinator
        # P0 conversation parity: hydrate durable history once per voice socket.
        # Pipecat still owns the live in-socket context; this seed bridges prior
        # text/voice turns and reconnects without duplicating turns completed
        # during the current socket.
        self._durable_history_loaded = False
        self._durable_history: list[dict[str, Any]] = []
        self._durable_summary: str | None = None
        self._durable_load_lock = asyncio.Lock()
        self._interrupt_reporter: Any | None = None
        self._cut_off: asyncio.Event | None = None  # Set once the last interruption has ended the reply it was for.
        # One brain, one prompt: the canonical assistant system prompt text chat
        # builds (persona, org context, agent memory). Text rebuilds it every
        # turn; voice reuses it only while it is fresh and, for an agent whose
        # memory section is retrieved from the question, only for the same text
        # (so a speculative run and its confirmed turn share one build).
        self._base_prompt: str | None = None
        self._base_prompt_built_at = 0.0
        self._base_prompt_query: str | None = None
        self._base_prompt_lock = asyncio.Lock()
        # Rows persisted to this conversation after the seed was read (text typed
        # while Talk is open, and this socket's own voice turns), refreshed per
        # turn so voice sees what was typed and text sees what was said.
        self._durable_live_rows: list[dict[str, Any]] = []
        self._durable_watermark: str | None = None
        self._durable_owned = False
        self._durable_refreshed_at = 0.0
        self._conversation_prepared: str | None = None
        # Per-turn latency record (voice_turn_trace.VoiceTurnTrace), set by pipeline.py.
        self._turn_trace: Any | None = None
        self._turn_brain_marks: list[dict[str, Any]] = []
        self._turn_usage: TurnUsage | None = None
        self._adopted_usage: TurnUsage | None = None
        # Set once this turn pushed answer text through the TTS sentence
        # aggregator, which may still be holding its last sentence.
        self._tts_text_pending = False
        # Whether anything was spoken in the current turn, and the last early
        # acknowledgement (so consecutive deep turns do not repeat it).
        self._turn_spoke = False
        self._last_ack: str | None = None
        # The request a barge-in cancelled before any answer was spoken. It is
        # merged into the next turn instead of being silently lost.
        self._carry_user_text: str | None = None
        # The current turn already merged a request carried from a cancelled one.
        self._turn_was_carried = False
        # What a previous connection's work did while the user was away
        # (voice_connection_recovery), said once at the start of the next turn.
        self._recovery_line: str | None = None
        self._open_cancel_since: float | None = None  # "Cancel it" was said but not answered yet; the work it cancels started here.
        self._cancel_said_at = 0.0
        self._cancelled_drafts: list[asyncio.Task[str | None]] = []  # What was waiting for approval each time they said it.
        # True once this connection has really read whether a write waits for a "yes".
        self._pending_known = False
        self._recovery_marker: dict[str, Any] | None = None
        #: Set by the pipeline on connect: prepare_connection_recovery() running.
        self.recovery_task: asyncio.Task[Any] | None = None
        # This connection replaced an earlier one on the conversation (set by
        # the pipeline when it claims ownership).
        self.replaced_connection = False
        # The approval version this turn's bare "yes" answers, bound for the
        # turn's work (approval_expectation) and released when the turn ends.
        self._approval_ctx_token: Any = None
        # Fire-and-forget bookkeeping (kept referenced until done).
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._active_user_text = ""
        self._answer_started = False
        # ElevenLabs stability currently applied; the pipeline starts on the
        # medium baseline. Changed only when a turn's tier needs a different one.
        self._voice_stability: float | None = None
        # This reply's id (bound when its LLM response opened).
        self._reply_id: int | None = None
        # voice_interrupt_intents_v1: the request a barge-in cut off before its
        # answer began (acknowledgement or not), for a correction to revise.
        self._revisable_user_text: str | None = None
        # When the current (or last) confirmed turn started, monotonic: a
        # "cancel it" reports the write effects recorded since then.
        self._turn_started_mono: float | None = None
        # When the turn counts as confirmed: its start, moved later by the
        # deliberate waits before the brain (a held go-ahead, a reconnect
        # wait). The deep acknowledgement delay runs from here.
        self._turn_confirmed_mono: float | None = None
        # The speculative run this turn adopted. Its producer is a task of its
        # own, so cancelling the turn does not stop it: the turn ending, for
        # any reason, cancels it (see _release_adopted_run).
        self._adopted_run: Any | None = None
        # The current turn's TurnCancellation (process_frame).
        self._turn_work: TurnCancellation | None = None
        # Assistant row id -> heard text from a barge-in (patch_live_assistant_row).
        self._assistant_rewrites: dict[str, str] = {}
        # How a silenced reply's result was delivered: None (not yet), "spoken"
        # or "visible" (see _resume_speech_for_result).
        self._result_delivery: str | None = None
        # The carried text is an unfinished fragment the user went on from
        # (voice_incomplete_turn_hold_v1): it is always joined, never replaced.
        self._carry_is_fragment = False
        self._turn_told = False  # The page was told this turn is over.
        # Some of this turn's answer was already handed to the TTS.
        self._answer_spoken = False
        # The governed Goal read the answer-first scheduler is holding, if any.
        self._governed_held: str | None = None
        # voice_reply_playback.VoicePlaybackTracker, set by pipeline.py: knows
        # which spoken sentences were filler or tool narration.
        self._playback_tracker: Any | None = None
        # voice_answer_first_v1: the playout clock (set by pipeline.py) and this
        # turn's held filler / progress lines with the task releasing them.
        self._playout_clock: Any | None = None
        self._answer_first: AnswerFirstSpeech | None = None
        self._answer_first_task: asyncio.Task[Any] | None = None
        # voice_explain_aside_v1: a confirmed turn is running (its work is the
        # task an aside explains), the aside answering now, and what the
        # running task has done so far (the aside's facts).
        self._turn_active = False
        self._aside_task: asyncio.Task[Any] | None = None
        self._aside_work: TurnCancellation | None = None
        self._task_progress: dict[str, Any] = {}
        # The running task's request was stored ahead of an aside's rows, so
        # history reads in the order it was said; the task adds only its reply.
        self._turn_request_stored = False

    async def _apply_tier_voice(self, tier: str | None, adaptation: str | None = None) -> None:
        """Livelier delivery for light turns, steadier for deep (stability only).

        Sent only when the tier's value differs from what is applied, so
        consecutive same-tier turns never touch the TTS. The frame reaches the
        TTS before this turn's first sentence, so the new context opens with it.
        """
        if not bool(getattr(self._app_settings, "voice_tier_expression", True)):
            return
        try:
            from app.services.tier1_voice_service import (
                CONVERSATIONAL_VOICE_SETTINGS,
                voice_stability_for_tier,
            )

            current = (
                self._voice_stability
                if self._voice_stability is not None
                else float(CONVERSATIONAL_VOICE_SETTINGS["stability"])
            )
            target = voice_stability_for_tier(tier)
            # Bounded control supported by the current synthesizer. Presentation
            # changes only: never forward model-generated delivery tags as policy.
            if isinstance(adaptation, str) and adaptation in {"acknowledge_briefly", "offer_options", "reduce_verbosity"}:
                target = max(target, voice_stability_for_tier("deep"))
            if target == current:
                return
            from pipecat.services.elevenlabs.tts import ElevenLabsTTSService

            settings_type = getattr(self, "_voice_tts_settings_type", ElevenLabsTTSService.Settings)
            await self.push_frame(TTSUpdateSettingsFrame(delta=settings_type(stability=target)))
            self._voice_stability = target
        except Exception:  # noqa: BLE001 - delivery tuning must never break a turn
            logger.debug("pipecat_voice_tier_voice_skipped", exc_info=True)

    async def _ensure_durable_context(self) -> None:
        """Load the durable seed once per socket, off the event loop.

        Both the speculative run and the confirmed turn can ask first; the lock
        makes the second caller wait for the first load instead of repeating it.
        """
        if self._durable_history_loaded:
            return
        async with self._durable_load_lock:
            if self._durable_history_loaded:
                return
            history, self._durable_summary = await asyncio.to_thread(
                self._load_durable_conversation_context
            )
            self._durable_history = self._drop_trailing_unanswered_user_turns(history)
            self._durable_history_loaded = True

    async def shared_turn_inputs(self, user_text: str) -> dict[str, Any]:
        """Turn inputs text chat passes to the brain: system prompt plus injection hardening.

        Used by both the confirmed turn and the speculative run so an adopted
        speculative answer was produced under exactly the same prompt.
        """
        from app.services.shared_turn_preparation import build_turn_system_prompt, harden_against_injection

        agent_id = str((self._agent or {}).get("id") or "") or None
        if self._base_prompt_stale(user_text, agent_id=agent_id):
            async with self._base_prompt_lock:
                if self._base_prompt_stale(user_text, agent_id=agent_id):
                    try:
                        self._base_prompt = await asyncio.to_thread(
                            build_turn_system_prompt,
                            self._app_settings,
                            self._org_id,
                            user_id=self._user_id,
                            agent_id=agent_id,
                            query=user_text,
                            environment_name=self._environment_name,
                        )
                    except Exception as exc:  # noqa: BLE001 - never make Talk unavailable
                        logger.warning("pipecat_base_prompt_build_failed org_id=%s err=%s", self._org_id, exc)
                        self._base_prompt = self._base_prompt or ""
                    self._base_prompt_built_at = time.monotonic()
                    self._base_prompt_query = user_text
        prompt = self._base_prompt or None
        if prompt:
            prompt = f"{prompt}\n\n{VOICE_NO_VOLUNTEERED_DATA_NOTE}"
            prompt = await harden_against_injection(
                self._app_settings,
                org_id=self._org_id,
                conversation_id=self._conversation_id,
                system_prompt=prompt,
                user_text=user_text,
                surface="voice",
            )
        return {"assistant_base_prompt": prompt}

    def _base_prompt_stale(self, user_text: str, *, agent_id: str | None) -> bool:
        if self._base_prompt is None:
            return True
        if time.monotonic() - self._base_prompt_built_at > BASE_PROMPT_MAX_AGE_S:
            # Connected apps and org context change; text rebuilds every turn.
            return True
        # An agent's memory section is retrieved for the question asked.
        return bool(agent_id) and self._base_prompt_query != user_text

    async def speculative_durable_context(self) -> tuple[list[dict[str, Any]], str | None, str | None]:
        """Return the same durable history/summary used by confirmed voice turns."""
        if self._require_history_access is not None:
            await self._require_history_access()
        await self._ensure_durable_context()
        await self._refresh_durable_tail()
        return self._durable_rows(), self._durable_summary, self._conversation_id

    def _durable_rows(self) -> list[dict[str, Any]]:
        """Seed plus rows persisted since; merged with the socket by merge_durable_and_socket_history."""
        return [dict(m) for m in self._durable_history] + [
            {**{k: v for k, v in dict(m).items() if k != "_id"}, "_live": True}
            for m in self._durable_live_rows
        ]

    async def _refresh_durable_tail(self) -> None:
        """Read rows persisted to the conversation since the last read (one small query)."""
        if not self._conversation_id or not self._durable_owned:
            return
        now = time.monotonic()
        if now - self._durable_refreshed_at < DURABLE_REFRESH_MIN_INTERVAL_S:
            return
        self._durable_refreshed_at = now
        try:
            rows = await asyncio.to_thread(self._load_rows_since, self._conversation_id, self._durable_watermark)
        except Exception as exc:  # noqa: BLE001 - history refresh is best-effort
            logger.debug("pipecat_durable_refresh_failed error=%s", exc)
            return
        for row in rows:
            created = str(row.get("created_at") or "")
            if created:
                self._durable_watermark = created
            role = str(row.get("role") or "")
            content = str(row.get("content") or "")
            if role in {"user", "assistant"} and content.strip():
                if role == "assistant" and row.get("id"):
                    content = self._assistant_rewrites.get(str(row.get("id")), content)
                live = {"role": role, "content": content}
                if row.get("id"):
                    live["_id"] = str(row.get("id"))
                self._durable_live_rows.append(live)
        self._durable_live_rows = self._durable_live_rows[-96:]

    def patch_live_assistant_row(self, message_id: str, content: str) -> None:
        """A barge-in rewrote a stored assistant row: update the cached copy.

        Live rows are read once (by creation time), so a completed reply that
        was cached before the user cut it in would keep its full, unheard text
        in every later turn's history.
        """
        if not message_id:
            return
        # Kept for rows not read yet: the rewrite can land (or be noted in
        # memory at the barge-in) before the next tail refresh reads the row.
        self._assistant_rewrites[message_id] = content
        if len(self._assistant_rewrites) > 64:
            self._assistant_rewrites.pop(next(iter(self._assistant_rewrites)))
        for row in self._durable_live_rows:
            if row.get("_id") == message_id and row.get("role") == "assistant":
                row["content"] = content

    def _strip_spoken_fillers(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Drop filler and tool narration from the socket's assistant messages.

        The in-socket context is built from the words the TTS spoke, so it
        holds "Sure, let me look." and "Let me check your CRM." as if they were
        part of the answer; the stored rows do not. Only text this socket spoke
        as filler/progress is removed.
        """
        tracker = self._playback_tracker
        phrases = tracker.non_answer_phrases() if tracker is not None else []
        if not phrases:
            return history
        cleaned: list[dict[str, Any]] = []
        for message in history or []:
            if str(message.get("role") or "") == "assistant":
                text = strip_non_answer_speech(str(message.get("content") or ""), phrases)
                if not text.strip():
                    continue
                message = {**message, "content": text}
            cleaned.append(message)
        return cleaned

    def _load_rows_since(self, conversation_id: str, watermark: str | None) -> list[dict[str, Any]]:
        from app.workflows.repository import get_supabase_client

        query = (
            get_supabase_client(self._app_settings)
            .table("conversation_messages")
            .select("id,role,content,created_at")
            .eq("conversation_id", conversation_id)
        )
        if watermark:
            query = query.gt("created_at", watermark)
        response = query.order("created_at", desc=False).limit(48).execute()
        return list(getattr(response, "data", None) or [])

    def _dispatch_note(self, stage: str, **meta: Any) -> None:
        sink = self._dispatch_diagnostic_sink
        if sink is not None:
            try:
                sink(stage, meta)
            except Exception:
                logger.debug("voice_dispatch_diagnostic_failed", exc_info=True)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        from app.services.pipecat_voice.json_audio_serializer import ReplyRecoveryRequestFrame

        if isinstance(frame, ReplyRecoveryRequestFrame):
            await super().process_frame(frame, direction)
            session = self._voice_session()
            if session is not None and direction == FrameDirection.DOWNSTREAM:
                text = session.reserve_reply_recovery(frame.reply_id, frame.connection_token)
                if text is not None:
                    speak = TTSSpeakFrame(text=text, append_to_context=False)
                    setattr(speak, "gravitre_reply_id", frame.reply_id)
                    setattr(speak, "gravitre_pcm_recovery", True)
                    await self.push_frame(speak, direction)
            return
        if isinstance(frame, InterruptionFrame) and direction == FrameDirection.DOWNSTREAM and self._interrupt_reporter is not None:
            frame.gravitre_cut_off = self._cut_off = asyncio.Event()
            frame.gravitre_cuts_off_work = self._turn_work  # This turn's work, however late the stop is handled.
        if isinstance(frame, LLMContextFrame):
            self._dispatch_note("context_received", provisional=bool(getattr(frame, "speculation", False)),
                                direction=getattr(direction, "name", None), frame_id=frame.id)
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame):
            # A real barge-in cuts an aside off too.
            self._cancel_aside("barge_in")
        if isinstance(frame, LLMContextFrame) and getattr(frame, "speculation", False):
            # Pipecat's provisional context for a turn that has not ended. This
            # service runs its own speculative path (speculative_prefetch.py);
            # answering this frame would run the full governed turn, tools
            # included, on text the user has not finished saying.
            logger.info("pipecat_voice_provisional_context_ignored org_id=%s", self._org_id)
            return
        if isinstance(frame, LLMContextFrame):
            self._dispatch_note("context_accepted", frame_id=frame.id)
            # The reply they cut off is ended by the next stage. Until it has, that would end this turn instead: a "yes" lost.
            if self._cut_off is not None:
                try:
                    await asyncio.wait_for(self._cut_off.wait(), CUT_OFF_WAIT_S)
                except TimeoutError:
                    logger.warning("pipecat_voice_cut_off_late org_id=%s", self._org_id)
                except asyncio.CancelledError:  # They spoke again. Nothing of this was answered, so it goes with what they say next.
                    self._carry_unstarted(str(getattr(frame, "gravitre_asked", None) or "").strip())
                    raise
                self._cut_off = None
            # The reply id is bound here, on the frame that opens this reply's
            # TTS context, so its audio keeps this id however late it arrives.
            start = LLMFullResponseStartFrame()
            session = self._voice_session()
            if session is not None:
                self._reply_id = session.begin_reply()
                setattr(start, "gravitre_reply_id", self._reply_id)
            await self.push_frame(start)
            self._tts_text_pending = False
            self._result_delivery = None
            self._answer_spoken = False
            self._governed_held = None
            # This turn's own work token. A barge-in, "cancel it" or a
            # correction cancels it; later turns get a new one and never
            # un-cancel it, so a straggling worker of this turn stays refused.
            turn_work = TurnCancellation()
            self._turn_work = turn_work
            if session is not None:
                session.bind_turn_work(turn_work)
            self._task_progress = {"request": "", "running": {}, "done": [], "answer": ""}
            self._turn_request_stored = False
            self._turn_told = False
            self._turn_active = True
            if session is not None:
                session.work_active = True
            try:
                await self.start_processing_metrics()
                self._turn_brain_marks = []
                # Counters only (voice_turn_usage): every model call this
                # turn's tasks make, wherever they are made.
                usage = TurnUsage(is_cancelled=lambda work=turn_work: work.cancelled)
                self._turn_usage = usage
                with bound_turn_cancellation(turn_work), bound_turn_usage(usage):
                    await self._run_gravitre_turn(frame.context, getattr(frame, "gravitre_asked", None))
            except _TurnYieldedToUser as yielded:
                # Nothing of the fragment was said or shown. It is answered
                # together with what the user says next, as one request.
                self._carry_user_text = yielded.user_text
                self._carry_is_fragment = True
                self._revisable_user_text = None
                logger.info("pipecat_voice_incomplete_turn_yielded org_id=%s", self._org_id)
            except asyncio.CancelledError:
                # Barge-in cancelled this turn. If none of the answer was spoken
                # yet, keep the request for the next turn ("Email Sarah the
                # deck" ... "and cc Mike").
                # An acknowledgement or progress line ("Sure, one moment.") is
                # not an answer: the request it acknowledged is still owed, so
                # it is carried too. Once answer words were spoken it is not
                # (repeating it would restart the answer from the top); a stop
                # or cancel on the next turn drops it. A request that was
                # itself carried is never carried again, so it cannot loop.
                # Never when the turn already reached a provider with a write:
                # re-running the request would send it again. That write
                # finishes and records its outcome on its own.
                wrote = self._turn_reached_a_write()
                if (
                    self._active_user_text
                    and not self._answer_started
                    and not self._answer_spoken
                    and not self._turn_was_carried
                    and not wrote
                ):
                    self._carry_user_text = self._active_user_text
                    logger.info("pipecat_voice_unanswered_turn_carried org_id=%s", self._org_id)
                # A correction revises the request it cut off even after an
                # acknowledgement was spoken: the revised request is answered
                # instead of the original, so nothing restarts from the top.
                self._revisable_user_text = (
                    self._active_user_text
                    if self._active_user_text and not self._answer_started and not wrote
                    else None
                )
                if wrote:
                    logger.info(
                        "pipecat_voice_cancelled_turn_not_carried_after_write org_id=%s", self._org_id
                    )
                raise
            except _OrgContextForbidden:
                await self._end_for_removed_access()
            except Exception as exc:  # noqa: BLE001
                # str(exc) stays in the log, which is where a stack-shaped string
                # belongs. What went downstream before was the same raw exception
                # text -- on the voice path, so the failure mode was the user
                # hearing a Python error read aloud. Local import mirrors the
                # house style below and keeps the Composer out of the module's
                # import cycle.
                from app.services.response_composer import TTS_SAFE_ERROR, safe_voice_text

                logger.exception("pipecat_cognitive_llm_failed error=%s", exc)
                # Through the content gate even though the input is already the
                # safe line. The AST guard only checks that this argument is a
                # reference, so if it ever becomes a variable carrying something
                # else, this is what still stands between that and the listener.
                spoken = safe_voice_text(TTS_SAFE_ERROR)
                await self.push_error(error_msg=spoken, exception=exc)
                await self.push_frame(ErrorFrame(error=spoken))
            finally:
                self._release_approval_expectation()
                self._release_adopted_run()
                if self._turn_usage is not None and self._adopted_usage is not None:
                    self._turn_usage.absorb(self._adopted_usage, adopted=True)
                self._adopted_usage = None
                await self._stop_answer_first()
                await self.stop_processing_metrics()
                if session is not None:
                    # No new aside starts for a turn that is ending.
                    session.work_active = False
                # An aside still speaking finishes first: this turn's response
                # is closed after it, never in the middle of it.
                await self._await_aside()
                self._turn_active = False
                asked = getattr(frame, "gravitre_asked", None)
                if asked and not self._turn_told:  # It ended without an answer of its own. The page mustn't go on waiting for one.
                    await self.push_frame(OutputTransportMessageUrgentFrame(
                        message={"type": "assistant_turn.ended", "user_text": asked}))
                end = LLMFullResponseEndFrame()
                setattr(end, "gravitre_reply_id", self._reply_id)
                await self.push_frame(end)
                self._finish_turn_trace()
                self._note_undelivered_outcome()
            return
        await self.push_frame(frame, direction)

    def _carry_unstarted(self, asked: str) -> None:
        """Keep a request whose turn was cut off before it began. A stop or cancel withdraws; a murmur or an echo asks for nothing."""
        meant, session = classify_interrupt_intent(asked), self._voice_session()
        if meant in (InterruptIntent.STOP, InterruptIntent.TASK_CANCEL):
            self._carry_user_text = None
            self._revisable_user_text = None
            if meant is InterruptIntent.TASK_CANCEL and self._open_cancel_since is None:
                self._open_cancel_since = self._turn_started_mono or time.monotonic()
            if meant is InterruptIntent.TASK_CANCEL:
                self._note_cancelled_draft()
        elif asked and meant is not InterruptIntent.SPEECH_STOP and not is_filler_only(asked) and not (
            session is not None and asked not in (getattr(session, "typed_lines", None) or []) and session.is_echo_of_bot(asked, strict=True)
        ):
            self._carry_user_text = f"{self._carry_user_text or ''} {asked}".strip()

    def _note_cancelled_draft(self) -> None:
        """Remember what waits for approval as they say "cancel": a draft made later, in Chat perhaps, isn't what they meant."""
        async def _waiting() -> str | None:
            state = await load_revision_task_state(self._app_settings, org_id=self._org_id, conversation_id=self._conversation_id)
            return None if not isinstance(state, dict) or state.get("_unavailable") else draft_identity(state)

        self._cancel_said_at = time.monotonic()
        self._cancelled_drafts.append(asyncio.create_task(_waiting()))

    async def _end_for_removed_access(self) -> None:
        """The speaker is no longer in this workspace: say so, and end the session once it was heard.

        The pipeline finishes the sentence, then AccessRemovedNoticeProcessor
        gives the client the same words as a final refusal. Nothing of the
        request was run, stored or carried to another turn.
        """
        logger.info("pipecat_voice_access_removed org_id=%s user_id=%s", self._org_id, self._user_id)
        self.access_removed = True
        self._carry_user_text = None
        self._revisable_user_text = None
        await self._speak_narration_now(ACCESS_REMOVED_MESSAGE, ANSWER)
        await self.push_frame(EndWorkerFrame(reason="access removed"), FrameDirection.UPSTREAM)

    async def _replacement_cancel_intent(self, user_text: str) -> InterruptIntent | None:
        """"Cancel it" on a replacement connection reaches the previous connection's work.

        Nothing was cut off on this connection, so there is no barge-in for
        the intent path. A stop this connection owns is armed at once, so a
        write the old connection has not committed is refused (in any
        worker). The cancel is then answered from the old work's write effects
        when it runs in this process, else from the stored task state.
        """
        if classify_interrupt_intent(user_text) is not InterruptIntent.TASK_CANCEL:
            return None
        reporter = self._interrupt_reporter
        if reporter is not None:
            await reporter.arm_cancel_stop()
        return InterruptIntent.TASK_CANCEL

    async def _previous_connection_write(self, completed: list[str], unconfirmed: list[str]) -> None:
        from app.services.pipecat_voice.voice_connection_recovery import (
            COMPLETED,
            IN_PROGRESS,
            UNKNOWN,
            classify_recovery,
        )

        state = await load_revision_task_state(
            self._app_settings, org_id=self._org_id, conversation_id=self._conversation_id
        )
        outcome = classify_recovery(state)
        label = outcome.label or "the action you approved"
        if outcome.kind == COMPLETED and outcome.undelivered:
            from app.services.outcome_verification import evidence_is_verified

            if evidence_is_verified(state["pending_task"].get("result")):
                completed.append(label)
            else:
                unconfirmed.append(label)
        elif outcome.kind in (IN_PROGRESS, UNKNOWN):
            unconfirmed.append(label)

    def _approval_read_back_here(self) -> bool:
        """A staged write's current version was read back on this connection."""
        session = self._voice_session()
        approval = getattr(session, "pending_approval", None)
        return bool(
            approval is not None
            and getattr(session, "approval_read_back_id", None) == approval.approval_action_id
        )

    def _note_pending_approval(
        self,
        state: dict[str, Any] | None,
        *,
        read_back: bool,
        reply_id: int | None = None,
    ) -> None:
        """Record the staged approval in the session (approval_expectation contract).

        ``read_back`` says this connection just presented that version to the
        user (the turn that staged or revised it). An unchanged version keeps
        whatever read-back status it had; a new one read elsewhere is not.
        """
        from app.services.approval_expectation import pending_approval_from_state

        session = self._voice_session()
        if session is None or not isinstance(state, dict) or state.get("_unavailable"):
            return
        approval = pending_approval_from_state(state)
        previous = getattr(session, "pending_approval", None)
        session.pending_approval = approval
        if approval is None:
            session.approval_read_back_id = None
            session.approval_readback_reply_id = None
            return
        same = previous is not None and previous.approval_action_id == approval.approval_action_id
        if read_back:
            session.approval_read_back_id = approval.approval_action_id
            session.approval_readback_reply_id = reply_id
        elif not same:
            session.approval_read_back_id = None
            session.approval_readback_reply_id = None

    def _note_turn_approval(self, complete_event: Any) -> None:
        """After a turn: a version it staged or revised was read back by this reply."""
        state = getattr(complete_event, "task_state", None)
        if not isinstance(state, dict):
            pending = getattr(complete_event, "pending_task", None)
            if pending is None:
                return
            state = {"pending_task": pending}
        from app.services.approval_expectation import pending_approval_from_state

        session = self._voice_session()
        previous = getattr(session, "pending_approval", None)
        current = pending_approval_from_state(state)
        presented = current is not None and (
            previous is None
            or previous.approval_action_id != current.approval_action_id
            or str(getattr(complete_event, "dialogue_mode", "") or "") in {"confirm", "awaiting_approval"}
        )
        self._note_pending_approval(
            state,
            read_back=presented and not self._superseded(),
            reply_id=self._reply_id,
        )

    def _release_approval_expectation(self) -> None:
        token, self._approval_ctx_token = self._approval_ctx_token, None
        if token is None:
            return
        from app.services.approval_expectation import reset_expected_approval

        with contextlib.suppress(ValueError, RuntimeError):
            reset_expected_approval(token)

    async def _approval_expectation_for_yes(self, user_text: str) -> Any:
        """Which approval version a bare "yes" answers.

        Returns its id when this connection read that version back; ``""``
        when nothing is staged (a "yes" then approves nothing); None when the
        state is unknown (legacy behavior, the staged binding still holds);
        or _REREAD_APPROVAL after reading back a version this connection never
        presented (a reconnect during the readback, a draft staged on another
        device, or revised since): the user approves what they heard.
        """
        session = self._voice_session()
        if session is None or not self._conversation_id or not self._org_id:
            return None
        approval = getattr(session, "pending_approval", None)
        state = await load_revision_task_state(
            self._app_settings, org_id=self._org_id, conversation_id=self._conversation_id
        )
        if not isinstance(state, dict) or state.get("_unavailable"):
            if approval is not None and session.approval_read_back_id == approval.approval_action_id:
                return approval.approval_action_id
            return None
        self._note_pending_approval(state, read_back=False)
        current = getattr(session, "pending_approval", None)
        if current is None:
            return ""
        if session.approval_read_back_id == current.approval_action_id:
            return current.approval_action_id
        if await self._reread_pending_approval(state, user_text):
            return _REREAD_APPROVAL
        return ""

    async def _reread_pending_approval(self, state: dict[str, Any], user_text: str) -> bool:
        """Read the staged version back before anything is approved; it becomes the one a "yes" answers."""
        from app.services.approval_expectation import pending_approval_from_state
        from app.services.chat_connector_execution_service import ChatConnectorExecutionService
        from app.services.connector_action_workflows import format_write_approval_message

        approval = pending_approval_from_state(state)
        pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
        params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
        if approval is None or not params:
            return False
        from app.services.conversational_execution_service import ConversationalExecutionService
        from app.services.react_write_gate import PLATFORM_PENDING_TASK_TYPES

        starts = pending.get("type") in PLATFORM_PENDING_TASK_TYPES
        try:
            if starts:
                prompt = ConversationalExecutionService(self._app_settings).build_confirm_message(pending["type"], params)
            else:
                prompt = format_write_approval_message(ChatConnectorExecutionService.plan_from_dict(params))
        except Exception as exc:  # noqa: BLE001
            logger.warning("pipecat_voice_approval_reread_failed error=%s", exc)
            return False
        prompt = re.sub(r"\*\*(.+?)\*\*", r"\1", str(prompt or "")).strip()
        if not prompt:
            return False
        logger.info(
            "pipecat_voice_approval_reread conversation_id=%s reason=not_read_back_here",
            self._conversation_id,
        )
        prompt = f"Before I {'start' if starts else 'send'} anything, here's what I have. {prompt}"
        await self._speak_narration_now(prompt, kind=ANSWER)
        session = self._voice_session()
        if session is not None:
            session.pending_approval = approval
            session.approval_read_back_id = approval.approval_action_id
            session.approval_readback_reply_id = self._reply_id
        await self._close_fixed_reply(user_text, prompt, model="voice_approval_reread")
        return True

    async def _close_fixed_reply(self, user_text: str, text: str, *, model: str) -> None:
        """Save a turn answered without the engine, and tell the browser it is over."""
        reporter = self._interrupt_reporter
        if reporter is not None:
            await reporter.flush_bookkeeping()
        persisted_id, assistant_id = await asyncio.to_thread(
            self._persist_completed_voice_turn,
            user_text=user_text,
            assistant_text=text,
            complete_event=AssistantStreamComplete(full_content=text, tool_results=[], react_result=None, model=model),
        )
        if persisted_id:
            self._conversation_id = persisted_id
            if reporter is not None:
                reporter.mark_turn_persisted(conversation_id=persisted_id, assistant_message_id=assistant_id)
        self._turn_told = True
        await self.push_frame(
            OutputTransportMessageUrgentFrame(
                message={
                    "type": "assistant_turn.complete",
                    "turn_id": str(assistant_id or ""),
                    "conversation_id": self._conversation_id,
                    "user_text": user_text,
                    "text": text,
                }
            )
        )

    async def resume_paused_reply(self) -> bool:
        """"Go on" after "hold on": release held writes and say what was not heard yet.

        The paused reply's unheard part (from the sentence it stopped in) is
        spoken as a reply of its own; while the turn's work is still running,
        what it says next is spoken under that reply too. Never approves
        anything. False when nothing was paused.
        """
        from app.services import voice_pause_gate

        session = self._voice_session()
        paused = getattr(session, "paused_reply", None)
        if session is None or paused is None:
            return False
        session.paused_reply = None
        voice_pause_gate.resume(self._org_id, self._conversation_id)
        reporter = self._interrupt_reporter
        remainder = reporter.paused_remainder(paused) if reporter is not None else ""
        logger.info(
            "pipecat_voice_pause_resumed org_id=%s turn_active=%s remainder_chars=%d",
            self._org_id,
            self._turn_active,
            len(remainder),
        )
        if self._turn_active:
            # This turn's later words belong to the resumed reply, not the muted one.
            self._result_delivery = "spoken"
        await self.push_frame(LLMFullResponseEndFrame())
        start = LLMFullResponseStartFrame()
        self._reply_id = session.begin_reply()
        setattr(start, "gravitre_reply_id", self._reply_id)
        await self.push_frame(start)
        self._tts_text_pending = False
        if remainder:
            await self._push_spoken_text(remainder)
        if not self._turn_active:
            await self.push_frame(LLMFullResponseEndFrame())
        return True

    def _end_pause_for(self, intent: InterruptIntent | None) -> None:
        """A turn other than an explanation ends a pause; its held writes are refused."""
        from app.services import voice_pause_gate

        session = self._voice_session()
        if session is None or getattr(session, "paused_reply", None) is None:
            return
        if intent is InterruptIntent.EXPLAIN:
            return
        paused = session.paused_reply
        session.paused_reply = None
        voice_pause_gate.end_pause(self._org_id, self._conversation_id)
        reporter = self._interrupt_reporter
        if reporter is not None and isinstance(paused, dict):
            # The paused reply will not resume: keep only what was heard of it.
            try:
                reporter.reconcile_abandoned_pause(paused.get("reply_id"))
            except Exception:
                logger.debug("pipecat_abandoned_pause_reconcile_failed", exc_info=True)

    async def prepare_connection_recovery(self) -> None:
        """On connect: what did earlier work on this conversation do while the user was away?

        Reads task_state once (off the loop) and classifies the latest write
        from the stored records only (voice_connection_recovery). A result the
        user was never told is said once, at the start of their next turn, and
        shown at once; nothing is re-run. A pending approval is loaded too, as
        not yet read back on this connection: a bare "yes" re-reads it first.
        """
        from app.services.pipecat_voice.speculative_generation import load_revision_task_state
        from app.services.pipecat_voice.voice_connection_recovery import (
            PENDING,
            UNDELIVERED_KEY,
            classify_recovery,
            recovery_line,
        )

        if not self._conversation_id or not self._org_id:
            return
        try:
            state = await load_revision_task_state(
                self._app_settings, org_id=self._org_id, conversation_id=self._conversation_id
            )
        except Exception as exc:  # noqa: BLE001 - recovery is best effort
            logger.debug("pipecat_voice_recovery_read_failed error=%s", exc)
            return
        self._note_pending_approval(state, read_back=False)
        self._pending_known = isinstance(state, dict) and not state.get("_unavailable")
        outcome = classify_recovery(state)
        logger.info(
            "pipecat_voice_connection_recovery conversation_id=%s outcome=%s undelivered=%s",
            self._conversation_id,
            outcome.kind,
            outcome.undelivered,
        )
        if not outcome.should_announce:
            return
        if outcome.kind == PENDING and from_other_environment(state.get("pending_task")):
            return  # It can't be approved here, so don't ask for a yes.
        line = recovery_line(outcome)
        if not line:
            return
        self._recovery_line = line
        marker = state.get(UNDELIVERED_KEY) if isinstance(state, dict) else None
        self._recovery_marker = dict(marker) if isinstance(marker, dict) else None
        with contextlib.suppress(Exception):
            await self.push_frame(
                OutputTransportMessageUrgentFrame(
                    message={"type": "session.recovered", "outcome": outcome.kind, "text": line}
                )
            )

    async def _say_recovery_line(self) -> str | None:
        """Say the recovered outcome once, before this turn's answer; clear its marker."""
        line, self._recovery_line = self._recovery_line, None
        marker = getattr(self, "_recovery_marker", None)
        self._recovery_marker = None
        if not line:
            return None
        await self._speak_narration_now(line, kind=ANSWER)
        from app.services.pipecat_voice.voice_connection_recovery import UNDELIVERED_KEY

        def _clear(state: dict[str, Any]) -> dict[str, Any] | None:
            return {UNDELIVERED_KEY: None} if marker and state.get(UNDELIVERED_KEY) == marker else None

        with contextlib.suppress(Exception):
            from app.services.conversation_state_service import get_conversation_state_service

            await get_conversation_state_service().update_task_state_from(
                str(self._conversation_id), str(self._org_id), _clear
            )
        return line

    def _note_undelivered_outcome(self) -> None:
        """This turn reached a write but its connection is gone or replaced: leave a marker.

        The next connection reads it (prepare_connection_recovery) and tells
        the user what happened. Written in the background, from the stored
        state, so it never delays or blocks the turn's own bookkeeping.
        """
        session = self._voice_session()
        if session is None or not self._conversation_id or not self._org_id:
            return
        if not (getattr(session, "superseded", False) or not getattr(session, "client_connected", True)):
            return
        if not self._turn_reached_a_write():
            return
        from app.services.pipecat_voice.voice_connection_recovery import (
            UNDELIVERED_KEY,
            undelivered_marker,
        )

        token = str(getattr(session, "connection_token", "") or "")

        def _mark(state: dict[str, Any]) -> dict[str, Any] | None:
            pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
            return {
                UNDELIVERED_KEY: undelivered_marker(
                    status=str(pending.get("status") or ""),
                    label=str(pending.get("label") or ""),
                    connection=token,
                )
            }

        async def _write() -> None:
            try:
                from app.services.conversation_state_service import get_conversation_state_service

                await get_conversation_state_service().update_task_state_from(
                    str(self._conversation_id), str(self._org_id), _mark, effect_record=True
                )
                logger.info(
                    "pipecat_voice_outcome_undelivered conversation_id=%s superseded=%s",
                    self._conversation_id,
                    bool(getattr(session, "superseded", False)),
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("pipecat_voice_undelivered_marker_failed error=%s", exc)

        task = asyncio.create_task(_write())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    def _turn_reached_a_write(self) -> bool:
        """True when this turn's WRITE reached the provider (started, done or uncertain).

        A write that was blocked before sending, or failed, changed nothing.
        """
        from app.services.voice_barge_in_write import (
            STATUS_COMPLETED,
            STATUS_STARTED,
            STATUS_UNCERTAIN,
            write_effects_since,
        )

        since = self._turn_started_mono
        if since is None:
            return False
        try:
            effects = write_effects_since(self._org_id, self._conversation_id, since)
        except Exception:  # noqa: BLE001
            return True
        return any(e.get("status") in (STATUS_STARTED, STATUS_COMPLETED, STATUS_UNCERTAIN) for e in effects)

    async def _run_gravitre_turn(self, context: Any, words: str | None = None) -> None:
        from app.operators.agent_intelligence import get_agent_intelligence
        from app.services.composer_failure_triggers import (
            VOICE_TURN_FAILURE_MESSAGE,
            is_voice_turn_failure_probe,
        )
        from app.services.operator_task_intent import resolve_voice_turn_routing

        # Disposable fault path, isolated smoke org + sentinel conversation only.
        # The except-handler in process_frame is unreachable otherwise, so without
        # this the fix above could only ever be argued from code review.
        if is_voice_turn_failure_probe(
            org_id=self._org_id, conversation_id=self._conversation_id
        ):
            raise RuntimeError(VOICE_TURN_FAILURE_MESSAGE)

        if self._require_history_access is not None:
            try:
                await self._require_history_access()
            except Exception:
                if self._speculative_coordinator is not None:
                    self._speculative_coordinator.cancel()
                raise
        user_text, history = turn_from_context(context, words)
        asked = user_text  # As they said it: later steps may join it to an unanswered question or tidy its spelling.
        self._dispatch_note("context_decoded", has_user_text=bool(user_text), history_count=len(history))
        if not user_text:
            return
        session = self._voice_session()
        typed_lines = getattr(session, "typed_lines", None)
        typed = isinstance(typed_lines, list) and user_text in typed_lines
        if typed:
            typed_lines.remove(user_text)
        if is_filler_only(user_text):
            # Backstop for UtteranceGateProcessor: a hesitation is not a request.
            logger.info("pipecat_voice_filler_turn_skipped org_id=%s", self._org_id)
            return
        if session is not None and not typed and session.is_echo_of_bot(user_text, strict=True):
            # The mic picked up Gravitre's own voice. Answering it would
            # restart the reply from the beginning. Checked before anything is
            # stored, and any carried request stays carried for the next turn.
            logger.info("pipecat_voice_echo_turn_skipped org_id=%s", self._org_id)
            return
        intent = self._interrupt_intent(user_text)
        session_paused = getattr(self._voice_session(), "paused_reply", None) is not None
        if session_paused and is_resume_request(user_text):
            # "Go on" reached the brain as a turn (the pause outlived its turn).
            await self.resume_paused_reply()
            return
        if session_paused:
            self._end_pause_for(intent or classify_interrupt_intent(user_text))
        if intent is None and self.replaced_connection and self._interrupt_intents_enabled():
            intent = await self._replacement_cancel_intent(user_text)
        if intent is InterruptIntent.SPEECH_STOP:
            # "stop talking" reached the brain as a turn (the turn strategy
            # normally keeps it out). It asks for silence, not an answer.
            logger.info("pipecat_voice_speech_stop_turn_skipped org_id=%s", self._org_id)
            return
        trace = self._turn_trace
        if trace is not None:
            trace.begin_turn()
            if self._turn_usage is not None:
                trace.attach_usage(self._turn_usage)
        self._turn_spoke = False
        previous_turn_started = self._turn_started_mono
        self._turn_started_mono = time.monotonic()
        self._turn_confirmed_mono = self._turn_started_mono
        hold_s = incomplete_turn_hold_seconds(self._app_settings)
        hold_starts = self._user_turn_starts() if hold_s > 0 and is_syntactically_incomplete(user_text) else None
        if intent is InterruptIntent.TASK_CANCEL:
            await self._answer_task_cancel(user_text, since=previous_turn_started)
            return
        confirm_hold_s = confirmation_hold_seconds(self._app_settings)
        bare_yes = is_bare_confirmation(user_text)
        if confirm_hold_s > 0 and bare_yes and (
            self._approval_read_back_here() or answers_assistant_question(user_text, history)
        ):
            # voice_confirmation_hold_v1: before the brain runs (so before any
            # approval is consumed or write executed) make sure the go-ahead
            # is final. Raises _TurnYieldedToUser when the user went on.
            async with self._deliberate_wait():
                await self._hold_bare_confirmation(user_text, confirm_hold_s)
        if self._interrupt_reporter is not None:
            # A confirmed new user turn ends the interrupted one: let its
            # bookkeeping finish and release the stop marker it armed, so this
            # turn is not mistaken for a stopped one.
            await self._interrupt_reporter.settle_barge_in()
            if self._interrupt_reporter.conversation_id:
                self._conversation_id = self._interrupt_reporter.conversation_id
        await self._ensure_durable_context()
        # Same conversation row and ledger ingest text runs before the brain,
        # so the first turn's approvals persist (minted ids get their row now).
        await self._prepare_conversation(user_text)
        await self._refresh_durable_tail()
        if trace is not None:
            trace.note("durable_ready")
        history = self._merge_durable_and_socket_history(
            self._durable_rows(), self._strip_spoken_fillers(history)
        )
        user_text = reconstitute_spoken_identity_fields(user_text)
        carried, self._carry_user_text = self._carry_user_text, None
        revisable, self._revisable_user_text = self._revisable_user_text, None
        if carried and (intent or classify_interrupt_intent(user_text)) is InterruptIntent.STOP:
            # "Stop" after the request was cut off: the user dropped it.
            logger.info("pipecat_voice_carried_request_dropped_on_stop org_id=%s", self._org_id)
            carried = None
        if intent is InterruptIntent.EXPLAIN:
            # "Wait, why?" is answered on its own, from the active task; the
            # request it paused stays exactly as it was, still carried, and
            # "go on" / "yes" on the next turn continues it.
            self._carry_user_text = carried
            carried = None
        elif intent is InterruptIntent.CORRECTION and not carried and revisable:
            carried = revisable
        self._turn_was_carried = bool(carried)
        carried_fragment, self._carry_is_fragment = self._carry_is_fragment, False
        if carried:
            user_text, history = merge_unanswered_turn(
                carried,
                user_text,
                history,
                revision=intent is InterruptIntent.CORRECTION,
                fragment=carried_fragment and intent is not InterruptIntent.CORRECTION,
            )
        self._active_user_text = user_text
        self._answer_started = False
        self._task_progress["request"] = user_text
        if self._interrupt_reporter is not None:
            self._interrupt_reporter.begin_turn(user_text)
        if await asyncio.to_thread(
            is_stop_requested,
            str(self._org_id or ""),
            self._conversation_id,
            settings=self._app_settings,
        ):
            logger.info(
                "pipecat_voice_chat_stop org_id=%s conversation_id=%s",
                self._org_id,
                self._conversation_id,
            )
            return
        async with self._deliberate_wait():
            await self._await_connection_recovery()
        if await self._lost_ownership():
            return
        # What an earlier connection's work did while the user was away, said
        # once before this answer (voice_connection_recovery).
        recovered = await self._say_recovery_line() if self._recovery_line else None
        cancelled = None
        if self._open_cancel_since is not None:
            # They said "cancel it" and spoke again before it was answered: withdraw and report first, so nothing they say now can approve it.
            cancelled = await self._report_cancelled(self._open_cancel_since)
            await self._speak_narration_now(cancelled, kind=ANSWER)
            if self._speculative_coordinator is not None:
                with contextlib.suppress(Exception):
                    self._speculative_coordinator.cancel()  # Prepared before the draft was withdrawn.
        # Judged on the words being answered: a go-ahead that replaced one they were cut off in is still a go-ahead.
        if says_go_ahead(user_text) and intent is not InterruptIntent.EXPLAIN:
            expected = await self._approval_expectation_for_yes(user_text)
            if expected is _REREAD_APPROVAL:
                return
            if isinstance(expected, str):
                from app.services.approval_expectation import set_expected_approval

                self._approval_ctx_token = set_expected_approval(expected)
                if self._speculative_coordinator is not None:
                    # A run speculated before the go-ahead was bound to this
                    # version could not claim it anyway; run fresh, bound.
                    with contextlib.suppress(Exception):
                        self._speculative_coordinator.cancel()
        intelligence = get_agent_intelligence()
        coordinator = self._speculative_coordinator
        revision_state: asyncio.Task[Any] | None = None
        if coordinator is not None and coordinator.has_pending_run and intent is not InterruptIntent.EXPLAIN:
            # The state a speculative run must still match before adoption,
            # read alongside the prompt build instead of after it.
            revision_state = asyncio.create_task(
                load_revision_task_state(
                    self._app_settings, org_id=self._org_id, conversation_id=self._conversation_id
                )
            )
        turn_inputs = await self.shared_turn_inputs(user_text)
        if recovered or cancelled:
            turn_inputs = dict(turn_inputs)
            why = "The voice connection dropped and reconnected." if recovered else "The user cancelled what you were doing before this."
            told = " ".join(line for line in (recovered, cancelled) if line)
            note = f"{why} At the start of this reply you already told the user: \"{told}\" Do not repeat it."
            base = str(turn_inputs.get("assistant_base_prompt") or "")
            turn_inputs["assistant_base_prompt"] = f"{base}\n\n{note}" if base else note
        if trace is not None:
            trace.note("prompt_ready")
        # Same helper and inputs (final text + merged history) as the
        # speculative run, so an adopted run was produced under the same tier.
        voice_tier, voice_mode = resolve_voice_turn_routing(user_text, history=history)
        if intent is InterruptIntent.EXPLAIN:
            # Explain from what was said: the fast mode answers from the
            # conversation and starts no task, so the paused one is untouched.
            from app.services.conversation_tier import tier_to_execution_mode

            voice_mode = tier_to_execution_mode("light")
            turn_inputs = dict(turn_inputs)
            base = str(turn_inputs.get("assistant_base_prompt") or "")
            note = f"{VOICE_EXPLAIN_INTERRUPTION_NOTE}\n\n{self._active_task_context()}"
            turn_inputs["assistant_base_prompt"] = f"{base}\n\n{note}" if base else note
        # voice_low_usage_route_v1 (default off): local / small / current lane.
        lane: LaneDecision | None = None
        local_answer: str | None = None
        if low_usage_route_enabled(self._app_settings):
            lane = decide_lane(
                user_text,
                history,
                tier=voice_tier,
                has_pending=bool(
                    intent is not None
                    or carried
                    or recovered
                    or cancelled
                    or bare_yes
                    or self._approval_read_back_here()
                ),
            )
            if lane.lane == SMALL:
                lane = gate_small_lane(lane, await self._small_lane_block_reason())
            if lane.lane == LOCAL:
                local_answer = await self._local_lane_answer(user_text, history)
                if local_answer is None:
                    lane = LaneDecision(CURRENT, "gateway_declined")
            if self._turn_usage is not None:
                self._turn_usage.lane = lane.lane
                self._turn_usage.lane_reason = lane.reason
            logger.info(
                "pipecat_voice_low_usage_lane org_id=%s lane=%s reason=%s",
                self._org_id,
                lane.lane,
                lane.reason,
            )
        if trace is not None:
            # Fallback only: the brain's own routing.conversationTier wins.
            trace.set_turn_meta(tier=voice_tier.tier)
        logger.info(
            "pipecat_voice_conversation_tier org_id=%s tier=%s reason=%s mode=%s",
            self._org_id,
            voice_tier.tier,
            voice_tier.reason,
            voice_mode,
        )
        await self._apply_tier_voice(voice_tier.tier)
        # Same guardrails text chat runs before streaming (kill switch, rate
        # limit, budget, moderation, model policy). Moderation is a network
        # round trip, so it runs concurrently with the brain's preparation and
        # nothing is spoken or shown until it passes; a refusal is spoken.
        from app.services.shared_turn_preparation import TurnGuardrailBlocked, guard_spoken_turn

        guard_task: asyncio.Task[None] | None = asyncio.create_task(
            guard_spoken_turn(
                self._app_settings,
                org_id=self._org_id,
                user_text=user_text,
                system_prompt=str(turn_inputs.get("assistant_base_prompt") or ""),
                history=history,
                mode=voice_mode,
            )
        )
        # A barge-in can cancel this turn before the guard is awaited; retrieve
        # its result anyway so a refusal never surfaces as an unhandled task error.
        guard_task.add_done_callback(lambda t: t.cancelled() or t.exception())
        if trace is not None:
            guard_task.add_done_callback(lambda _t: trace.note("guard_done"))

        async def _guard_refused() -> bool:
            nonlocal guard_task
            if guard_task is None:
                return False
            task, guard_task = guard_task, None
            try:
                await task
                self._dispatch_note("guard_passed")
            except TurnGuardrailBlocked as blocked:
                logger.info("pipecat_voice_guardrail_blocked org_id=%s kind=%s", self._org_id, blocked.kind)
                # The refusal is this turn's answer.
                await self._speak_narration(blocked.spoken, kind=ANSWER)
                self._turn_told = True
                await self.push_frame(OutputTransportMessageUrgentFrame(message={
                    "type": "assistant_turn.complete", "turn_id": "", "conversation_id": self._conversation_id,
                    "user_text": asked, "text": blocked.spoken}))
                return True
            return False
        # `normalize_spoken_text` forces sentence-terminal punctuation onto
        # whatever text it is given. Raw LLM deltas arrive as small,
        # sentence-unaware fragments ("I need", " the", " recipient,"), so
        # normalizing each delta independently punctuated *every fragment*
        # ("I.need.the.recipient.,...") — corrupting both the displayed chat
        # text and the TTS input (each fragment was then spoken as its own
        # isolated "sentence", producing the choppy, robotic pacing).
        #
        # Fix: send raw deltas to the client for progressive text display
        # (matches the HTTP-duplex path), and only feed TTS complete,
        # sentence-chunked text via `split_speakable_chunks` + normalize —
        # exactly the pattern `stream_voice_turn_events` already uses.
        text_buffer = ""
        turn_start = time.perf_counter()
        # Phase 2 (conversational-realism): progressive narration during
        # multi-step tool execution. Tracks toolCallId -> toolName from
        # tool-input-available so the matching tool-output-available (which
        # carries no toolName of its own) can still be narrated honestly.
        # Dedupe tool-started narration per tool name so a turn calling the
        # same tool twice doesn't repeat "Let me check X" — real state, said
        # once, not a chatty loop.
        tool_names_by_call_id: dict[str, str] = {}
        narrated_tool_starts: set[str] = set()
        # Round-count audit (2026-09-06): Addendum 3 found consequential_write_
        # shaped turns spend 3.2-3.7s per round in "tool-execution latency
        # between LLM calls" but could only attribute that to "some round", not
        # a specific tool — pipecat_voice_turn_latency only logs at LLM-call
        # boundaries (data-intelligence events), never at tool-call boundaries.
        # This closes that gap: real wall-clock elapsed between this specific
        # tool's tool-input-available and tool-output-available, logged per
        # call so the next probe can name the slow tool instead of the round.
        tool_call_started_at: dict[str, float] = {}
        # Evidence for TTS chunking: answer sentences released while a tool
        # call of this turn was still running (none are held for tools today).
        answer_chunks_while_tool_pending = 0
        # A write's "Done, that went through." waits for the answer, which
        # reports the same outcome; it is said only if no answer comes.
        held_write_result: asyncio.Task[None] | None = None
        held_write_text = ""
        first_delta_at: float | None = None
        first_speakable_chunk_at: float | None = None
        tts_requested_at: float | None = None
        complete_event: AssistantStreamComplete | None = None
        # Phase 6 (conversational-realism): real TTFB metrics for the LLM
        # bridge itself. GravitreCognitiveLLMService never streams tokens
        # through Pipecat's stock LLM adapters, so this stage's TTFB is not
        # measured automatically anywhere else — start/stop it explicitly so
        # GravitreVoiceLatencyObserver (pipeline.py) actually receives a real
        # sample for this processor instead of silence.
        await self.start_ttfb_metrics()
        # Client-facing deltas were pushed raw, so markdown the model emitted
        # reached the browser verbatim (measured 2026-09-08). TTS was already
        # protected because it receives whole sentences; this protects the
        # transcript the user reads.
        client_text_filter = SpokenMarkdownStreamFilter()
        spec_tuning = resolve_voice_speculative_tuning(self._app_settings)
        chunk_tuning = resolve_voice_tts_chunk_tuning(self._app_settings)
        prefix_extra = (
            spec_tuning.prefix_max_extra_words if spec_tuning.prefix_adopt else 0
        )
        # Voice-SLO follow-up (2026-09-05): if a speculative run was started on
        # Deepgram Flux's probable-EOT signal (speculative_prefetch.py) and its
        # text matches this now-confirmed user_text exactly, adopt its
        # buffered/live output instead of calling execute_task_streaming()
        # again — any tokens it already produced before confirmation land
        # here instantly, which is the entire latency win this closes. A
        # mismatch (or no coordinator/run at all) falls back to the exact
        # same fresh call as before — zero regression risk on the default
        # path.
        if is_spoken_repeat(user_text, history):
            # Asked again (often after a reconnect): answer it again in full.
            # The model does not see its earlier answers to this request, and
            # a run speculated on the full history is never adopted.
            history = without_answers_to_repeat(user_text, history)
            logger.info("pipecat_voice_repeated_request org_id=%s", self._org_id)
            if self._speculative_coordinator is not None:
                with contextlib.suppress(Exception):
                    self._speculative_coordinator.cancel()
            spoken_repeat = True
        else:
            spoken_repeat = False
        if intent is InterruptIntent.EXPLAIN and self._speculative_coordinator is not None:
            # A run speculated on the raw words had neither the explain note
            # nor the fast mode; never adopt it for an explanation.
            with contextlib.suppress(Exception):
                self._speculative_coordinator.cancel()
        coordinator = self._speculative_coordinator
        if lane is not None and coordinator is not None and coordinator.has_pending_run:
            pending = coordinator.pending_run
            if lane.lane == LOCAL or getattr(pending, "lane", None) != lane.lane:
                # A run produced for another lane (or any run, when no brain
                # runs at all) is never adopted.
                with contextlib.suppress(Exception):
                    coordinator.cancel()
        revisions_v1 = voice_request_revisions_enabled(self._app_settings)
        confirmed_versions = None
        if coordinator is not None and revision_state is not None and coordinator.has_pending_run:
            # The run may be adopted only if the conversation, principal,
            # prompt, pending task, approval state and context it was produced
            # under are still what this confirmed turn sees.
            confirmed_versions = with_turn_inputs(
                compute_revision_versions(
                    conversation_id=self._conversation_id,
                    task_state=await revision_state,
                    history=history,
                    history_summary=self._durable_summary,
                ),
                org_id=self._org_id,
                user_id=self._user_id,
                agent_id=str((self._agent or {}).get("id") or "") or None,
                turn_inputs=turn_inputs,
            )
        speculative_run = (
            coordinator.adopt(
                user_text,
                prefix_max_extra_words=prefix_extra,
                tier=adoption_tier(voice_tier.tier, lane),
                strict=revisions_v1,
                versions=confirmed_versions,
            )
            if coordinator and intent is not InterruptIntent.EXPLAIN and not spoken_repeat
            else None
        )
        speculative_outcome = "adopted" if speculative_run is not None else "fresh"
        # The brain writes its pre-LLM checkpoints here (execute_task_streaming
        # latency_marks); an adopted speculative run brought its own.
        fresh_brain_marks: dict[str, Any] = {}
        self._turn_brain_marks = [fresh_brain_marks]
        if speculative_run is not None:
            self._turn_brain_marks.append(getattr(speculative_run, "latency_marks", None) or {})
        if trace is not None:
            trace.set_turn_meta(speculative_outcome=speculative_outcome)
            if coordinator is not None:
                trace.set_turn_meta(
                    speculation={
                        **coordinator.stats.snapshot(),
                        "reject_reason": coordinator.last_reject_reason,
                        "revision_delta": coordinator.last_revision_delta,
                        "revisions_v1": revisions_v1,
                    }
                )
        if speculative_run is not None:
            logger.info(
                "pipecat_voice_speculative_generation_adopted org_id=%s chars=%s prefix_adopt=%s",
                self._org_id,
                len(user_text),
                prefix_extra > 0,
            )

        def _current_stream():
            return intelligence.execute_task_streaming(
                settings=self._app_settings,
                org_id=self._org_id,
                user_id=self._user_id,
                environment_name=self._environment_name,
                query=user_text,
                agent_id=str((self._agent or {}).get("id") or "") or None,
                conversation_history=history or None,
                history_summary=self._durable_summary,
                conversation_id=self._conversation_id,
                spoken_mode=True,
                mode=voice_mode,
                latency_marks=fresh_brain_marks,
                **turn_inputs,
            )

        def _small_stream():
            # Same brain, fast mode on the small model, last two exchanges.
            return intelligence.execute_task_streaming(
                settings=self._app_settings,
                org_id=self._org_id,
                user_id=self._user_id,
                environment_name=self._environment_name,
                query=user_text,
                agent_id=str((self._agent or {}).get("id") or "") or None,
                conversation_history=compact_history(history) or None,
                history_summary=None,
                conversation_id=self._conversation_id,
                spoken_mode=True,
                latency_marks=fresh_brain_marks,
                **brain_overrides(lane),
                **turn_inputs,
            )

        def _note_lane_fallback(_reason: str) -> None:
            if self._turn_usage is not None:
                self._turn_usage.lane_fallbacks += 1

        def _fresh_stream():
            if lane is not None and lane.lane == SMALL:
                return small_lane_events(_small_stream, _current_stream, on_fallback=_note_lane_fallback)
            return _current_stream()

        if speculative_run is not None and self._turn_usage is not None:
            self._adopted_usage = speculative_run.usage
        if local_answer is not None:
            events_source = local_reply_events(local_answer)
        elif speculative_run is not None:
            adopted_run = speculative_run
            self._adopted_run = adopted_run
            if self._turn_work is not None:
                self._turn_work.link(adopted_run.cancellation)

            async def _adopted_events():
                # Adopted now (raises if the run was blocked, before any of its
                # output is used). The durable writes it deferred replay in the
                # background, in order, instead of holding back its first
                # buffered words; the turn ends only once they have landed.
                replay = adopted_run.start_commit()
                if replay is not None and coordinator is not None:
                    replay.add_done_callback(
                        lambda t: t.cancelled()
                        or t.exception() is not None
                        or coordinator.note_replayed(t.result())
                    )
                async for adopted_event in adopted_run.events():
                    yield adopted_event
                if replay is not None:
                    # A cut-off turn leaves the replay running on its own.
                    await asyncio.shield(replay)

            events_source = adopt_or_fresh(_adopted_events(), _fresh_stream)
        else:
            events_source = _fresh_stream()
        # Dead-air guard: while one slow tool call keeps the stream silent, say
        # (honestly) that it is still running instead of leaving the line quiet.
        notice_interval_s = slow_tool_notice_seconds(self._app_settings)
        slow_tool_notices = SlowToolNotices(notice_interval_s)
        events_source = with_silence_ticks(
            events_source,
            interval_s=notice_interval_s,
            cancelled=self._turn_work.waiter() if self._turn_work is not None else None,
        )
        # Medium and deep turns run the pipeline before their first token: if
        # nothing has been said shortly after the turn is confirmed, acknowledge
        # it. Light turns and backing off ("never mind") are answered at once.
        if should_acknowledge_turn(voice_tier) and local_answer is None:
            events_source = with_ack_deadline(
                events_source,
                delay_s=deep_ack_seconds(self._app_settings),
                started_at=self._turn_confirmed_mono,
            )
        last_stop_poll = time.perf_counter()
        # Set when the turn is stopped mid-stream: nothing left over is said.
        turn_stopped = False
        # A governed Goal result held by answer-first (voice_goal_readback):
        # said just before the answer instead of being dropped by it.
        governed_line: str | None = None
        # The Goal read's own words, when the text that follows is exactly them: said once, and not a claim to hold back.
        said_from_record: str | None = None
        goal_line_said: str | None = None  # Said ahead of the rest of the answer; the same read later in the turn adds nothing.
        # voice_goal_claim_gate_v1: answer text goes out a sentence at a time and
        # an unsupported affirmative Goal claim is dropped from every channel.
        claim_gate = (
            GoalClaimGate() if bool(getattr(self._app_settings, "voice_goal_claim_gate_v1", False)) else None
        )
        self._start_answer_first()

        def _tool_call_running(call_id: str) -> Callable[[], bool] | None:
            # A "let me check X" line is only worth saying while X runs.
            return (lambda: call_id in tool_call_started_at) if call_id else None

        def _tool_running(name: str) -> Callable[[], bool]:
            return lambda: any(tool_names_by_call_id.get(cid) == name for cid in tool_call_started_at)

        async for event in events_source:
            if guard_task is not None and await _guard_refused():
                aclose = getattr(events_source, "aclose", None)
                if aclose is not None:
                    with contextlib.suppress(Exception):
                        await aclose()
                await self.stop_ttfb_metrics()
                return
            # A Redis GET per stream event, run on the event loop, stalled the
            # audio pacing of every live session. Check off-loop, at most every
            # STOP_POLL_INTERVAL_S (barge-in also cancels this task directly).
            now = time.perf_counter()
            if event is TURN_CANCELLED or (self._turn_work is not None and self._turn_work.cancelled):
                # Cancelled in-process (barge-in, "cancel it" while thinking):
                # no store read needed, so checked on every event.
                logger.info(
                    "pipecat_voice_turn_work_cancelled org_id=%s reason=%s",
                    self._org_id,
                    self._turn_work.reason,
                )
                turn_stopped = True
                break
            poll_stop = now - last_stop_poll >= STOP_POLL_INTERVAL_S
            if poll_stop:
                last_stop_poll = now
            if poll_stop and await asyncio.to_thread(
                is_stop_requested,
                str(self._org_id or ""),
                self._conversation_id,
                settings=self._app_settings,
            ):
                logger.info(
                    "pipecat_voice_chat_stop_mid_stream org_id=%s conversation_id=%s",
                    self._org_id,
                    self._conversation_id,
                )
                turn_stopped = True
                break
            if hold_starts is not None and (
                event is ACK_DUE
                or (isinstance(event, AssistantStreamEvent) and event.sse_type in _OUTPUT_EVENT_TYPES)
            ):
                # voice_incomplete_turn_hold_v1: the committed final was cut off
                # mid-thought ("I want to check"). Before anything of it is
                # said, give the user a short window to go on.
                starts, hold_starts = hold_starts, None
                if await self._user_resumed_within(starts, hold_s):
                    raise _TurnYieldedToUser(user_text)
            if event is ACK_DUE:
                # The guard was settled at the top of this loop, so a refused
                # turn never gets here. Only when nothing was said yet.
                if (
                    first_delta_at is None
                    and not self._turn_spoke
                    and not (self._answer_first is not None and self._answer_first.has_pending())
                ):
                    ack = pick_deep_acknowledgement(self._last_ack, message=user_text)
                    if ack:
                        self._last_ack = ack
                        logger.info("pipecat_voice_deep_ack org_id=%s", self._org_id)
                        await self._speak_narration(ack, kind=FILLER)
                continue
            if event is SILENCE_TICK:
                due = slow_tool_notices.due(
                    tool_call_started_at,
                    tool_names_by_call_id,
                    now=time.perf_counter(),
                    skip=skip_spoken_tool_progress,
                )
                if due is not None:
                    tool_name, is_repeat = due
                    logger.info(
                        "pipecat_voice_slow_tool_notice org_id=%s tool=%s repeat=%s",
                        self._org_id,
                        tool_name,
                        is_repeat,
                    )
                    await self._flush_client_text(client_text_filter)
                    await self._narrate_work(
                        narrate_tool_still_running(tool_name, repeat=is_repeat),
                        _tool_running(tool_name),
                    )
                continue
            if isinstance(event, AssistantStreamComplete):
                complete_event = event
                continue
            if not isinstance(event, AssistantStreamEvent):
                continue
            if event.sse_type == "data-intelligence":
                # Voice latency instrumentation (2026-09-04): the Pipecat bridge
                # previously discarded this event entirely, so the routing/
                # reasoning latency breakdown that unified-turn already
                # computes was never visible for voice turns. Log-only —
                # never sent to the client, zero behavior change.
                payload = event.payload if isinstance(event.payload, dict) else {}
                data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
                if isinstance(data, dict) and trace is not None:
                    trace.attach_intelligence(data)
                if isinstance(data, dict):
                    routing = data.get("routing") if isinstance(data.get("routing"), dict) else {}
                    if "conversationalAdaptation" in routing:
                        await self._apply_tier_voice(voice_tier.tier, routing.get("conversationalAdaptation"))
                    logger.info(
                        "pipecat_voice_turn_latency org_id=%s pre_llm_ms=%s conversation_tier=%s "
                        "reasoning_depth=%s routing_tier=%s effective_mode=%s model_ttft_ms=%s "
                        "pre_model_ms=%s wall_to_first_token_ms=%s cached_prompt_tokens=%s "
                        "cognitive_stage_ms=%s",
                        self._org_id,
                        int((time.perf_counter() - turn_start) * 1000),
                        routing.get("conversationTier") or voice_tier.tier,
                        routing.get("reasoningDepth"),
                        data.get("routingTier"),
                        data.get("effectiveMode"),
                        routing.get("modelTtftMs"),
                        routing.get("preModelMs"),
                        routing.get("wallToFirstTokenMs"),
                        routing.get("cachedPromptTokens"),
                        routing.get("cognitiveStageMs"),
                    )
                continue
            if event.sse_type == "tool-input-available":
                payload = event.payload if isinstance(event.payload, dict) else {}
                call_id = str(payload.get("toolCallId") or "")
                tool_name = str(payload.get("toolName") or "")
                if call_id and tool_name:
                    tool_names_by_call_id[call_id] = tool_name
                    tool_call_started_at[call_id] = time.perf_counter()
                    self._task_progress.setdefault("running", {})[call_id] = tool_name
                if tool_name and tool_name not in narrated_tool_starts and not event.is_the_answer:
                    narrated_tool_starts.add(tool_name)
                    if not skip_spoken_tool_progress(tool_name):
                        await self._flush_client_text(client_text_filter)
                        await self._narrate_work(narrate_tool_started(tool_name), _tool_call_running(call_id))
                continue
            if event.sse_type == "tool-output-available":
                payload = event.payload if isinstance(event.payload, dict) else {}
                call_id = str(payload.get("toolCallId") or "")
                tool_name = tool_names_by_call_id.get(call_id, "")
                started_at = tool_call_started_at.pop(call_id, None)
                if tool_name and started_at is not None:
                    logger.info(
                        "pipecat_voice_tool_latency org_id=%s tool=%s elapsed_ms=%s since_turn_start_ms=%s",
                        self._org_id,
                        tool_name,
                        int((time.perf_counter() - started_at) * 1000),
                        int((time.perf_counter() - turn_start) * 1000),
                    )
                if is_goal_progress_tool(tool_name):
                    # Governed Goal read: speak its states apart, and only a
                    # read bound to this conversation (voice_goal_readback).
                    narration = render_goal_progress(payload.get("output"), conversation_id=self._conversation_id)
                else:
                    narration = narrate_tool_completed(tool_name, payload.get("output"))
                self._note_tool_result(call_id, tool_name, narration, payload.get("output"))
                if event.is_the_answer and narration and is_goal_progress_tool(tool_name):
                    said_from_record = goal_line_said = narration
                    continue
                if narration and narration == goal_line_said:
                    continue
                if narration and not skip_spoken_tool_progress(tool_name):
                    await self._flush_client_text(client_text_filter)
                    if self._answer_first is None and _reports_write_outcome(tool_name, payload.get("output")):
                        if held_write_result is not None:
                            held_write_result.cancel()
                        held_write_text = narration
                        held_write_result = asyncio.ensure_future(
                            self._speak_unless_answered(narration, WRITE_RESULT_LINE_HOLD_S)
                        )
                    elif self._answer_first is not None and is_goal_progress_tool(tool_name):
                        if self._answer_started:
                            # The answer has begun: say what is buffered, then
                            # the governed line, now; never dropped.
                            pending_answer = self._sanitize_for_tts(text_buffer)
                            text_buffer = ""
                            if pending_answer:
                                await self._push_spoken_text(pending_answer)
                            self._answer_first.mark_answer_ready()
                            await self._speak_governed_now(narration)
                        else:
                            # Held for the usual grace; a cut or stop drops it
                            # unsaid, an answer that begins says it first.
                            governed_line = narration
                            self._governed_held = narration
                            self._answer_first.enqueue(narration, PROGRESS, hold_s=RESULT_LINE_GRACE_S)
                    elif self._answer_first is not None:
                        # A result line waits briefly: the answer usually
                        # follows, and then the line is not needed. A write's
                        # outcome waits as long as it does without the flag,
                        # since the answer reports that outcome itself.
                        hold_s = (
                            WRITE_RESULT_LINE_HOLD_S
                            if _reports_write_outcome(tool_name, payload.get("output"))
                            else RESULT_LINE_GRACE_S
                        )
                        self._answer_first.enqueue(narration, PROGRESS, hold_s=hold_s)
                    elif is_goal_progress_tool(tool_name) and self._reply_paused_by_aside():
                        await self._speak_governed_now(narration)
                    else:
                        await self._speak_narration(narration)
                continue
            if event.sse_type != "text-delta":
                continue
            if first_delta_at is None:
                first_delta_at = time.perf_counter()
                if trace is not None:
                    trace.note("first_token", first_delta_at)
                await self.stop_ttfb_metrics()
                logger.info(
                    "pipecat_voice_turn_latency org_id=%s first_text_delta_ms=%s",
                    self._org_id,
                    int((first_delta_at - turn_start) * 1000),
                )
            payload = event.payload if isinstance(event.payload, dict) else {}
            delta = str(payload.get("delta") or payload.get("textDelta") or "")
            if not delta:
                continue
            from_record = said_from_record is not None and said_from_record.startswith(delta)
            if from_record:
                said_from_record = said_from_record[len(delta):]
            elif claim_gate is not None:
                # Before the transcript, speech and the aside's running answer see it.
                delta = claim_gate.feed(delta)
                if not delta:
                    continue
            answer_so_far = str(self._task_progress.get("answer") or "")
            if len(answer_so_far) < _ASIDE_ANSWER_CHARS:
                self._task_progress["answer"] = (answer_so_far + delta)[:_ASIDE_ANSWER_CHARS]
            client_delta = client_text_filter.feed(delta)
            if client_delta and governed_line is not None and self._answer_first is not None:
                # The current-turn Goal read is said before the answer that follows it,
                # in the transcript and in speech, and never dropped with held lines.
                if self._answer_first.withdraw(governed_line):
                    await self._speak_governed_now(governed_line)
                governed_line = None
            if client_delta:
                await self.push_frame(
                    OutputTransportMessageUrgentFrame(
                        message={"type": "assistant_text", "delta": client_delta, "kind": ANSWER}
                    )
                )
            text_buffer += delta
            chunks, text_buffer = split_speakable_chunks(
                text_buffer,
                min_chars=chunk_tuning.min_chars,
                aggressive=chunk_tuning.v2_enabled,
            )
            for chunk in chunks:
                spoken = self._sanitize_for_tts(chunk)
                if spoken:
                    self._answer_started = True
                    if held_write_result is not None:
                        # The answer reports the outcome itself.
                        held_write_result.cancel()
                        held_write_result = None
                    if first_speakable_chunk_at is None:
                        first_speakable_chunk_at = time.perf_counter()
                        if trace is not None:
                            trace.note("first_speakable", first_speakable_chunk_at)
                    if tool_call_started_at:
                        answer_chunks_while_tool_pending += 1
                    if self._answer_first is not None:
                        # Held acknowledgement / tool lines are not said now.
                        self._answer_first.mark_answer_ready()
                    await self._push_spoken_text(spoken)
                    if tts_requested_at is None:
                        tts_requested_at = time.perf_counter()
        if trace is not None:
            trace.add_extra("answer_chunks_while_tool_pending", answer_chunks_while_tool_pending)
            trace.add_extra("tool_calls", len(tool_names_by_call_id))
        # A stream that produced no events (or was stopped) still settles the guard.
        if guard_task is not None and await _guard_refused():
            await self.stop_ttfb_metrics()
            return
        if claim_gate is not None:
            if turn_stopped:
                claim_gate.discard()
            else:
                # The open last sentence: released (or dropped) now; the tail
                # flush below speaks it.
                rest = claim_gate.flush()
                if rest.strip():
                    answer_so_far = str(self._task_progress.get("answer") or "")
                    if len(answer_so_far) < _ASIDE_ANSWER_CHARS:
                        self._task_progress["answer"] = (answer_so_far + rest)[:_ASIDE_ANSWER_CHARS]
                    if governed_line is not None and self._answer_first is not None:
                        if self._answer_first.withdraw(governed_line):
                            await self._speak_governed_now(governed_line)
                        governed_line = None
                    client_rest = client_text_filter.feed(rest)
                    if client_rest:
                        await self.push_frame(
                            OutputTransportMessageUrgentFrame(
                                message={"type": "assistant_text", "delta": client_rest, "kind": ANSWER}
                            )
                        )
                    text_buffer += rest
        if held_write_result is not None and not held_write_result.done():
            held_write_result.cancel()
            if not turn_stopped and not self._answer_started and not self._sanitize_for_tts(text_buffer):
                # The turn ends with no answer text: the result line is the answer.
                await self._speak_narration(held_write_text)
        held_write_result = None
        if turn_stopped:
            # A stopped turn says nothing more: no buffered tail, no held lines.
            text_buffer = ""
            if self._answer_first is not None:
                self._answer_first.discard()
        else:
            # A construct the model never closed (e.g. a stray "*") is still held in
            # the filter; emit it so the transcript is not truncated.
            await self._flush_client_text(client_text_filter)
        # Flush any trailing clause that never hit a sentence boundary (e.g.
        # a short answer with no terminal punctuation) so the tail of the
        # reply is not silently dropped from speech.
        tail = self._sanitize_for_tts(text_buffer)
        if tail:
            self._answer_started = True
            if first_speakable_chunk_at is None:
                first_speakable_chunk_at = time.perf_counter()
                if trace is not None:
                    trace.note("first_speakable", first_speakable_chunk_at)
            if self._answer_first is not None:
                if governed_line is not None and self._answer_first.withdraw(governed_line):
                    await self._speak_governed_now(governed_line)
                governed_line = None
                self._answer_first.mark_answer_ready()
            await self._push_spoken_text(tail)
            if tts_requested_at is None:
                tts_requested_at = time.perf_counter()
        if self._answer_first is not None:
            # Lines still held when the brain is done (a turn with no answer
            # text): say the ones still true, now.
            await self._answer_first.finish_turn()
            if trace is not None:
                trace.add_extra("answer_first", self._answer_first.stats.as_dict())

        def _ms(at: float | None) -> int | None:
            return int((at - turn_start) * 1000) if at is not None else None

        speculation_snapshot: dict[str, Any] | None = None
        if coordinator is not None:
            speculation_snapshot = {
                **coordinator.stats.snapshot(),
                "reject_reason": coordinator.last_reject_reason,
                "revision_delta": coordinator.last_revision_delta,
                "revisions_v1": revisions_v1,
            }
            if trace is not None:
                # End-of-turn counters (deferred writes replayed by now).
                trace.set_turn_meta(speculation=speculation_snapshot)
        # Audit inserts block; the reply is still being spoken, so they run in
        # a worker thread instead of pausing its audio.
        await asyncio.to_thread(
            record_voice_llm_stage_sample,
            self._app_settings,
            org_id=self._org_id,
            user_id=self._user_id,
            conversation_id=self._conversation_id,
            llm_first_token_ms=_ms(first_delta_at),
            llm_first_speakable_chunk_ms=_ms(first_speakable_chunk_at),
            tts_requested_ms=_ms(tts_requested_at),
            speculative_outcome=speculative_outcome,
            speculative_v2=spec_tuning.v2_enabled,
            tts_chunk_v2=chunk_tuning.v2_enabled,
            speculation=speculation_snapshot,
        )
        if complete_event is not None and trace is not None:
            trace.set_turn_meta(turn_id=str(getattr(complete_event, "message_id", None) or "") or None)
        if complete_event is not None:
            self._note_turn_approval(complete_event)
            durable_assistant_text = str(getattr(complete_event, "full_content", None) or "").strip()
            if claim_gate is not None and claim_gate.dropped:
                # A dropped claim is not stored or replayed as history either.
                durable_assistant_text = claim_gate.scrub(durable_assistant_text).strip()
            if durable_assistant_text:
                preassigned_assistant_id = str(getattr(complete_event, "message_id", None) or "") or None
                # An aside still speaking is heard before this result: its rows
                # (and this request's, ahead of them) are stored first.
                await self._await_aside()
                if self._interrupt_reporter is not None:
                    # The previous barge-in's rewrite lands before this turn's
                    # rows, so stored rows stay in order.
                    await self._interrupt_reporter.flush_bookkeeping()
                    self._interrupt_reporter.mark_turn_persisted(
                        conversation_id=self._conversation_id,
                        assistant_message_id=preassigned_assistant_id,
                    )
                persisted_id, assistant_id = await asyncio.to_thread(
                    self._persist_completed_voice_turn,
                    user_text=user_text,
                    assistant_text=durable_assistant_text,
                    complete_event=complete_event,
                    user_row_stored=self._turn_request_stored,
                )
                if persisted_id:
                    self._conversation_id = persisted_id
                    from app.services.shared_turn_preparation import persist_turn_summary

                    summary_event = complete_event
                    if claim_gate is not None and getattr(complete_event, "summary", None):
                        # The gate only sees streamed answer text. The brain's
                        # own summary is stored and recalled as later context,
                        # so a Goal claim in it is withheld the same way; a
                        # summary that was nothing else is not stored.
                        summary_event = SimpleNamespace(
                            summary_updated=getattr(complete_event, "summary_updated", False),
                            summary=without_goal_claims(str(complete_event.summary)),
                        )
                    await asyncio.to_thread(
                        persist_turn_summary,
                        self._app_settings,
                        conversation_id=persisted_id,
                        org_id=self._org_id,
                        user_id=self._user_id,
                        complete=summary_event,
                    )
                    if self._interrupt_reporter is not None:
                        self._interrupt_reporter.mark_turn_persisted(
                            conversation_id=persisted_id,
                            assistant_message_id=assistant_id,
                        )
            session = self._voice_session()
            if session is not None and not turn_stopped and self._reply_id is not None:
                session.remember_completed_reply(self._reply_id, self._sanitize_for_tts(durable_assistant_text))
            # The websocket stays open across many spoken turns. The browser therefore
            # cannot use socket close as a turn boundary. Emit an explicit completion
            # marker after the final assistant text has been flushed so the live UI can
            # commit this turn immediately without requiring the Talk orb to unmount.
            self._turn_told = True
            await self.push_frame(
                OutputTransportMessageUrgentFrame(
                    message={
                        "type": "assistant_turn.complete",
                        "reply_id": self._reply_id,
                        "connection_token": session.connection_token if session is not None else None,
                        "turn_id": str(getattr(complete_event, "message_id", None) or ""),
                        # Which question this answers: another one can arrive while it's being answered.
                        "user_text": asked,
                        "conversation_id": self._conversation_id,
                        # Client text deltas remain the primary transcript because they
                        # include real narration; full_content is only a fallback when
                        # no delta survived to the browser.
                        "text": (
                            claim_gate.scrub(str(getattr(complete_event, "full_content", None) or ""))
                            if claim_gate is not None
                            else str(getattr(complete_event, "full_content", None) or "")
                        ),
                    }
                )
            )

            from app.services.pipecat_voice.voice_latency_metrics import record_voice_slo_metric
            from app.services.voice_slo import METRIC_B_ID, operator_task_for_metric_b

            completion_ms = int((time.perf_counter() - turn_start) * 1000)
            if operator_task_for_metric_b(
                loop_stage_spoken=bool(complete_event.pending_task),
                tool_results=complete_event.tool_results,
            ):
                await asyncio.to_thread(
                    record_voice_slo_metric,
                    self._app_settings,
                    metric=METRIC_B_ID,
                    org_id=self._org_id,
                    user_id=self._user_id,
                    conversation_id=self._conversation_id,
                    ms=completion_ms,
                    source="pipecat_composed_final",
                    operator_task=True,
                    composed=True,
                )

    def _load_durable_conversation_context(self) -> tuple[list[dict[str, Any]], str | None]:
        """Load the owned durable conversation before the first voice turn.

        This is intentionally read-only and best-effort. A missing/invalid
        conversation must never make Talk unavailable.
        """
        if not self._conversation_id:
            return [], None
        try:
            from app.services.conversation_context_service import load_conversation_summary
            from app.workflows.repository import get_supabase_client

            client = get_supabase_client(self._app_settings)
            owned = (
                client.table("conversations")
                .select("id,last_summary")
                .eq("id", self._conversation_id)
                .eq("org_id", self._org_id)
                .eq("user_id", self._user_id)
                .limit(1)
                .execute()
            )
            if not getattr(owned, "data", None):
                return [], None
            summary = load_conversation_summary(
                client,
                conversation_id=self._conversation_id,
                org_id=self._org_id,
                user_id=self._user_id,
            )
            response = (
                client.table("conversation_messages")
                .select("role,content,created_at")
                .eq("conversation_id", self._conversation_id)
                .order("created_at", desc=True)
                .limit(48)
                .execute()
            )
            rows = list(getattr(response, "data", None) or [])
            rows.reverse()
            self._durable_owned = True
            if rows:
                self._durable_watermark = str(rows[-1].get("created_at") or "") or None
            history = [
                {"role": str(row.get("role") or ""), "content": str(row.get("content") or "")}
                for row in rows
                if str(row.get("role") or "") in {"user", "assistant"}
                and str(row.get("content") or "").strip()
            ]
            return history, summary
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "pipecat_durable_history_load_failed org_id=%s conversation_id=%s error=%s",
                self._org_id,
                self._conversation_id,
                str(exc),
            )
            return [], None

    @staticmethod
    def _drop_trailing_unanswered_user_turns(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Strip user messages at the end of the pre-socket seed that never got a reply.

        The seed is background. A question typed before Talk opened whose
        answer never landed (a failed or abandoned text turn) is not a pending
        request: left at the tail it sits right before the first thing the user
        says in voice, and the brain answered it instead -- CRM numbers spoken
        on open, or a connector call nobody asked for in this session.
        """
        trimmed = [dict(message) for message in history or []]
        dropped = 0
        while trimmed and str(trimmed[-1].get("role") or "") == "user":
            trimmed.pop()
            dropped += 1
        if dropped:
            logger.info("pipecat_durable_unanswered_user_turns_dropped count=%s", dropped)
        return trimmed

    @staticmethod
    def _merge_durable_and_socket_history(
        durable: list[dict[str, Any]], socket_history: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Durable history (seed + rows persisted since), then unpersisted socket turns."""
        from app.services.pipecat_voice.llm_context_utils import merge_durable_and_socket_history

        return merge_durable_and_socket_history(durable, socket_history)

    async def _prepare_conversation(self, user_text: str) -> None:
        if not self._conversation_id or not self._user_id:
            return
        from app.services.shared_turn_preparation import prepare_turn_conversation

        ensure_row = self._conversation_prepared != self._conversation_id
        try:
            prepared = await prepare_turn_conversation(
                self._app_settings,
                org_id=self._org_id,
                user_id=self._user_id,
                conversation_id=self._conversation_id,
                user_text=user_text,
                ensure_row=ensure_row,
            )
        except Exception as exc:  # noqa: BLE001 - never make Talk unavailable
            logger.warning("pipecat_conversation_prepare_failed error=%s", exc)
            return
        if prepared:
            if ensure_row and prepared == self._conversation_id:
                self._durable_owned = True
            self._conversation_id = prepared
            self._conversation_prepared = prepared

    def _persist_completed_voice_turn(
        self,
        *,
        user_text: str,
        assistant_text: str,
        complete_event: AssistantStreamComplete,
        user_row_stored: bool = False,
        earlier_user_text: str | None = None,
    ) -> tuple[str | None, str | None]:
        """Persist a completed voice turn through the same durable store as text."""
        if not assistant_text.strip():
            return None, None
        try:
            from app.services.shared_turn_preparation import persist_completed_turn

            persisted_id, assistant_id = persist_completed_turn(
                self._app_settings,
                org_id=self._org_id,
                user_id=self._user_id,
                conversation_id=self._conversation_id,
                user_text=user_text,
                assistant_text=assistant_text,
                complete=complete_event,
                user_row_stored=user_row_stored,
                earlier_user_text=earlier_user_text,
            )
            return persisted_id, assistant_id
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "pipecat_voice_turn_persist_failed org_id=%s conversation_id=%s error=%s",
                self._org_id,
                self._conversation_id,
                str(exc),
            )
            return None, None

    async def _flush_client_text(self, filt: SpokenMarkdownStreamFilter) -> None:
        """Release withheld transcript text before another writer emits.

        Narration pushes its own ``assistant_text`` frame, so anything the filter
        is still holding must go out first or the transcript would show the two
        out of order.
        """
        pending = filt.flush()
        if pending:
            await self.push_frame(
                OutputTransportMessageUrgentFrame(
                    message={"type": "assistant_text", "delta": pending, "kind": ANSWER}
                )
            )

    def _start_answer_first(self) -> None:
        """voice_answer_first_v1: hold this turn's filler / progress lines (voice_answer_first.py)."""
        if not bool(getattr(self._app_settings, "voice_answer_first_v1", False)):
            return
        scheduler = AnswerFirstSpeech(speak=self._speak_scheduled_line, playout=self._playout_clock)
        self._answer_first = scheduler
        self._answer_first_task = asyncio.ensure_future(scheduler.run())

    async def _speak_scheduled_line(self, text: str, kind: str = PROGRESS) -> None:
        """A line the answer-first scheduler releases; the held governed Goal read keeps its own path."""
        if text and text == self._governed_held:
            self._governed_held = None
            await self._speak_governed_now(text)
            return
        await self._speak_narration_now(text, kind)

    def _reply_paused_by_aside(self) -> bool:
        """An explain aside is speaking over this turn's reply, or paused it (muted for the aside only).

        False whenever no aside ran, so with the aside flag off the governed
        read keeps its ordinary progress path and label.
        """
        task = self._aside_task
        if task is not None and not task.done():
            return True
        session = self._voice_session()
        aside_only = getattr(session, "reply_muted_for_aside_only", None)
        return bool(self._reply_id is not None and callable(aside_only) and aside_only(self._reply_id))

    async def _speak_governed_now(self, text: str) -> None:
        """Say a governed Goal read (voice_goal_readback) as part of the answer.

        Like the task's result, it is not lost to a reply an explain aside
        paused: speech resumes for it once the aside has been heard, unless the
        user silenced the answer or moved on (then it is only shown).
        """
        self._governed_held = None
        if text and self._speech_muted():
            await self._resume_speech_for_result()
        await self._speak_narration_now(text, ANSWER)

    async def _stop_answer_first(self) -> None:
        task, self._answer_first_task = self._answer_first_task, None
        self._answer_first = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def _narrate_work(self, text: str, still_relevant: Callable[[], bool] | None) -> None:
        """A tool line that is only true while the work runs ("Let me check X").

        With voice_answer_first_v1 it is held with that condition (see
        voice_answer_first.py); otherwise spoken now, as before.
        """
        if self._answer_first is not None and text:
            self._answer_first.enqueue(text, PROGRESS, still_relevant)
            return
        await self._speak_narration(text)

    async def _speak_unless_answered(self, text: str, hold_s: float) -> None:
        """Say a held result line once ``hold_s`` passes with no answer text."""
        await asyncio.sleep(hold_s)
        if not self._answer_started:
            await self._speak_narration(text)

    async def _speak_narration(self, text: str, kind: str = PROGRESS) -> None:
        """Speak a filler / progress / refusal line, or hold it (voice_answer_first_v1).

        With answer-first on, a non-answer line said during a turn is held and
        released just before the queued audio runs out; answer text drops it.
        A spoken refusal (``answer``) is never held.
        """
        scheduler = self._answer_first
        if scheduler is not None and text:
            if kind == ANSWER:
                scheduler.mark_answer_ready()
            else:
                scheduler.enqueue(text, kind)
                return
        await self._speak_narration_now(text, kind)

    async def _speak_narration_now(self, text: str, kind: str = PROGRESS) -> None:
        """Phase 2 (conversational-realism): speak one real milestone sentence.

        Goes through the same security gate + normalization as every other
        piece of spoken output (``_sanitize_for_tts``), and through the same
        text-delta transport frame so the live transcript shows exactly what
        was said — narration is not a side channel, it is real turn content.

        ``kind`` labels the segment: ``progress`` for tool narration (the
        default), ``filler`` for an acknowledgement, ``answer`` for a spoken
        refusal. Latency metrics and the heard-text history read the label.
        """
        if not text:
            return
        await self.push_frame(
            OutputTransportMessageUrgentFrame(
                message={"type": "assistant_text", "delta": text + " ", "kind": kind}
            )
        )
        spoken = self._sanitize_for_tts(text)
        if spoken:
            self._turn_spoke = True
            self._note_bot_speech(spoken)
            await self._push_narration_speech(spoken)

    async def _push_narration_speech(self, spoken: str) -> None:
        """Speak a narration sentence now, not when the next text arrives.

        The TTS service's sentence aggregator only releases a sentence once it
        sees the first character of the next one, so a milestone pushed while
        the brain works was held until the answer's first token and spoken with
        it. A narration is a complete sentence: hand it to the TTS as one,
        unless answer text is already waiting in the aggregator (then the old
        path keeps the order). The LLMTextFrame still goes downstream for the
        interrupt reporter's draft, marked not for TTS and not for the context
        (the TTS's own spoken-text frames carry it there, as before).
        """
        if self._speech_muted() or self._superseded():
            return
        if self._tts_text_pending:
            await self._push_spoken_text(spoken)
            return
        if self._turn_trace is not None:
            self._turn_trace.note("tts_requested")
        draft = LLMTextFrame(spoken + " ")
        draft.skip_tts = True
        draft.append_to_context = False
        await self.push_frame(draft)
        # Trailing space as for every other pushed segment (see _push_spoken_text).
        await self.push_frame(AggregatedTextFrame(spoken + " ", AggregationType.SENTENCE))

    async def _push_spoken_text(self, spoken: str) -> None:
        """Push one already-sanitized, already-stripped clause of spoken text.

        Regression fix (2026-09-06, live user report: "voice reverted to
        sounding robotic"): `_sanitize_for_tts` (via `strip_and_validate_delivery_tags`,
        which unconditionally `.strip()`s) always returns text with NO leading
        or trailing whitespace. Every call site here (narration sentences,
        main-answer speakable chunks, the trailing-clause flush) calls
        `_push_llm_text` independently, each producing its own `LLMTextFrame`.
        Pipecat's `SimpleTextAggregator` (the TTS service's own text
        aggregator) concatenates the raw characters of every incoming
        `TextFrame` into one running buffer with **no separator inserted
        between frames** — confirmed live via Railway logs: a
        `consequential_write_shaped` turn's actual ElevenLabs "Generating TTS"
        payload read
        "...knowledge base.Found 3.I can't send that email from the
        information provided.I don't have Sarah's email address..." — every
        sentence/narration boundary glued to the next with zero whitespace.
        This reads as garbled/run-on text to ElevenLabs Flash v2.5, producing
        exactly the "robotic"/unnatural cadence reported live, on any turn
        that narrates a tool call (this bug does not reach `simple_conversational`
        turns with no tool narration, which is why some voice turns still
        sounded fine while others did not).

        Fix: append exactly one trailing space to every independently-pushed
        spoken segment, so two adjacent frames are never glued together at a
        sentence/clause boundary. `strip_and_validate_delivery_tags` already
        collapses any 2+ run of whitespace to one within a single chunk, so
        this can never produce a double space; the next chunk's own leading
        strip means no chunk ever contributes a space of its own.
        """
        if self._superseded():
            return
        if self._speech_muted() and not (self._answer_started and await self._resume_speech_for_result()):
            # "Stop talking": the text already went to the client; nothing more is spoken.
            return
        if self._turn_trace is not None:
            self._turn_trace.note("tts_requested")
        self._tts_text_pending = True
        self._turn_spoke = True
        if self._answer_started:
            self._answer_spoken = True
        self._note_bot_speech(spoken)
        await self._push_llm_text(spoken + " ")

    def _voice_session(self) -> Any:
        return getattr(self._interrupt_reporter, "_voice_session", None)

    def _interrupt_intents_enabled(self) -> bool:
        return bool(getattr(self._app_settings, "voice_interrupt_intents_v1", False))

    def _user_turn_starts(self) -> int:
        session = self._voice_session()
        try:
            return int(getattr(session, "user_turn_starts", 0) or 0)
        except (TypeError, ValueError):
            return 0

    @contextlib.asynccontextmanager
    async def _deliberate_wait(self) -> AsyncIterator[None]:
        """A wait on purpose before the brain does not count as silence owed
        an acknowledgement: it moves the turn's confirmed time later."""
        began = time.monotonic()
        try:
            yield
        finally:
            if self._turn_confirmed_mono is not None:
                self._turn_confirmed_mono += time.monotonic() - began

    async def _hold_bare_confirmation(self, user_text: str, hold_s: float) -> None:
        """Act on a bare go-ahead only once it is final (voice_confirmation_hold_v1).

        Flux can commit "yes" on a pause the user then breaks ("yes... wait").
        Waits ``hold_s`` for the user to resume. If they do, waits for that
        utterance to end and for the turn strategy's verdict:

        - a stop / correction / request whose words arrived in time interrupts
          this turn (CancelledError): the go-ahead is carried as a fragment,
          so the next turn reads "yes wait" and nothing is sent;
        - one first held as noise and then escalated by its words, or speech
          still going after CONFIRMATION_HOLD_MAX_WAIT_S, yields the turn
          (_TurnYieldedToUser) to what the user said;
        - a cough, "um" or "you there?" changes nothing: the go-ahead proceeds.
        """
        session = self._voice_session()
        if session is None:
            return
        # The go-ahead must not be read as this turn's request if it is
        # cancelled here: it is carried below, as a fragment, instead.
        self._active_user_text = ""
        self._answer_started = False
        starts = self._user_turn_starts()
        escalations = int(getattr(session, "held_speech_escalations", 0) or 0)
        began = time.monotonic()
        stopped_at: float | None = None
        try:
            while True:
                now = time.monotonic()
                resumed = self._user_turn_starts() > starts
                speaking = bool(getattr(session, "user_speaking", False))
                if int(getattr(session, "held_speech_escalations", 0) or 0) > escalations:
                    raise _TurnYieldedToUser(user_text)
                if resumed and speaking:
                    stopped_at = None
                    if now - began >= CONFIRMATION_HOLD_MAX_WAIT_S:
                        raise _TurnYieldedToUser(user_text)
                elif resumed:
                    if stopped_at is None:
                        stopped_at = now
                    elif now - stopped_at >= CONFIRMATION_HOLD_SETTLE_S:
                        break
                elif now - began >= hold_s:
                    break
                await asyncio.sleep(_INCOMPLETE_HOLD_POLL_S)
        except _TurnYieldedToUser:
            logger.info("pipecat_voice_confirmation_hold_yielded org_id=%s", self._org_id)
            raise
        except asyncio.CancelledError:
            if not self._carry_user_text:
                self._carry_user_text = user_text
                self._carry_is_fragment = True
            logger.info("pipecat_voice_confirmation_hold_interrupted org_id=%s", self._org_id)
            raise
        logger.info(
            "pipecat_voice_confirmation_hold_released org_id=%s held_ms=%d user_resumed=%s",
            self._org_id,
            int((time.monotonic() - began) * 1000),
            self._user_turn_starts() > starts,
        )

    async def _user_resumed_within(self, starts: int, hold_s: float) -> bool:
        """Wait up to ``hold_s`` for a user turn start after ``starts``; True if one came."""
        deadline = time.monotonic() + hold_s
        while True:
            if self._user_turn_starts() > starts:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(_INCOMPLETE_HOLD_POLL_S, remaining))

    # -- voice_explain_aside_v1 ------------------------------------------------
    def _explain_aside_enabled(self) -> bool:
        return self._interrupt_intents_enabled() and bool(
            getattr(self._app_settings, "voice_explain_aside_v1", False)
        )

    def start_explain_aside(self, question: str) -> bool:
        """Answer ``question`` as an aside while this turn's work keeps running.

        Called by the turn strategy (through the voice session) instead of
        letting the words become a turn of their own. A newer aside replaces
        an older one. False: not started, the words take the ordinary path.
        """
        question = (question or "").strip()
        if not question or not self._explain_aside_enabled():
            return False
        previous = self._aside_task if self._aside_task is not None and not self._aside_task.done() else None
        self._cancel_aside("replaced")
        if self._speculative_coordinator is not None:
            # A run speculated on these words is for a turn that never comes.
            with contextlib.suppress(Exception):
                self._speculative_coordinator.cancel()
        aside_work = TurnCancellation()
        main_work = self._turn_work if self._turn_active else None
        if main_work is not None:
            # Cancelling the task ("cancel it", a correction) ends its aside.
            main_work.link(aside_work)
        self._aside_work = aside_work
        self._aside_task = asyncio.ensure_future(self._run_explain_aside(question, aside_work, after=previous))
        logger.info("pipecat_voice_explain_aside_started org_id=%s task_running=%s", self._org_id, main_work is not None)
        return True

    def _cancel_aside(self, reason: str) -> None:
        task, work = self._aside_task, self._aside_work
        if task is None or task.done():
            return
        if work is not None:
            work.cancel(reason)
        task.cancel()

    async def _await_aside(self) -> None:
        """Wait for the aside speaking now, if any (never raises for the aside's own end)."""
        task = self._aside_task
        if task is None or task.done() or task is asyncio.current_task():
            return
        await asyncio.wait({task})

    def _note_tool_result(self, call_id: str, tool_name: str, narration: str | None, output: Any) -> None:
        """Record a finished tool call as a fact the aside may explain from."""
        if self._turn_usage is not None:
            self._turn_usage.tool_calls += 1
        progress = self._task_progress
        progress.setdefault("running", {}).pop(call_id, None)
        detail = ""
        if output is not None:
            try:
                import json

                detail = output if isinstance(output, str) else json.dumps(output, default=str)
            except Exception:  # noqa: BLE001
                detail = str(output)
        done = progress.setdefault("done", [])
        if len(done) < 12:
            line = narration or f"{tool_name or 'A step'} finished."
            if detail:
                line = f"{line} Result: {detail[:_ASIDE_FACT_CHARS]}"
            done.append(line)

    def _active_task_context(self) -> str:
        """The task a bare "why?" is about: the paused request, the staged approval, the progress."""
        lines = ["Active task:"]
        paused = str(self._carry_user_text or "").strip()
        lines.append(f"- Paused request (not done yet): {paused or 'none'}")
        approval = getattr(self._voice_session(), "pending_approval", None)
        if approval is not None:
            what = approval.label or approval.invoke_action or "an action"
            lines.append(f"- Waiting on the user's approval: {what}")
        progress = self._task_progress or {}
        done = [str(d) for d in progress.get("done") or []]
        if done:
            lines.append("- Finished in the last turn: " + "; ".join(done))
        return "\n".join(lines)

    def _task_facts_note(self) -> str:
        progress = self._task_progress or {}
        lines = [VOICE_EXPLAIN_ASIDE_NOTE, "", "Task facts:"]
        request = str(progress.get("request") or "").strip()
        lines.append(f"- The user's request: {request or 'unknown'}")
        done = [str(d) for d in progress.get("done") or []]
        lines.append("- Finished so far: " + ("; ".join(done) if done else "nothing yet"))
        running = sorted({str(n) for n in (progress.get("running") or {}).values() if n})
        lines.append("- Still running: " + (", ".join(running) if running else "the final answer"))
        answer = str(progress.get("answer") or "").strip()
        if answer:
            lines.append(f"- Answer text so far (not all of it was heard): {answer}")
        return "\n".join(lines)

    async def _run_explain_aside(
        self, question: str, aside_work: TurnCancellation, *, after: asyncio.Task[Any] | None = None
    ) -> None:
        """Speak the aside under its own reply, between two parts of the task's reply.

        The task's reply is silenced and closed, the aside opens a reply of its
        own, and when the aside ends the task's reply reopens, still silent,
        under a new id: the task's result is then spoken once (or only shown
        if the user moved on) by ``_resume_speech_for_result``. The aside runs
        under a discarded speculative scope, so it cannot write anything.
        """
        # The running task this aside explains (its request is stored ahead of the aside).
        task_work = self._turn_work if self._turn_active else None
        if after is not None and not after.done():
            # The aside this one replaces closes its reply first.
            await asyncio.wait({after})
        session = self._voice_session()
        main_open = self._turn_active
        answer = ""
        complete: AssistantStreamComplete | None = None
        failed = False
        main_was_muted = False
        main_muted_at: int | None = None
        aside_rid: int | None = None
        if session is not None and main_open and self._reply_id is not None:
            main_was_muted = session.reply_muted(self._reply_id)
            main_muted_at = session.muted_at_turn_starts.get(int(self._reply_id))
            session.mute_reply(self._reply_id)
        try:
            if main_open:
                await self.push_frame(LLMFullResponseEndFrame())
            start = LLMFullResponseStartFrame()
            if session is not None:
                aside_rid = session.begin_reply()
                setattr(start, "gravitre_reply_id", aside_rid)
            await self.push_frame(start)
            try:
                answer, complete = await asyncio.wait_for(
                    self._stream_explain_aside(question, aside_work), timeout=EXPLAIN_ASIDE_MAX_S
                )
            except asyncio.TimeoutError:
                logger.warning("pipecat_voice_explain_aside_timeout org_id=%s", self._org_id)
                aside_work.cancel("aside_timeout")
                failed = True
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the task goes on whatever the aside does
                logger.warning("pipecat_voice_explain_aside_failed org_id=%s error=%s", self._org_id, exc)
                failed = True
            if failed or not (answer or aside_work.cancelled):
                answer = VOICE_EXPLAIN_ASIDE_FAILED
                await self._speak_aside_text(answer)
        finally:
            await self.push_frame(LLMFullResponseEndFrame())
            if self._turn_active:
                # The task's reply goes on under a new id, still silent. Its
                # result is spoken once the user has heard the aside, unless
                # they move on (or had already asked for silence).
                reopen = LLMFullResponseStartFrame()
                if session is not None:
                    # "Stop talking" said during the aside silenced the aside's
                    # own reply: the user asked for silence, so the task's
                    # result is shown, not spoken (as before the aside resume).
                    silenced_during_aside = aside_rid is not None and session.reply_muted(aside_rid)
                    rid = session.begin_reply()
                    if main_was_muted:
                        session.mute_reply(rid)
                        if main_muted_at is not None:
                            session.muted_at_turn_starts[rid] = main_muted_at
                    elif silenced_during_aside:
                        session.mute_reply(rid)
                    else:
                        # Muted for the aside, not by the user: the task's
                        # result is still spoken after it (unless they move on).
                        session.mute_reply_for_aside(rid)
                    self._reply_id = rid
                    setattr(reopen, "gravitre_reply_id", rid)
                self._tts_text_pending = False
                await self.push_frame(reopen)
            cancelled = aside_work.cancelled and not failed
            # Always sent, cut off or not, so the browser closes the aside.
            await self.push_frame(
                OutputTransportMessageUrgentFrame(
                    message={
                        "type": "assistant_turn.complete",
                        "aside": True,
                        "cancelled": cancelled,
                        "turn_id": str(getattr(complete, "message_id", None) or ""),
                        "conversation_id": self._conversation_id,
                        "user_text": question,
                        "text": answer,
                    }
                )
            )
            logger.info(
                "pipecat_voice_explain_aside_done org_id=%s chars=%s cancelled=%s failed=%s",
                self._org_id,
                len(answer),
                cancelled,
                failed,
            )
        if answer and not cancelled and complete is not None and not failed:
            # The task was asked before the aside but stores its rows when it
            # ends: its request goes in first, here, and the task then adds only
            # its reply. Marked before the write so no other writer of this
            # turn adds it again meanwhile.
            earlier = ""
            if (
                task_work is not None
                and self._turn_active
                and self._turn_work is task_work
                and not self._turn_request_stored
            ):
                earlier = str(self._task_progress.get("request") or "").strip()
            if earlier:
                self._mark_turn_request_stored(True)
            persisted_id, _ = await asyncio.to_thread(
                self._persist_completed_voice_turn,
                user_text=question,
                assistant_text=answer,
                complete_event=complete,
                earlier_user_text=earlier or None,
            )
            if earlier and not persisted_id and self._turn_work is task_work:
                self._mark_turn_request_stored(False)

    def _mark_turn_request_stored(self, stored: bool) -> None:
        self._turn_request_stored = stored
        if self._interrupt_reporter is not None:
            self._interrupt_reporter.mark_user_row_stored(stored)

    async def _speak_aside_text(self, text: str) -> None:
        await self.push_frame(
            OutputTransportMessageUrgentFrame(
                message={"type": "assistant_text", "delta": text + " ", "kind": ANSWER, "aside": True}
            )
        )
        spoken = self._sanitize_for_tts(text)
        if spoken:
            self._note_bot_speech(spoken)
            await self._push_llm_text(spoken + " ")

    async def _stream_explain_aside(
        self, question: str, aside_work: TurnCancellation
    ) -> tuple[str, AssistantStreamComplete | None]:
        """Run the shared brain on ``question`` (fast mode, no writes) and speak it as it streams."""
        from app.operators.agent_intelligence import get_agent_intelligence
        from app.services.conversation_tier import tier_to_execution_mode
        from app.services.shared_turn_preparation import TurnGuardrailBlocked, guard_spoken_turn
        from app.services.speculative_execution import SpeculativeScope, speculative_scope

        if self._require_history_access is not None:
            await self._require_history_access()
        history = self._durable_rows()
        request = str(self._task_progress.get("request") or "").strip()
        if request:
            history.append({"role": "user", "content": request})
        heard = str(self._task_progress.get("answer") or "").strip()
        if heard:
            history.append({"role": "assistant", "content": heard})
        turn_inputs = dict(await self.shared_turn_inputs(question))
        base = str(turn_inputs.get("assistant_base_prompt") or "")
        note = self._task_facts_note()
        turn_inputs["assistant_base_prompt"] = f"{base}\n\n{note}" if base else note
        mode = tier_to_execution_mode("light")
        try:
            await guard_spoken_turn(
                self._app_settings,
                org_id=self._org_id,
                user_text=question,
                system_prompt=str(turn_inputs.get("assistant_base_prompt") or ""),
                history=history,
                mode=mode,
            )
        except TurnGuardrailBlocked as blocked:
            # A refused aside says the guardrail's line, not the generic failure.
            await self._speak_aside_text(blocked.spoken)
            return blocked.spoken, None
        intelligence = get_agent_intelligence()
        scope = SpeculativeScope()
        answer = ""
        buffer = ""
        complete: AssistantStreamComplete | None = None
        chunk_tuning = resolve_voice_tts_chunk_tuning(self._app_settings)
        client_filter = SpokenMarkdownStreamFilter()
        try:
            with speculative_scope(scope), bound_turn_cancellation(aside_work):
                events = with_silence_ticks(
                    intelligence.execute_task_streaming(
                        settings=self._app_settings,
                        org_id=self._org_id,
                        user_id=self._user_id,
                        environment_name=self._environment_name,
                        query=question,
                        agent_id=str((self._agent or {}).get("id") or "") or None,
                        conversation_history=history or None,
                        history_summary=self._durable_summary,
                        conversation_id=self._conversation_id,
                        spoken_mode=True,
                        mode=mode,
                        **turn_inputs,
                    ),
                    interval_s=0,
                    cancelled=aside_work.waiter(),
                )
                async for event in events:
                    if event is TURN_CANCELLED or aside_work.cancelled or scope.blocked:
                        break
                    if isinstance(event, AssistantStreamComplete):
                        complete = event
                        continue
                    if not isinstance(event, AssistantStreamEvent) or event.sse_type != "text-delta":
                        continue
                    payload = event.payload if isinstance(event.payload, dict) else {}
                    delta = str(payload.get("delta") or payload.get("textDelta") or "")
                    if not delta:
                        continue
                    answer += delta
                    client_delta = client_filter.feed(delta)
                    if client_delta:
                        await self.push_frame(
                            OutputTransportMessageUrgentFrame(
                                message={"type": "assistant_text", "delta": client_delta, "kind": ANSWER, "aside": True}
                            )
                        )
                    buffer += delta
                    chunks, buffer = split_speakable_chunks(
                        buffer, min_chars=chunk_tuning.min_chars, aggressive=chunk_tuning.v2_enabled
                    )
                    for chunk in chunks:
                        spoken = self._sanitize_for_tts(chunk)
                        if spoken:
                            self._note_bot_speech(spoken)
                            await self._push_llm_text(spoken + " ")
        except TurnGuardrailBlocked as blocked:
            await self._speak_aside_text(blocked.spoken)
            return blocked.spoken, None
        finally:
            # Nothing the aside did is kept: it explains, it never acts.
            scope.discard()
        if aside_work.cancelled:
            return answer.strip(), None
        pending = client_filter.flush()
        if pending:
            await self.push_frame(
                OutputTransportMessageUrgentFrame(
                    message={"type": "assistant_text", "delta": pending, "kind": ANSWER, "aside": True}
                )
            )
        tail = self._sanitize_for_tts(buffer)
        if tail:
            self._note_bot_speech(tail)
            await self._push_llm_text(tail + " ")
        return answer.strip(), complete

    def _release_adopted_run(self) -> None:
        """Stop the adopted speculative run's producer when its turn ends.

        Barge-in cancels the turn's coroutine, but an adopted run produces on
        its own task: left alone it keeps running the brain, outlives the stop
        marker (released when the next turn starts) and then passes the write
        gate, committing work the user cut off. The run belongs to this turn
        only, so whatever ends the turn ends the run. A run that finished
        normally has nothing left to cancel.
        """
        run, self._adopted_run = self._adopted_run, None
        if run is None:
            return
        task = getattr(run, "task", None)
        if task is None or task.done():
            return
        logger.info("pipecat_voice_adopted_run_cancelled org_id=%s", self._org_id)
        with contextlib.suppress(Exception):
            run.cancel()

    def _interrupt_intent(self, user_text: str) -> InterruptIntent | None:
        """The intent of a turn that cut off a reply, or None (flag off / no barge-in).

        The barge-in record is consumed either way, so it never leaks onto a
        later, unrelated turn.
        """
        reporter = self._interrupt_reporter
        consume = getattr(reporter, "consume_barge_in", None)
        barge_in = consume() if callable(consume) else None
        if not self._interrupt_intents_enabled() or barge_in is None:
            return None
        intent = classify_interrupt_intent(user_text)
        logger.info(
            "pipecat_voice_interrupt_intent org_id=%s intent=%s interrupted_reply_id=%s",
            self._org_id,
            intent.value,
            barge_in.get("reply_id"),
        )
        return intent

    async def _resume_speech_for_result(self) -> bool:
        """The silenced work finished: decide once how its result is delivered.

        "Stop talking, keep working" silenced the reply, not the work. When the
        answer arrives and the user has not started another turn since, the
        result is spoken as a reply of its own: the silenced reply's response
        is closed and a new one opens under a new reply id, so the client
        (which dropped the silenced reply's audio) plays it and nothing the
        silenced segments still emit can leak into it. If the user has moved
        on, or the answer itself was what got silenced, nothing more is
        spoken: the result goes out only as the turn's text, which the client
        already shows. Either way it is delivered once and persisted with the
        turn.
        """
        # An aside speaking now finishes first; the result is never spoken
        # over it (and is decided against the reply the aside reopened).
        await self._await_aside()
        if self._result_delivery is not None:
            return self._result_delivery == "spoken"
        session = self._voice_session()
        reply_id = self._reply_id
        moved_on = getattr(session, "user_started_since_mute", None)
        aside_only = getattr(session, "reply_muted_for_aside_only", None)
        # Answer text heard before an explain aside was not silenced by the
        # user: the aside only paused it, so the rest is still spoken.
        paused_by_aside = bool(reply_id is not None and callable(aside_only) and aside_only(reply_id))
        if (
            (self._answer_spoken and not paused_by_aside)
            or session is None
            or reply_id is None
            or not callable(moved_on)
            or moved_on(reply_id)
        ):
            # Silenced mid-answer ("stop talking" over the answer itself), or
            # the user moved on: the rest is shown, not spoken.
            self._result_delivery = "visible"
        else:
            self._result_delivery = "spoken"
            await self.push_frame(LLMFullResponseEndFrame())
            start = LLMFullResponseStartFrame()
            self._reply_id = session.begin_reply()
            setattr(start, "gravitre_reply_id", self._reply_id)
            await self.push_frame(start)
            self._tts_text_pending = False
        logger.info(
            "pipecat_voice_silenced_work_result org_id=%s reply_id=%s delivery=%s",
            self._org_id,
            reply_id,
            self._result_delivery,
        )
        return self._result_delivery == "spoken"

    async def _await_connection_recovery(self) -> None:
        """The first turn after connect waits for recovery (pending approval, recovery line)."""
        task, self.recovery_task = self.recovery_task, None
        if task is None or task.done():
            return
        try:
            await asyncio.wait_for(asyncio.shield(task), RECOVERY_WAIT_S)
        except TimeoutError:
            # Too slow: answer without it rather than hold the user.
            logger.info("pipecat_voice_recovery_wait_timeout conversation_id=%s", self._conversation_id)
        except Exception:  # noqa: BLE001 - recovery is best effort
            logger.debug("pipecat_voice_recovery_wait_failed", exc_info=True)

    async def _lost_ownership(self) -> bool:
        """A newer connection on another worker owns this conversation: stop answering here.

        Same-process supersede sets the session flag directly; across workers
        only the Redis owner key shows it, so it is read once per turn.
        """
        session = self._voice_session()
        if session is None:
            return False
        if getattr(session, "superseded", False):
            return True
        token = str(getattr(session, "connection_token", "") or "")
        if not token or not self._conversation_id:
            return False
        from app.services.pipecat_voice.voice_connection_recovery import is_current_connection

        try:
            current = await asyncio.to_thread(
                is_current_connection,
                self._org_id,
                self._conversation_id,
                token,
                settings=self._app_settings,
            )
        except Exception:  # noqa: BLE001 - ownership is best effort, never blocks a turn
            return False
        if current:
            return False
        session.superseded = True
        logger.info(
            "pipecat_voice_turn_skipped_superseded org_id=%s conversation_id=%s",
            self._org_id,
            self._conversation_id,
        )
        return True

    def _superseded(self) -> bool:
        """A newer connection owns this conversation: nothing more is delivered here."""
        return bool(getattr(self._voice_session(), "superseded", False))

    def _speech_muted(self) -> bool:
        """This reply was silenced ("stop talking"): its text still goes out, its speech does not."""
        session = self._voice_session()
        if session is None or self._reply_id is None:
            return False
        probe = getattr(session, "reply_muted", None)
        return bool(callable(probe) and probe(self._reply_id))

    async def _answer_task_cancel(self, user_text: str, *, since: float | None) -> None:
        """Answer "cancel it" after a barge-in: stop the work, say truthfully what had happened.

        The interrupted turn's coroutine is already cancelled. The stop marker
        armed at the barge-in stays armed (``settle_barge_in(release=False)``)
        so a write of that work still on its way to commit is refused; the
        next ordinary turn releases it. The report comes from the write
        effects the tool layer recorded, never from the cancellation itself:
        a write that finished is reported as done, one still at the provider
        as not confirmed either way.
        """
        # Kept until it is answered, so speaking again before that doesn't lose it.
        if self._open_cancel_since is not None:
            since = self._open_cancel_since if since is None else min(since, self._open_cancel_since)
        self._open_cancel_since = since if since is not None else time.monotonic()
        self._note_cancelled_draft()
        reporter = self._interrupt_reporter
        if reporter is not None:
            await reporter.settle_barge_in(release=False)
            if reporter.conversation_id:
                self._conversation_id = reporter.conversation_id
            # Nothing was cut off on this connection (a reconnect): the work
            # being cancelled may be the previous connection's. Arm a stop this
            # connection owns so its uncommitted write is refused.
            await reporter.arm_cancel_stop()
        from app.services.pipecat_voice.voice_connection_recovery import cancel_superseded_work

        superseded_since = cancel_superseded_work(self._org_id, self._conversation_id, "task_cancel")
        if superseded_since is not None:
            since = superseded_since if since is None else min(since, superseded_since)
            self._open_cancel_since = since
        if self._speculative_coordinator is not None:
            with contextlib.suppress(Exception):
                self._speculative_coordinator.cancel()
        # The cancelled request is withdrawn, not carried into the next turn.
        self._carry_user_text = None
        self._revisable_user_text = None
        self._turn_was_carried = False
        self._active_user_text = ""  # Kept above instead: if this is cut off, the words must not join the next request.
        self._answer_started = False
        if reporter is not None:
            reporter.begin_turn(user_text)

        report = await self._report_cancelled(since)
        await self._speak_narration(report)
        await self._close_fixed_reply(user_text, report, model="voice_task_cancel")

    async def _report_cancelled(self, since: float | None) -> str:
        """Withdraw what still waits for approval, and say what the work cancelled had already done."""
        from app.services.voice_barge_in_write import (
            STATUS_BLOCKED,
            STATUS_COMPLETED,
            STATUS_STARTED,
            STATUS_UNCERTAIN,
            write_effects_since,
        )

        effects: list[dict[str, Any]] = []
        if since is not None:
            deadline = time.monotonic() + TASK_CANCEL_SETTLE_WAIT_S
            while True:
                # Up to a moment after they said it: what starts later was asked for since.
                effects = [e for e in write_effects_since(self._org_id, self._conversation_id, since) if e["started_at"] <= self._cancel_said_at + 1.0]
                if not any(e["status"] == STATUS_STARTED for e in effects) or time.monotonic() >= deadline:
                    break
                await asyncio.sleep(0.1)
        # The effect ledger records provider returns, without a verification record.
        completed: list[str] = []
        unconfirmed = [
            e["action"] for e in effects if e["status"] in (STATUS_STARTED, STATUS_COMPLETED, STATUS_UNCERTAIN)
        ]
        blocked = [e["action"] for e in effects if e["status"] == STATUS_BLOCKED]
        if not effects and self.replaced_connection:
            # The cancelled work may be the previous connection's, in another
            # worker: report what its stored record says, never "nothing sent"
            # for a write that is out or still in flight.
            await self._previous_connection_write(completed, unconfirmed)
        report = describe_cancelled_work(
            completed=completed,
            unconfirmed=unconfirmed,
            blocked=blocked,
        )
        logger.info(
            "pipecat_voice_task_cancel org_id=%s conversation_id=%s effects=%s",
            self._org_id,
            self._conversation_id,
            [(e["action"], e["status"]) for e in effects],
        )
        noted = await asyncio.gather(*(asyncio.shield(task) for task in self._cancelled_drafts), return_exceptions=True)
        # Withdraw whatever waits if it couldn't be read, or if they only just said it: the work they cancelled may have been saving
        # its draft at that moment. Nothing is sent by mistake that way.
        just_said = time.monotonic() - self._cancel_said_at < CANCELLED_DRAFT_SETTLES_S
        only = None if just_said or any(not isinstance(draft, str) for draft in noted) else {draft for draft in noted if draft}
        withdrawn = await self._withdraw_pending_write(only)
        if withdrawn is not None and withdrawn.get(_WITHDRAW_FAILED):
            approval_status = "I couldn't confirm whether a pending approval was withdrawn."
            report = f"{report} {approval_status}" if completed or unconfirmed or blocked else approval_status
        elif withdrawn is not None and withdrawn.get(_WAITS_ELSEWHERE):
            report = f"{report} {WAITS_ELSEWHERE_LINE}"
        elif withdrawn is not None:
            report = f"{report} {_withdrawn_write_line(withdrawn)}"
        if withdrawn is not None:
            # Nothing staged is read back any more: a later "yes" approves
            # nothing, or (if the withdraw failed) re-reads it first.
            self._note_pending_approval({"pending_task": None}, read_back=False)
        self._open_cancel_since = None
        self._cancelled_drafts = []
        return report

    async def _small_lane_block_reason(self) -> str | None:
        """Agent and org-policy gate for the small lane (policy read off the loop)."""
        try:
            from app.workflows.repository import get_supabase_client

            return await asyncio.to_thread(
                small_lane_block_reason,
                self._agent,
                org_id=self._org_id,
                client_factory=lambda: get_supabase_client(self._app_settings),
            )
        except Exception as exc:  # noqa: BLE001 - fail closed to today's path
            logger.debug("pipecat_voice_small_lane_gate_failed error=%s", type(exc).__name__)
            return "gate_failed"

    async def _local_lane_answer(self, user_text: str, history: list[dict[str, Any]]) -> str | None:
        """The Intent Gateway's phrase-bank answer for this turn, or None.

        The gateway is asked exactly as the brain asks it, with this
        conversation's task state, so its pending-state and hold checks
        apply. Only a phrase-bank reply in an allowed category is accepted;
        anything else (or any failure) leaves the turn on today's path.
        """
        try:
            from app.services.intent_gateway import (
                GatewayContext,
                evaluate_intent_gateway,
            )
            from app.workflows.repository import get_supabase_client

            state = await load_revision_task_state(
                self._app_settings, org_id=self._org_id, conversation_id=self._conversation_id
            )
            if isinstance(state, dict) and state.get("_unavailable"):
                return None
            decision = await evaluate_intent_gateway(
                GatewayContext(
                    message=user_text,
                    spoken_mode=True,
                    conversation_history=history,
                    task_state=state if isinstance(state, dict) else {},
                    org_id=self._org_id,
                    conversation_id=self._conversation_id,
                    user_id=self._user_id,
                    client=get_supabase_client(self._app_settings),
                    settings=self._app_settings,
                )
            )
        except Exception as exc:  # noqa: BLE001 - fail closed to today's path
            logger.debug("pipecat_voice_local_lane_gateway_failed error=%s", type(exc).__name__)
            return None
        if decision.action != "shortcut" or not local_verdict_allowed(decision):
            return None
        return str(decision.answer).strip()

    async def _withdraw_pending_write(self, only: set[str] | None = None) -> dict[str, Any] | None:
        """Drop a staged write still awaiting the user; return it, or None. ``only``: these drafts, never a newer one."""
        if not self._conversation_id:
            return None
        from app.services.conversation_state_service import get_conversation_state_service

        dropped: dict[str, Any] = {}

        def build(state: dict[str, Any]) -> dict[str, Any] | None:
            patch = withdraw_unclaimed_pending_write(state) if only is None or draft_identity(state) in only else None
            waiting = state.get("pending_task")
            if patch is not None:
                dropped.update(waiting or {})
            elif from_other_environment(waiting) and is_unfinished(waiting):
                dropped[_WAITS_ELSEWHERE] = True
            return patch

        last_exc: Exception | None = None
        for _attempt in range(2):
            try:
                await get_conversation_state_service().update_task_state_from(
                    self._conversation_id, self._org_id, build
                )
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                dropped.clear()
        if last_exc is not None:
            logger.warning(
                "pipecat_voice_task_cancel_pending_withdraw_failed org_id=%s error=%s", self._org_id, last_exc
            )
            # Never "cancelled" while the draft may still be approvable (OC-3).
            return {_WITHDRAW_FAILED: True}
        if dropped.get(_WAITS_ELSEWHERE):
            return dropped
        if dropped:
            logger.info("pipecat_voice_task_cancel_withdrew_pending org_id=%s", self._org_id)
        return dropped or None

    def _note_bot_speech(self, spoken: str) -> None:
        session = self._voice_session()
        if session is not None:
            session.note_bot_speech(spoken)

    def _finish_turn_trace(self) -> None:
        """Hand the turn's brain checkpoints to the trace and close the turn."""
        trace = self._turn_trace
        if trace is None:
            return
        try:
            marks = next((m for m in self._turn_brain_marks if m), None)
            if marks:
                trace.attach_brain_marks(marks)
            trace.end_turn()
        except Exception as exc:  # noqa: BLE001 - latency evidence must never break a turn
            logger.debug("pipecat_voice_turn_trace_finish_failed error=%s", exc)

    def _sanitize_for_tts(self, chunk: str) -> str:
        """Security gate + spoken-format normalization before text reaches TTS.

        Conversational-realism Phase 5: any ``[[delivery:...]]``-shaped
        content (or anything else tag-shaped) in model-generated text is
        untrusted by default per the Agent Security Gateway's "knowledge is
        data, system policy is authority" principle, and must never reach
        TTS unvalidated. Runs BEFORE ``normalize_spoken_text`` so a stripped
        tag never leaves stray punctuation/spacing behind.
        """
        scan = strip_and_validate_delivery_tags(chunk)
        if scan.had_injection_attempt:
            logger.warning(
                "pipecat_voice_delivery_tag_injection_blocked org_id=%s rejected=%r",
                self._org_id,
                scan.rejected_raw_tags[:5],
            )
        from app.services.pipecat_voice.spoken_formatting import to_spoken_form

        return to_spoken_form(
            normalize_spoken_text(scan.clean_text),
            str(getattr(self._app_settings, "voice_spoken_aliases", "") or ""),
        )
