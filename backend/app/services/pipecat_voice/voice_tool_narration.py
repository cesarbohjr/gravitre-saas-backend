"""Phase 2 + Phase 3 (conversational-realism): progressive spoken narration
during multi-step tool execution, and honest tool-state speech mapping.

Reuses the EXISTING plan/execution SSE event stream that already drives the
text plan-bar — ``tool-input-available`` / ``tool-output-available`` (see
``app/operators/stream_events.py`` and the AI SDK UI message stream
protocol already emitted by ``execute_task_streaming``) — rather than
building a second, separate progress-tracking mechanism for voice.

Every narrated sentence is derived from the REAL tool name and the REAL
tool-output payload for this turn. When there is nothing genuinely sayable
(``narrate_tool_completed`` returns ``None``), callers must stay silent —
never fabricate a "working on it" filler disconnected from actual state,
per Product Truth.

Phase 3 — honest tool-state speech mapping. What the agent is PERMITTED TO
SAY about a write is gated by the REAL tool-execution state, never by
free-form LLM generation:

  - EXECUTING (``narrate_tool_started`` on a write-shaped tool): "I'm
    updating that now." — spoken the moment the real tool call starts,
    never before (REQUESTED/AUTHORIZED — the pre-approval "Reply yes to
    confirm" ask — is Module D's existing write-approval speech; this
    module only covers what happens once execution genuinely begins).
  - CONFIRMED (``narrate_tool_completed`` when ``output["success"] is
    True``): a real, specific detail read straight from the tool's own
    output when present, otherwise a generic honest confirmation. Never
    fabricated field values.
  - FAILED (``narrate_tool_completed`` when the output reports failure):
    the tool's own real error/reason, never a generic "something went
    wrong" that hides what actually happened.

HARD, NON-NEGOTIABLE CONSTRAINT: the CONFIRMED/FAILED branches only ever
fire from a real ``tool-output-available`` event for *this* call (see the
call site in ``cognitive_llm.py``) — never speculatively, and never before
the tool call has actually returned. Reverting that call-site wiring (so a
success phrase could be spoken from ``tool-input-available`` or from the
model's own free-form text before the real observation arrives) is exactly
the regression ``test_cognitive_llm_tool_narration.py``'s mutation-proof
tests are written to catch.

Relationship to the spoken prompt (resolved 2026-09-08). Register 5b in
``voice_conversational_polish.py`` originally forbade the model from saying "let
me check" — a directive this module then violated from outside the model, where
no prompt can reach it. Production voice turns audibly said "Let me check your
knowledge base. Found 5." while the prompt banned exactly that phrase. The split
is now explicit: **the runtime owns progress narration for real tool calls and
for real Cognitive Loop stage transitions (this module); the model owns the
answer and must not narrate steps at all.** Register 5b states that division
instead of contradicting it — if the phrasing here changes, update that
directive too.
"""
from __future__ import annotations

import re
from typing import Any

# Verb prefixes real enough to signal "this tool call mutates something" —
# used ONLY to choose the pre-call EXECUTING phrasing (never to gate whether
# a success claim is spoken; that gate is the output["success"] check below).
_WRITE_VERB_GERUNDS: dict[str, str] = {
    "update": "updating that",
    "create": "creating that",
    "add": "adding that",
    "send": "sending that",
    "delete": "deleting that",
    "remove": "removing that",
    "move": "moving that",
    "set": "setting that",
    "assign": "assigning that",
    "close": "closing that",
    "cancel": "cancelling that",
    "schedule": "scheduling that",
    "start": "setting that up",
    "approve": "approving that",
    "reject": "rejecting that",
    "invite": "sending that invite",
    "share": "sharing that",
    "publish": "publishing that",
    "archive": "archiving that",
    "merge": "merging that",
    "convert": "converting that",
}

# Real, single-value output fields safe to read back verbatim in a CONFIRMED
# sentence — never a guess, only fields the tool's own response actually set.
_CONFIRMED_DETAIL_KEYS = ("stage", "newStage", "status", "newStatus")

# Small, explicit, hand-picked phrasing for the handful of tools common
# enough to deserve one. Everything else falls through to the generic
# camelCase/snake_case humanizer below — never a guessed/invented name.
_FRIENDLY_TOOL_NAMES: dict[str, str] = {
    "searchknowledgebase": "your knowledge base",
    "getpipelinehealth": "your pipeline",
    "listopportunities": "your opportunities",
    "getconnectorstatus": "your connections",
    "searchcrmrecords": "your CRM",
    "getcalendarevents": "your calendar",
    # Registered name of the workflow-status read; said like its display name
    # getWorkflowRuns ("workflow runs"), never "assistant workflow runs".
    "assistantworkflowruns": "workflow runs",
}

