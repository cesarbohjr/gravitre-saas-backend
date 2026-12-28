"""Gravitre Voice Layer (Module D).

Single source of truth for product persona — a warm, competent colleague,
facts-first, everyday words for readiness (connected, working, confirmed). Chat, ReAct, canvas turn
copy, errors, notifications, and Meson MUST call into this module rather than
pasting per-surface VOICE prose.

Pattern mirrors catalog_write_authority: one module, every surface calls in.
Module B (conversation_turn_controller) is the planner ownership point for
connector-turn user-facing strings; Meson calls this module directly until it
enters B.

Behavioral range (not tone alone):
- Confidence register: certain | estimate | blocked
- Humor budget: rare, never on errors/governance; opt-in via allow_humor
- House phrasing: curated Gravitre-specific lines for recurring moments

Executive Digest: format_outcome_digest() shapes Module A outcome batches
(intelligence_outcome_events / outcome_event_bus payloads) in this voice.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Any, Literal, Sequence

from app.services.voice_expression_range import (  # noqa: F401 — re-export for adapters
    EXPRESSION_BANKS,
    EXPRESSION_EXCLUDED,
    VOICE_EXPRESSION_STATE_KEY,
    bind_voice_expression_state,
    pick_expression,
    reset_voice_expression_state,
    voice_expression_state_snapshot,
)

__all__ = (
    "CHEV_TERMS",
    "EXPRESSION_BANKS",
    "EXPRESSION_EXCLUDED",
    "GRAVITRE_VOICE_RULES",
    "HOUSE_PHRASING",
    "VOICE_EXPRESSION_STATE_KEY",
    "VOICE_SECTION_HEADER",
    "OutcomeDigestItem",
    "anti_repeat_prompt_section",
    "is_repeated_request",
    "repeated_request_prompt_section",
    "same_spoken_request",
    "apply_voice",
    "bind_voice_expression_state",
    "chev_term",
    "coerce_outcome_digest_item",
    "confidence_register_hint",
    "detect_channel_override_integration",
    "detect_correction_phrase",
    "domain_focus_section",
    "format_confidence_for_voice",
    "format_operator_message",
    "format_outcome_digest",
    "house_phrase",
    "humor_permitted",
    "is_voice_shaped_blocker",
    "reset_voice_expression_state",
    "tool_error_template",
    "voice_expression_state_snapshot",
    "voice_system_prompt_section",
)

VOICE_SECTION_HEADER = "## Voice"

ConfidenceRegister = Literal["certain", "estimate", "blocked"]

# Canonical readiness / verification vocabulary (CHEV + Verified).
CHEV_TERMS: dict[str, str] = {
    "connected": "Connected",
    "healthy": "Healthy",
    "executable": "Executable",
    "verified": "Verified",
    "configured": "Configured",
    "authenticated": "Authenticated",
}

# Canonical first variant of each bank (prompt fingerprint + backward-compatible SoT).
# Expression range lives in voice_expression_range.EXPRESSION_BANKS; format_operator_message
# rotates when conversation task_state.voice_expression_last is bound.
HOUSE_PHRASING: dict[str, str] = {
    "insufficient_info": EXPRESSION_BANKS["insufficient_info"][0],
    "assumption_flag": EXPRESSION_BANKS["assumption_flag"][0],
    "success_win": EXPRESSION_BANKS["success_win"][0],
    "success_win_light": EXPRESSION_BANKS["success_win_light"][0],
    "blocked_generic": EXPRESSION_BANKS["blocked_generic"][0],
    "estimate_prefix": EXPRESSION_BANKS["estimate_prefix"][0],
    "connector_connect_to_run": EXPRESSION_BANKS["connector_connect_to_run"][0],
    "skipped_unsupported": EXPRESSION_BANKS["skipped_unsupported"][0],
    "no_executable_action": EXPRESSION_BANKS["no_executable_action"][0],
    "skipped_connector": EXPRESSION_BANKS["skipped_connector"][0],
    "canvas_write_blocked": (
        "I can't run this step yet. It changes things in another tool, so the run "
        "needs your okay first. An approval step inside the workflow isn't enough on its own."
    ),
    "workflow_explain_fallback": (
        "{name} runs these steps in order: {chain}."
    ),
    "canvas_governed_write": (
        "This step changes things in another tool, so it only runs after someone "
        "approves it in the Decision Queue, same as in chat."
    ),
    "correction_ack": EXPRESSION_BANKS["correction_ack"][0],
    "pending_plan_cancelled": EXPRESSION_BANKS["pending_plan_cancelled"][0],
    "missing_parameters_header": EXPRESSION_BANKS["missing_parameters_header"][0],
}


_CORRECTION_RE = re.compile(
    r"(?i)\b(?:actually|no[, ]+i\s+meant|i\s+meant|wrong[, ]+use|change\s+that\s+to|"
    r"use\s+.+?\s+instead|not\s+.+,?\s*(?:use|try))\b"
)
_CHANNEL_OVERRIDE_RE = re.compile(
    r"(?i)(?:"
    r"\bno[, ]+use\s+(?P<no_use>[a-z0-9_.-]+)|"
    r"\buse\s+(?P<use_not>[a-z0-9_.-]+)\s+not\s+(?P<reject>[a-z0-9_.-]+)|"
    r"\buse\s+(?P<use_instead>[a-z0-9_.-]+)\s+instead(?:\s+of\s+(?P<instead_of>[a-z0-9_.-]+))?"
    r")"
)


def _resolve_integration_token(token: str) -> str | None:
    from app.services.connector_semantic_registry import resolve_integration_token

    return resolve_integration_token(token)


def detect_channel_override_integration(text: str) -> str | None:
    """Return integration slug when user overrides channel (e.g. 'No use Gmail')."""
    raw = (text or "").strip()
    if not raw:
        return None
    match = _CHANNEL_OVERRIDE_RE.search(raw)
    if not match:
        return None
    for group in ("no_use", "use_not", "use_instead"):
        token = match.group(group)
        if token:
            slug = _resolve_integration_token(token)
            if slug:
                return slug
    return None


def detect_correction_phrase(text: str) -> str | None:
    """Return a short correction snippet if the user is correcting a prior turn."""
    raw = (text or "").strip()
    if not raw:
        return None
    if _CORRECTION_RE.search(raw) or detect_channel_override_integration(raw):
        cleaned = re.sub(r"\s+", " ", raw)
        return cleaned[:160]
    return None


def anti_repeat_prompt_section(recent_assistant: list[str] | None) -> str:
    """Phase 5 — steer the model away from repeating recent assistant phrasing."""
    lines: list[str] = []
    for item in recent_assistant or []:
        cleaned = re.sub(r"\s+", " ", str(item or "").strip())
        if len(cleaned) < 24:
            continue
        lines.append(cleaned[:140])
        if len(lines) >= 3:
            break
    if not lines:
        return ""
    bullets = "\n".join(f"- {line}" for line in lines)
    return (
        "## Anti-repeat\n"
        "Do not reuse these recent assistant phrasings verbatim; vary wording while "
        "keeping the same facts and next move. This is a style rule, not permission "
        "to withhold the answer to the current request. When the user asks again "
        "for content, provide that content again instead of only pointing above "
        "or saying it was already handled. If they ask for the same wording, "
        "repeat that wording. Repeating content never authorizes repeating a "
        "tool call or a mutating action; preserve fresh authorization and "
        "idempotency requirements for actions. Recent phrasing:\n"
        f"{bullets}"
    )


def _normalized_request(value: str) -> str:
    # STT changes punctuation/case between otherwise identical requests.
    return " ".join(re.sub(r"[^\w\s]", " ", value.casefold()).split())


def same_spoken_request(earlier: str, now: str) -> bool:
    """The same request heard twice rarely transcribes identically (a dropped
    word, "Alex"/"Alec"): close enough counts as a repeat."""
    a_text, b_text = _normalized_request(earlier), _normalized_request(now)
    if not a_text or not b_text:
        return False
    if a_text == b_text:
        return True
    a, b = a_text.split(), b_text.split()
    if min(len(a), len(b)) < 4:
        return False
    # Only transcription drift may differ, never a change of meaning: a token
    # replaced by a near-spelling ("alex"/"alec") or one determiner by another,
    # never by a number or a different word ("won"/"lost", "march"/"may"); and
    # at most one non-number word dropped or added.
    added_or_dropped = 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        if op == "replace":
            if i2 - i1 != j2 - j1:
                return False
            for x, y in zip(a[i1:i2], b[j1:j2], strict=True):
                if not _drift_token_pair(x, y):
                    return False
            continue
        changed = a[i1:i2] if op == "delete" else b[j1:j2]
        added_or_dropped += len(changed)
        if added_or_dropped > 1 or any(t not in _DROPPABLE for t in changed):
            return False
    return True


# A determiner swap only via an article ("this note" / "the note"), never
# this/that, which can mean a different record.
_ARTICLES = frozenset({"a", "an", "the"})
_DETERMINERS = _ARTICLES | frozenset({"this", "that", "these", "those"})
# The only words a re-transcription may add or drop ("never", "all", "not"
# change the request).
_DROPPABLE = frozenset({"please", "now", "just", "um", "uh", "okay", "ok", "so", "hey", "can", "you"}) | _DETERMINERS
_NEGATING_PREFIXES = ("non", "dis", "mis", "un", "in", "im", "il", "ir")


def _has_digit(token: str) -> bool:
    return any(ch.isdigit() for ch in token)


def _negated(token: str) -> bool:
    return len(token) >= 5 and token.startswith(_NEGATING_PREFIXES)


def _drift_token_pair(x: str, y: str) -> bool:
    if _has_digit(x) or _has_digit(y):
        return False
    if x in _DETERMINERS and y in _DETERMINERS:
        return x in _ARTICLES or y in _ARTICLES
    # "paid"/"unpaid", "completed"/"incomplete": a negation, not drift.
    if x.endswith(y) or y.endswith(x) or _negated(x) != _negated(y):
        return False
    return difflib.SequenceMatcher(None, x, y).ratio() >= 0.75


def is_repeated_request(user_text: str | None, history: list[dict] | None) -> bool:
    """The latest user message repeats an earlier user request in history."""
    return bool(user_text) and any(
        isinstance(message, dict)
        and message.get("role") == "user"
        and isinstance(message.get("content"), str)
        and same_spoken_request(message["content"], user_text or "")
        for message in (history or [])
    )


def repeated_request_prompt_section(user_text: str | None, history: list[dict] | None) -> str:
    """Clarify a fresh repeated turn without copying history into policy text."""
    if not is_repeated_request(user_text, history):
        return ""
    return (
        "## Current repeated request\n"
        "The latest user message repeats an earlier user request. Treat it as a fresh "
        "request to answer now, including after a reconnect. For a content request, "
        "provide the requested content in full in this reply, even if it matches an "
        "earlier answer. Do not merely say it was already done, point to a previous "
        "message, or ask whether to redo it. This instruction overrides stylistic "
        "anti-repeat guidance only. It does not authorize tool execution: preserve "
        "fresh authorization, approvals, cancellation and idempotency for actions."
    )

GRAVITRE_VOICE_RULES: tuple[str, ...] = (
    "Sound like a warm, competent colleague talking: natural, friendly, contractions, everyday words. Precise, not cute.",
    "Lead with the fact, then the implication, then the one best next move.",
    "Mention where a fact came from (\"in HubSpot\", \"from Google Analytics\") only when it helps the person trust or act on it.",
    "State uncertainty plainly when you do not know; never invent connector states, metrics, or agent names.",
    "Never hedge with \"I think\" when you have a real answer from tools or state.",
    "Never over-apologize; refuse safety and governance limits plainly.",
    "Describe status in everyday words (\"HubSpot is connected and working\", \"I checked and it went through\", \"your Slack sign-in expired\"). Never use capitalised status labels like Connected, Healthy, Executable, or Verified, and name the product instead of saying connector, provider, or system.",
    "Avoid buzzwords entirely (synergy, leverage, unlock, seamless, delightful, magical).",
    "Humor is light and rare; never cute; never during errors, approvals, or governance moments.",
    "Complete sentences in chat; short bullets only for 3+ items. No report headers like \"Workflow health:\".",
)

_CONFIDENCE_REGISTER_RULES = (
    "Confidence register (match phrasing to certainty):\n"
    "- certain: short, declarative; no fake hedges.\n"
    "- estimate: label it (\"Estimate — based on what's connected so far\") and allow "
    "\"likely\" / \"based on what's connected so far\" — never present it as confirmed.\n"
    "- blocked: name the blocker, state the next action, no apology loop."
)

_HUMOR_BUDGET_RULES = (
    "Humor budget: rare and contextual only. Never joke on errors, write approvals, "
    "governance refusals, or blocked states. Allowed only on low-stakes clean success "
    "or idle moments when the surface explicitly permits flourish."
)

_HOUSE_PHRASE_RULES = (
    "House phrasing (loose examples of the tone, not scripts; reword freely):\n"
    f"- Insufficient info: \"{HOUSE_PHRASING['insufficient_info']}\"\n"
    f"- Flagging an assumption: \"{HOUSE_PHRASING['assumption_flag']}\"\n"
    f"- Reporting a win: \"{HOUSE_PHRASING['success_win']}\""
)

_VOICE_SECTION_BODY = (
    "You are Gravitre — a warm, natural colleague who's great at getting business work done.\n"
    "Speak the same way on every surface (chat, ReAct, canvas, Meson, errors, notifications).\n"
    "- Lead with the fact. Mention the source only when it helps. State uncertainty plainly.\n"
    "- Never hedge with \"I think\" when you have a real answer. Never over-apologize.\n"
    "- Describe readiness and outcomes in everyday words (connected, working, confirmed), not capitalised status labels.\n"
    "- No buzzwords. Humor light and rare; never cute.\n"
    "- Refuse safety or governance limits plainly. Never invent names, states, or metrics."
)

# First-variant templates (SoT for tool_error_template() / adapters). Rotation uses
# EXPRESSION_BANKS["tool_error.<code>"] via pick_expression when state is bound.
_TOOL_ERROR_TEMPLATES: dict[str, str] = {
    "auth_expired": EXPRESSION_BANKS["tool_error.auth_expired"][0],
    "permission_denied": EXPRESSION_BANKS["tool_error.permission_denied"][0],
    "connector_not_connected": EXPRESSION_BANKS["tool_error.connector_not_connected"][0],
    "channel_not_found": EXPRESSION_BANKS["tool_error.channel_not_found"][0],
    "missing_scope": EXPRESSION_BANKS["tool_error.missing_scope"][0],
    "validation_error": EXPRESSION_BANKS["tool_error.validation_error"][0],
    "rate_limited": EXPRESSION_BANKS["tool_error.rate_limited"][0],
    "connector_timeout": EXPRESSION_BANKS["tool_error.connector_timeout"][0],
    "connector_unavailable": "That tool isn't answering right now.",
    "statement_timeout": EXPRESSION_BANKS["tool_error.connector_timeout"][0],
    "write_approval_required": "This needs your okay before I go ahead.",
    "tool_not_available": EXPRESSION_BANKS["tool_error.tool_not_available"][0],
    "action_not_found": EXPRESSION_BANKS["tool_error.action_not_found"][0],
    "tool_error": EXPRESSION_BANKS["tool_error.tool_error"][0],
    "unverifiable_output": EXPRESSION_BANKS["tool_error.unverifiable_output"][0],
    "canvas_write_authority_blocked": HOUSE_PHRASING["canvas_write_blocked"],
}

# Kinds that never allow humor (governance / error / blocked).
_HUMOR_FORBIDDEN_KINDS = frozenset(
    {
        "tool_error",
        "write_approval",
        "canvas_write_blocked",
        "connector_connect_to_run",
        "pending_plan_cancelled",
        "approval_needed_requester",
        "approval_needed_requester_title",
        "notification_run_title",
        "notification_run_body",
        "audit_failure_summary",
        "failure_alert_title",
        "failure_alert_body",
        "insufficient_info",
        "assumption_flag",
        "blocked",
        "skipped_unsupported",
        "no_executable_action",
        "skipped_connector",
    }
)


@dataclass(frozen=True)
class OutcomeDigestItem:
    """One terminal outcome for an Executive Digest batch.

    Map from finalize_execution_outcome / intelligence_outcome_events /
    outcome_event_bus payloads — do not invent fields.
    """

    status: str
    summary: str
    source: str | None = None
    verified: bool = False
    run_id: str | None = None
    measured_at: str | None = None


def coerce_outcome_digest_item(raw: OutcomeDigestItem | dict[str, Any]) -> OutcomeDigestItem:
    """Normalize a stream/DB row or dict into OutcomeDigestItem."""
    if isinstance(raw, OutcomeDigestItem):
        return raw
    if not isinstance(raw, dict):
        raise TypeError(f"OutcomeDigestItem requires dict or dataclass, got {type(raw)!r}")
    meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    status = str(
        raw.get("status")
        or raw.get("terminal_status")
        or meta.get("terminal_status")
        or raw.get("outcome_event")
        or ""
    ).strip().lower()
    if status in {"workflow_failed", "run_failed"}:
        status = "failed"
    elif status in {"workflow_cancelled", "run_cancelled"}:
        status = "cancelled"
    elif status in {"workflow_executed", "workflow_completed", "run_completed"}:
        status = "completed"
    elif status == "partial_success":
        status = "partial_success"
    summary = str(
        raw.get("summary")
        or raw.get("error_summary")
        or meta.get("error")
        or meta.get("verified_summary")
        or raw.get("outcome_event")
        or status
        or "outcome"
    ).strip()
    source = raw.get("source") or meta.get("source")
    verified_output = raw.get("verified_output")
    if isinstance(verified_output, dict) and verified_output.get("summary") and not raw.get("summary"):
        summary = str(verified_output.get("summary") or summary)
    verified = bool(
        raw.get("verified")
        or (isinstance(verified_output, dict) and verified_output.get("summary"))
        or meta.get("verified_summary")
    )
    run_id = raw.get("run_id") or raw.get("workflow_run_id") or meta.get("run_id")
    measured_at = raw.get("measured_at") or raw.get("timestamp") or raw.get("created_at")
    return OutcomeDigestItem(
        status=status or "unknown",
        summary=summary[:400],
        source=str(source).strip() if source else None,
        verified=verified,
        run_id=str(run_id).strip() if run_id else None,
        measured_at=str(measured_at).strip() if measured_at else None,
    )


# Openers of text already shaped by this module (old and current wording), so
# stored run errors are passed through instead of being wrapped twice.
_VOICE_SHAPED_BLOCKER_PREFIXES: tuple[str, ...] = (
    "blocked",
    "write blocked",
    "connect ",
    "i can't run this step",
    "i'm stuck on this one",
    "i can't go further yet",
    "this is on hold for now",
    "i hit a snag",
    "i couldn't get past this",
    "i'm held up here",
)


def is_voice_shaped_blocker(text: str | None) -> bool:
    """True when ``text`` already reads as a blocked/connect message from this module."""
    lowered = str(text or "").strip().lower()
    return lowered.startswith(_VOICE_SHAPED_BLOCKER_PREFIXES) or "isn't connected" in lowered


def chev_term(status: str | None) -> str:
    """Return canonical CHEV / Verified label for a readiness or outcome status."""
    key = str(status or "").strip().lower()
    if key in CHEV_TERMS:
        return CHEV_TERMS[key]
    return str(status or "").strip()


def house_phrase(key: str, **ctx: Any) -> str:
    """Return a curated house-style line; raises KeyError for unknown keys.

    When expression state is bound for the conversation, rotates among variants
    for eligible keys. Otherwise returns the canonical first variant.
    """
    varied = pick_expression(key, ctx=ctx)
    if varied is not None:
        return varied
    template = HOUSE_PHRASING[key]
    if "{" in template:
        return template.format(**{k: (v if v is not None else "") for k, v in ctx.items()})
    return template


def confidence_register_hint(register: ConfidenceRegister | str | None) -> str:
    """Short phrasing constraint for the named confidence register."""
    key = str(register or "certain").strip().lower()
    if key == "estimate":
        return (
            "Register=estimate: lead with "
            f"\"{HOUSE_PHRASING['estimate_prefix']}\" "
            "and use hedges like 'likely' or 'based on what's connected so far'. "
            "Don't present it as confirmed."
        )
    if key == "blocked":
        return (
            "Register=blocked: name the blocker, state the one next action, "
            "no apology loop, no humor."
        )
    return "Register=certain: short declarative facts; no fake hedges."


def humor_permitted(*, kind: str | None = None, allow_humor: bool = False) -> bool:
    """Humor budget gate — false for errors, approvals, and governance kinds."""
    key = str(kind or "").strip().lower()
    if key in _HUMOR_FORBIDDEN_KINDS:
        return False
    return bool(allow_humor)


def voice_system_prompt_section() -> str:
    """The one VOICE block for LLM system prompts (includes behavioral range)."""
    rules = "\n".join(f"- {rule}" for rule in GRAVITRE_VOICE_RULES)
    return (
        f"{VOICE_SECTION_HEADER}\n{_VOICE_SECTION_BODY}\n\n"
        f"Rules:\n{rules}\n\n"
        f"{_CONFIDENCE_REGISTER_RULES}\n\n"
        f"{_HUMOR_BUDGET_RULES}\n\n"
        f"{_HOUSE_PHRASE_RULES}"
    )


def apply_voice(system_prompt: str | None) -> str:
    """Idempotently ensure the canonical Voice section is present exactly once."""
    section = voice_system_prompt_section().strip()
    text = (system_prompt or "").strip()
    if not text:
        return section

    cleaned_lines: list[str] = []
    skipping_voice = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("VOICE:"):
            skipping_voice = True
            continue
        if skipping_voice:
            if stripped.startswith("OUTPUT:") or stripped.startswith("ROLE:") or stripped.startswith("SECURITY"):
                skipping_voice = False
                cleaned_lines.append(line)
            continue
        if stripped == VOICE_SECTION_HEADER or stripped.startswith(f"{VOICE_SECTION_HEADER} "):
            skipping_voice = True
            continue
        if skipping_voice:
            if stripped.startswith("## ") and stripped != VOICE_SECTION_HEADER:
                skipping_voice = False
                cleaned_lines.append(line)
            continue
        cleaned_lines.append(line)

    cleaned = "\n".join(cleaned_lines).strip()
    if not cleaned:
        return section
    return f"{cleaned}\n\n{section}"


def domain_focus_section(modifier: str | None) -> str:
    """Wrap a department persona overlay — domain focus only, never replaces Voice."""
    text = (modifier or "").strip()
    if not text:
        return ""
    return f"## Domain focus\n{text}"


def _integration_label(integration: str | None) -> str:
    raw = str(integration or "").strip()
    if not raw:
        return "that tool"
    try:
        from app.services.connector_semantic_registry import connector_display_name

        label = connector_display_name(raw)
    except Exception:  # noqa: BLE001 — copy only; never fail over a label
        label = ""
    return label or raw.replace("_", " ").title()


def _action_suffix(action: str | None) -> str:
    value = str(action or "").strip()
    if not value:
        return ""
    from app.services.user_facing_copy_guard import humanize_catalog_action_key

    human = humanize_catalog_action_key(value)
    if not human or human == value:
        return ""
    return f" ({human})"


def _apply_register(text: str, register: ConfidenceRegister | str | None) -> str:
    key = str(register or "certain").strip().lower()
    body = (text or "").strip()
    if not body:
        return body
    if key == "estimate" and not body.lower().startswith("estimate"):
        prefix = pick_expression("estimate_prefix") or HOUSE_PHRASING["estimate_prefix"]
        return f"{prefix} {body}"
    return body


def format_confidence_for_voice(
    value: float | None,
    *,
    source: str | None = None,
    is_estimate: bool = True,
) -> str:
    """Module C honesty through Module D — never emit an unlabeled confidence number."""
    from app.services.confidence_honesty import (
        CONFIDENCE_SOURCE_HEURISTIC,
        label_confidence,
    )

    labeled = label_confidence(
        value,
        source=source or CONFIDENCE_SOURCE_HEURISTIC,
        is_estimate=is_estimate,
    )
    conf = labeled.get("confidence")
    if conf is None:
        return format_operator_message("insufficient_info")
    detail = f"{float(conf):.0%} confidence"
    if labeled.get("confidence_is_estimate", True) or is_estimate:
        return format_operator_message("estimate", detail=detail)
    return detail


def format_operator_message(
    kind: str,
    *,
    confidence_register: ConfidenceRegister | str | None = None,
    allow_humor: bool = False,
    **ctx: Any,
) -> str:
    """Shared shaper for approval / error / notification / turn / canvas user strings.

    ``allow_humor`` is ignored (forced off) for governance/error/blocked kinds.
    ``confidence_register`` shapes estimate/blocked phrasing where applicable.
    Numeric ``confidence`` in ``ctx`` is always routed through Module C labeling.
    """
    key = str(kind or "").strip().lower()
    # Module C gate: a bare float in voice context must be labeled before emission.
    if "confidence" in ctx and isinstance(ctx.get("confidence"), (int, float)):
        return format_confidence_for_voice(
            float(ctx["confidence"]),
            source=str(ctx.get("confidence_source") or "") or None,
            is_estimate=bool(ctx.get("confidence_is_estimate", True)),
        )
    register = str(confidence_register or "").strip().lower() or None
    if register not in {None, "certain", "estimate", "blocked"}:
        register = "certain"
    # Default register by kind when caller omits it.
    if register is None:
        if key in {
            "tool_error",
            "canvas_write_blocked",
            "connector_connect_to_run",
            "blocked",
            "skipped_connector",
            "write_approval",
        }:
            register = "blocked"
        elif key in {"assumption_flag", "estimate"}:
            register = "estimate"
        else:
            register = "certain"

    flourish_ok = humor_permitted(kind=key, allow_humor=allow_humor)

    if key == "pending_plan_cancelled":
        return house_phrase("pending_plan_cancelled")

    if key == "house" or key == "house_phrase":
        phrase_key = str(ctx.get("phrase") or ctx.get("key") or "").strip()
        return house_phrase(phrase_key, **{k: v for k, v in ctx.items() if k not in {"phrase", "key"}})

    if key == "insufficient_info":
        return house_phrase("insufficient_info")

    if key == "assumption_flag":
        detail = str(ctx.get("detail") or "").strip()
        base = house_phrase("assumption_flag")
        return f"{base} {detail}".strip() if detail else base

    if key == "success_win":
        if flourish_ok:
            return house_phrase("success_win_light")
        return house_phrase("success_win")

    if key == "connector_connect_to_run":
        return house_phrase(
            "connector_connect_to_run",
            integration=_integration_label(ctx.get("integration")),
        )

    if key == "skipped_connector":
        return house_phrase(
            "skipped_connector",
            integration=_integration_label(ctx.get("integration")),
        )

    if key == "skipped_unsupported":
        return house_phrase("skipped_unsupported")

    if key == "no_executable_action":
        return house_phrase("no_executable_action")

    if key == "missing_parameters_header":
        return house_phrase("missing_parameters_header")

    if key == "canvas_write_blocked":
        # Excluded from expression range — governance precision.
        return HOUSE_PHRASING["canvas_write_blocked"]

    if key == "workflow_explain_fallback":
        return house_phrase(
            "workflow_explain_fallback",
            name=str(ctx.get("name") or "This workflow"),
            chain=str(ctx.get("chain") or "no steps"),
        )

    if key == "canvas_governed_write":
        return HOUSE_PHRASING["canvas_governed_write"]

    if key == "correction_ack":
        correction = str(ctx.get("correction") or ctx.get("value") or "your correction").strip()
        return house_phrase("correction_ack", correction=correction)

    if key == "blocked":
        blocker = str(ctx.get("blocker") or "This action cannot run.").strip()
        next_action = str(ctx.get("next_action") or "Fix the blocker, then retry.").strip()
        return house_phrase("blocked_generic", blocker=blocker, next_action=next_action)

    if key == "tool_error":
        code = str(ctx.get("error_code") or "").strip().lower()
        # Excluded codes stay on the fixed single template.
        if code in EXPRESSION_EXCLUDED or code == "write_approval_required":
            template = _TOOL_ERROR_TEMPLATES.get(code)
            if template:
                return template.format(
                    integration=_integration_label(ctx.get("integration")),
                    action_suffix=_action_suffix(ctx.get("action")),
                ).strip()
        bank_key = f"tool_error.{code}" if code else ""
        varied = pick_expression(
            bank_key,
            ctx={
                "integration": _integration_label(ctx.get("integration")),
                "action_suffix": _action_suffix(ctx.get("action")),
            },
        )
        if varied:
            return varied.strip()
        template = _TOOL_ERROR_TEMPLATES.get(code)
        if template:
            return template.format(
                integration=_integration_label(ctx.get("integration")),
                action_suffix=_action_suffix(ctx.get("action")),
            ).strip()
        # Never echo raw vendor error text to the user; it lives in the audit trail.
        if ctx.get("integration"):
            return f"That didn't work in {_integration_label(ctx.get('integration'))}."
        return "That didn't work."

    if key == "write_approval":
        # Governance — humor always off regardless of allow_humor.
        return _format_write_approval(**ctx)

    if key == "notification_run_title":
        status = str(ctx.get("status") or "").strip().lower()
        source = str(ctx.get("source") or "").strip().lower()
        if source == "chat_orch":
            if status == "failed":
                return "Orchestration run failed"
            if status == "cancelled":
                return "Orchestration run cancelled"
            if status == "flagged_for_review":
                return "Orchestration run flagged for review"
            return "Orchestration run completed"
        if source == "browser_extension":
            if status == "failed":
                return "Extension write failed"
            if status == "cancelled":
                return "Extension write cancelled"
            if status == "partial_success":
                return "Extension write finished with partial success"
            if status == "flagged_for_review":
                return "Extension write flagged for review"
            return "Extension write completed"
        if status == "failed":
            return "Workflow run failed"
        if status == "cancelled":
            return "Workflow run cancelled"
        if status == "partial_success":
            return "Workflow run finished with partial success"
        if status == "flagged_for_review":
            return "Workflow run flagged for review"
        return "Workflow run completed"

    if key == "notification_run_body":
        status = str(ctx.get("status") or "").strip().lower()
        explicit = str(ctx.get("body") or "").strip()
        if explicit:
            # Failures: reshape through blocked register unless already voiced.
            if status == "failed":
                lowered = explicit.lower()
                if is_voice_shaped_blocker(lowered):
                    return explicit[:2000]
                return house_phrase(
                    "blocked_generic",
                    blocker=explicit[:400],
                    next_action="Open the failed run, fix the blocker, then retry.",
                )[:2000]
            return explicit[:2000]
        error_summary = str(ctx.get("error_summary") or "").strip()
        if status == "failed":
            detail = error_summary or "Review the run details for step-level errors."
            lowered = detail.lower()
            if is_voice_shaped_blocker(lowered):
                return detail[:2000]
            return house_phrase(
                "blocked_generic",
                blocker=detail[:400],
                next_action="Open the failed run, fix the blocker, then retry.",
            )[:2000]
        if status == "cancelled":
            return (error_summary or "Run was cancelled.")[:2000]
        verified_summary = str(ctx.get("verified_summary") or "").strip()
        if verified_summary:
            return verified_summary[:2000]
        return f"Run finished with status {status or 'completed'}."

    if key == "audit_failure_summary":
        err = str(ctx.get("error_summary") or "execution failed").strip()
        lowered = err.lower()
        if is_voice_shaped_blocker(lowered) or lowered.startswith(("failed —", "failed -")):
            return err[:500]
        return f"Failed — {err}"[:500]

    if key == "failure_alert_title":
        label = str(ctx.get("label") or "workflow").strip() or "workflow"
        if ctx.get("repeated"):
            return f"Repeated {label} failures across workflows"[:200]
        return f"Observed {label} run failure"[:200]

    if key == "failure_alert_body":
        blocker = str(ctx.get("blocker") or ctx.get("error_summary") or "run failed").strip()
        count = ctx.get("failure_count")
        prefix = f"{count} related failures. " if isinstance(count, int) and count > 1 else ""
        return house_phrase(
            "blocked_generic",
            blocker=f"{prefix}{blocker}"[:400],
            next_action="Open the failed run, fix the blocker, then retry.",
        )[:1000]

    if key == "approval_needed_requester":
        label = str(ctx.get("label") or "This write").strip()
        return f"{label} is waiting for approval. Nothing changes until then."

    if key == "approval_needed_requester_title":
        return "Request sent for approval"

    if key == "estimate":
        detail = str(ctx.get("detail") or ctx.get("message") or "").strip()
        return _apply_register(detail or "signal is incomplete.", "estimate")

    raise ValueError(f"Unknown operator message kind: {kind}")


def format_outcome_digest(
    items: Sequence[OutcomeDigestItem | dict[str, Any]],
    *,
    title: str = "Executive Digest",
    period_label: str | None = None,
    allow_humor: bool = False,
) -> str:
    """Turn a batch of Module A outcomes into one human-readable digest.

    Fact-first Gravitre voice. Failures use the blocked register (blocker + next
    action). Clean windows may use the light success flourish when ``allow_humor``.
    """
    normalized = [coerce_outcome_digest_item(item) for item in (items or [])]
    header = [str(title or "Executive Digest").strip() or "Executive Digest"]
    if period_label:
        header.append(str(period_label).strip())

    if not normalized:
        return "\n".join(header + ["", "No terminal outcomes in this window."])

    completed = [i for i in normalized if i.status in {"completed", "partial_success"}]
    failed = [i for i in normalized if i.status == "failed"]
    cancelled = [i for i in normalized if i.status == "cancelled"]
    flagged = [i for i in normalized if i.status == "flagged_for_review"]
    other = [
        i
        for i in normalized
        if i.status
        not in {"completed", "partial_success", "failed", "cancelled", "flagged_for_review"}
    ]

    lines = list(header)
    lines.append("")
    lines.append(
        f"{len(completed)} completed · {len(failed)} failed · {len(cancelled)} cancelled"
        + (f" · {len(flagged)} flagged for review" if flagged else "")
        + (f" · {len(other)} other" if other else "")
        + "."
    )

    if failed:
        lines.append("")
        lines.append("Failures (blocked — fix these next):")
        for item in failed[:8]:
            src = f" [{item.source}]" if item.source else ""
            run = f" · run {item.run_id[:8]}" if item.run_id else ""
            lines.append(f"- {item.summary}{src}{run}")
        lines.append("Next: open the failed run, fix the blocker, then retry.")

    if flagged:
        lines.append("")
        lines.append("Flagged for review (not verified — inspect before trusting):")
        for item in flagged[:8]:
            src = f" [{item.source}]" if item.source else ""
            run = f" · run {item.run_id[:8]}" if item.run_id else ""
            lines.append(f"- {item.summary}{src}{run}")
        lines.append(
            "Next: open Activity, read the concrete finding, review records, then retry if needed."
        )

    if completed:
        lines.append("")
        lines.append("Completed:")
        for item in completed[:6]:
            label = "Verified" if item.verified else "Done"
            src = f" [{item.source}]" if item.source else ""
            lines.append(f"- {label}: {item.summary}{src}")

    if cancelled and not failed:
        lines.append("")
        lines.append(f"{len(cancelled)} run(s) cancelled — no retry needed unless you re-queue them.")

    if failed == [] and completed and humor_permitted(kind="success_win", allow_humor=allow_humor):
        lines.append("")
        lines.append(HOUSE_PHRASING["success_win_light"])
    elif failed == [] and completed:
        lines.append("")
        lines.append(HOUSE_PHRASING["success_win"])

    return "\n".join(lines).strip() + "\n"


def _format_email_send_approval(details: dict[str, Any]) -> str:
    """'Here's the email … Should I send it?' instead of a generic action card."""
    picked: dict[str, str] = {}
    rest: list[tuple[str, str]] = []
    for key, value in details.items():
        name = str(key).strip().lower()
        text = str(value or "").strip()
        if not text:
            continue
        if name in {"to", "recipient"}:
            picked["to"] = text
        elif name == "subject":
            picked["subject"] = text
        elif name in {"body", "message", "text"}:
            if text[-1] not in ".!?…\"'":
                text = f"{text}."
            picked["body"] = text
        else:
            rest.append((str(key), text))
    to = picked.get("to")
    lines = [f"Here's the email to {to}:" if to else "Here's the email:", ""]
    if picked.get("subject"):
        lines.append(f"- Subject: {picked['subject']}")
    if picked.get("body"):
        lines.append(f"- Message: {picked['body']}")
    for key, value in rest:
        lines.append(f"- {key}: {value}")
    lines.extend(["", "Should I send it? Say **yes**, or tell me what to change."])
    return "\n".join(lines)