# Result-list keys checked, in order, when narrating a real tool output.
_LIST_RESULT_KEYS = (
    "results",
    "records",
    "items",
    "contacts",
    "companies",
    "deals",
    "opportunities",
    "rows",
)
_COUNT_KEYS = ("total", "totalResults", "totalCount", "count")

# Read verbs stripped from an unmapped tool name before it is spoken. Without
# this, "getWorkflowRuns" humanized to "get workflow runs" and the narration
# said "Let me check get workflow runs." — heard in production 2026-09-08. The
# verb is redundant once "Let me check" already supplies one.
_READ_VERB_PREFIXES = (
    "get",
    "list",
    "search",
    "fetch",
    "find",
    "lookup",
    "retrieve",
    "read",
    "load",
    "query",
    "check",
    "view",
)


def _humanize_tool_name(tool_name: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", (tool_name or "").lower())
    friendly = _FRIENDLY_TOOL_NAMES.get(key)
    if friendly:
        return friendly
    spaced = re.sub(r"(?<!^)(?=[A-Z])", " ", tool_name or "").replace("_", " ").replace("-", " ")
    words = [w for w in spaced.split() if w]
    # Only strip the verb when something nameable is left, so a tool literally
    # called "get" still says "get" rather than collapsing to "that".
    if len(words) > 1 and words[0].lower() in _READ_VERB_PREFIXES:
        words = words[1:]
    return " ".join(w.lower() for w in words) or "that"


def is_write_shaped_tool_name(tool_name: str) -> bool:
    """Best-effort, name-only signal that a tool call mutates something.

    Selects EXECUTING vs. read-shaped pre-call phrasing only. Never used to
    decide whether a success/failure claim may be spoken — that decision is
    always gated on the real ``tool-output-available`` observation.
    """
    key = re.sub(r"[^a-z]", "", (tool_name or "").rsplit(".", 1)[-1].lower())
    return any(key.startswith(verb) for verb in _WRITE_VERB_GERUNDS)


def _gerund_phrase(tool_name: str) -> str:
    key = re.sub(r"[^a-z]", "", (tool_name or "").rsplit(".", 1)[-1].lower())
    for verb, phrase in _WRITE_VERB_GERUNDS.items():
        if key.startswith(verb):
            return phrase
    return "that"


# Gravitre's own lookups (knowledge base, memory, web search). They are how
# the answer is prepared, not business work the user asked for, so "Let me
# check your knowledge base. I found 5 of them." is noise; heard in the live
# email test 2026-10-11 while the user was dictating an email.
_INTERNAL_LOOKUP_KEYS = (
    "knowledgebase",
    "searchknowledge",
    "memory",
    "memories",
    "websearch",
    "searchweb",
    "internetresearch",
    "webresearch",
    "retrievecontext",
    "documentsearch",
    "searchdocuments",
)


def skip_spoken_tool_progress(tool_name: str) -> bool:
    """Tools whose progress is never spoken: connector status (the answer says
    it) and internal lookups (preparation, not the user's business work)."""
    key = re.sub(r"[^a-z]", "", (tool_name or "").lower())
    if key in {
        "getconnectorstatus",
        "assistantgetconnectorstatus",
        "listconnectors",
        "assistantlistconnectors",
    } or "connectorstatus" in key:
        return True
    return any(part in key for part in _INTERNAL_LOOKUP_KEYS)


def narrate_tool_started(tool_name: str) -> str:
    """Short, honest, spoken sentence for a real tool call that just started.

    Always sayable — a tool call genuinely starting is real state, not a
    fabrication, unlike an invented "I'm working on it" filler.

    Phase 3: a write-shaped tool gets EXECUTING phrasing ("I'm updating
    that now.") instead of the read-shaped "Let me check X." — the tool
    call is already authorized and running by the time this fires (see
    module docstring), so this is honestly describing real, in-progress
    execution, not a pre-approval ask.
    """
    if is_write_shaped_tool_name(tool_name):
        return f"I'm {_gerund_phrase(tool_name)} now."
    return f"Let me check {_humanize_tool_name(tool_name)}."


def narrate_tool_still_running(tool_name: str, *, repeat: bool = False) -> str:
    """Short, honest line for a real tool call that is still open after a long silence.

    Only ever spoken while the call genuinely has no ``tool-output-available``
    yet, so it states real state ("still running"), never invented progress,
    a percentage, or an outcome.
    """
    if repeat:
        return "Still working on it."
    if is_write_shaped_tool_name(tool_name):
        return f"Still {_gerund_phrase(tool_name)}."
    return f"Still checking {_humanize_tool_name(tool_name)}."


def narrate_tool_completed(tool_name: str, output: Any) -> str | None:
    """Short, honest, spoken sentence derived from the REAL tool output.

    Returns ``None`` when there's nothing worth narrating out loud (an
    opaque, empty, or non-dict payload) — silence is always safer than a
    fabricated finding.
    """
    if not isinstance(output, dict):
        return None
    if output.get("outcome_uncertain") is True or str(output.get("error_code") or "") == "outcome_uncertain":
        return "I didn't get a confirmation for that change, so I won't retry it until I've checked whether it went through."
    if output.get("pending_approval") is True or output.get("errorCode") == "write_approval_required":
        return None  # Held for the person's yes: the question itself is what gets said.
    if output.get("success") is False or output.get("error"):
        err = str(output.get("error") or output.get("message") or "").strip()
        if not err:
            return f"I couldn't finish that check on {_humanize_tool_name(tool_name)}."
        try:
            from app.services.response_composer import looks_like_raw_backend
            from app.services.user_facing_copy_guard import finalize_user_facing_message

            cleaned = finalize_user_facing_message(err[:140], context="voice_tool_narration")
            if cleaned and not looks_like_raw_backend(cleaned):
                return f"I couldn't finish that step — {cleaned}."
        except Exception:  # noqa: BLE001
            pass
        return "I couldn't finish that step."
    if is_write_shaped_tool_name(tool_name) and output.get("success") is True:
        # CONFIRMED — Phase 3. Only ever reached from a real, returned
        # tool-output-available observation reporting success=True; never
        # spoken speculatively (see module docstring's HARD CONSTRAINT).
        from app.services.outcome_verification import evidence_is_verified

        if not evidence_is_verified(output):
            # Provider acceptance only: say exactly that, never "done".
            return "The provider accepted that change. I'm still confirming the result."
        for key in _CONFIRMED_DETAIL_KEYS:
            val = output.get(key)
            if isinstance(val, str) and val.strip():
                return f"Done — I moved it to {val.strip()}."
        return "Done, that went through."
    for key in _LIST_RESULT_KEYS:
        rows = output.get(key)
        if isinstance(rows, list):
            return _found_line(len(rows), _result_noun(key, tool_name))
    for key in _COUNT_KEYS:
        val = output.get(key)
        if type(val) is int and val > 0:
            return _found_line(val, _result_noun(key, tool_name))
    return None


# Result keys that already name what was found.
_NAMED_RESULT_KEYS = frozenset({"contacts", "companies", "deals", "opportunities"})


def _result_noun(key: str, tool_name: str) -> str | None:
    """The plural noun a count is about, or None when nothing names it.

    "I found 5 of them." with no noun told the user nothing; a count is only
    worth saying when it says what was found ("I found 3 opportunities.").
    """
    if key in _NAMED_RESULT_KEYS:
        return key
    words = _humanize_tool_name(tool_name).split()
    if words and words[0] == "your":
        words = words[1:]
    if len(words) == 1 and words[0].endswith("s") and len(words[0]) > 3:
        return words[0]
    return None


def _singular(noun: str) -> str:
    if noun.endswith("ies"):
        return noun[:-3] + "y"
    return noun.removesuffix("s")


def _found_line(n: int, noun: str | None) -> str | None:
    if n <= 0 or not noun:
        return None
    return f"I found one {_singular(noun)}." if n == 1 else f"I found {n} {noun}."


def will_execute_staged_connector_write(task_state: dict[str, Any] | None, message: str) -> bool:
    """Phase 3 follow-up: voice-only pre-narration gate for the governed connector
    write path.

    Context: ``ChatConnectorExecutionService.process_turn()`` handles real connector
    writes ("send that email", "create that list") via a shortcut
    (``connector_turn.get("stop_pipeline")`` in ``agent_intelligence.py``) that never
    goes through the ReAct ``tool_start``/``tool_complete`` events this module's other
    functions listen for — so ``narrate_tool_started``/``narrate_tool_completed`` never
    fire for it. This is the only safe way to add EXECUTING-phase narration ("I'm
    doing that now") to that path: predict, from data already available *before*
    calling ``run_connector_turn()``, whether this exact turn is very likely to reach
    real execution — not just stage an approval ask or ask a clarifying question.

    HARD, NON-NEGOTIABLE CONSTRAINT: false negatives (silently missing a narration
    opportunity) are always acceptable. A false positive is not — narrating "I'm doing
    that now" on a turn that is actually only about to request approval, ask for
    clarification, or decline would be exactly the invented-action-state claim Phase 3
    exists to prevent. Every check below only relaxes towards True; any ambiguity
    returns False.

    Mirrors ``ChatConnectorExecutionService.process_turn()``'s own
    confirmed-and-can-approve execute fork (``chat_connector_execution_service.py``,
    around its ``pending_task.status == "awaiting_confirm"`` + ``CONFIRM_PATTERN``
    check), using the same synchronous ``task_state``/message data the real connector
    turn controller is about to see — no new state, no LLM call, no speculation.

    Deliberately does NOT cover: first-time writes that auto-run without a prior
    confirm turn (``requires_approval=False`` — no ``awaiting_confirm`` status exists
    yet to detect), or ``awaiting_admin_approval`` turns (the user cannot approve
    these themselves). Both are accepted, honest silences, not gaps to work around
    here.

    Investigated-and-closed (2026-09-05, not a remaining gap): "unified-turn LIVE
    turns that resolve a write before ever reaching this call site" — traced every
    branch of ``apply_unified_turn_live()`` and confirmed it never itself executes a
    real connector write; it only ever stages an ``awaiting_confirm``/
    ``awaiting_plan_confirm`` approval ask or returns ``None`` to defer to the
    classical path — both of which already resolve real execution through
    ``run_connector_turn`` (this function) or classical ReAct tool events
    (``narrate_tool_started``/``narrate_tool_completed``). See
    ``docs/delivery/unified-turn-live-write-narration-gap-closed-2026-09-05.md`` and
    ``tests/services/test_unified_turn_live_write_execution_narration_gap.py``.
    """
    if not isinstance(task_state, dict):
        return False
    pending = task_state.get("pending_task")
    if not isinstance(pending, dict):
        return False
    if str(pending.get("type") or "") != "connector_action":
        return False
    if str(pending.get("status") or "") != "awaiting_confirm":
        return False

    text = (message or "").strip()
    if not text:
        return False

    from app.services.conversational_execution_service import CONFIRM_PATTERN
    from app.services.pending_reply_classifier import (
        build_pending_snapshot,
        classify_pending_reply_fast,
    )
    from app.services.spoken_write_approval import classify_spoken_write_approval

    snap = build_pending_snapshot(task_state)
    if snap.hold_prompt_active:
        return False

    spoken = classify_spoken_write_approval(text, task_state=task_state)
    if spoken.decision in {"hold_commit", "clarify", "stale", "reject"}:
        return False

    # Mirrors process_turn's own confirmed gate exactly — same pattern, same bare
    # keyword set, while pending is awaiting_confirm.
    process_turn_confirmed = spoken.invoke_allowed or bool(CONFIRM_PATTERN.match(text)) or text.lower() in {
        "confirm",
        "run",
        "execute",
    }
    if not process_turn_confirmed:
        return False

    # Deterministic fast-path intent must agree (or be unable to decide) — never
    # narrate execution when it explicitly says reject/modify/clarify/unrelated/
    # ambiguous/slot_answer, even though the raw regex above matched.
    fast_intent = classify_pending_reply_fast(text, snap)
    if fast_intent is not None and fast_intent != "confirm":
        return False

    return True


def narrate_connector_write_executing(label: str | None) -> str:
    """EXECUTING-phase speech for an already-staged connector write.

    Returns empty: first useful confirm speech is the verified Composer
    result, not a mechanical “One moment” preamble. Governance and the
    vendor call are unchanged. ``label`` remains accepted so callers do
    not invent a second narration path.
    """
    _ = (label or "").strip()
    return ""


def narrate_loop_stage(
    stage: str,
    *,
    trace: Any = None,
    extras: dict[str, Any] | None = None,
) -> str | None:
    """Honest spoken sentence for a real Cognitive Loop stage transition.

    Same product-truth rule as tool narration: only speak from live loop
    state. LEARN is not spoken. Fast-path turns stay silent. Callers must
    not substitute fabricated filler when this returns None.
    """
    from app.services.cognitive_loop_controller import speakable_loop_stage

    return speakable_loop_stage(stage, trace=trace, extras=extras)