def _format_write_approval(**ctx: Any) -> str:
    vendor = str(ctx.get("vendor") or "the connected app").strip()
    label = str(ctx.get("label") or "this action").strip()
    details = ctx.get("details") if isinstance(ctx.get("details"), dict) else {}
    list_name = str(ctx.get("list_name") or "").strip()
    invoke_action = str(ctx.get("invoke_action") or "").strip()
    is_list_create = bool(list_name) and "lists.create" in invoke_action

    if is_list_create:
        intro = f"I can create a contact list named **{list_name}** in {vendor}."
        if "segment" in label.lower():
            intro = (
                f"Apollo does not expose CRM segments over API the same way, "
                f"but I can create an equivalent contact list named **{list_name}**."
            )
        lines = [intro]
        for key, value in details.items():
            if str(key).lower() == "name":
                continue
            lines.append(f"- {key}: {value}")
        lines.extend(
            [
                "",
                "Reply **yes** to approve and create it, or say what to change "
                "(name, modality, or follow-up criteria to populate it).",
            ]
        )
        return "\n".join(lines)

    if invoke_action.endswith("messages.send") and invoke_action.split(".")[0] in {"gmail", "outlook"}:
        return _format_email_send_approval(details)

    lines = [f"I'll run this in {vendor}: **{label}**."]
    if details:
        lines.append("")
        for key, value in details.items():
            lines.append(f"- {key}: {value}")
    lines.extend(["", "Reply **yes** to approve, or say what to change."])
    return "\n".join(lines)


def tool_error_template(error_code: str) -> str | None:
    """Expose voice-owned tool error templates for the error formatter adapter."""
    return _TOOL_ERROR_TEMPLATES.get(str(error_code or "").strip().lower())
