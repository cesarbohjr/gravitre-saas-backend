"""Spoken readback of the governed Goal progress read (Core's ``assistant_objective_progress``).

Core's read keeps these apart (``docs/delivery/goal-progress-read-contract.md``):

* ``attributedToObjective``: verified in the source system and credited through a
  same-run durable receipt -> said as verified and credited;
* ``measurementsAwaitingVerification``: required measurements not decided yet
  -> "still being confirmed", never "done" or "improved" (pending is per
  measurement since Core 3974b89f; ``actionsAwaitingVerification`` is said
  only when an older read lacks the measurement count);
* ``measurementsClosedWithoutCredit``: decided with no credit -> final, never
  pending;
* ``verifiedWithoutReceipt``: real movement with no same-run receipt -> said as
  not credited to this goal;
* ``latestRun``: where the newest linked run stands -> never said as a result;
* ``current``: the independently measured metric -> where it stands, not what
  the goal caused; ``None`` is unknown, never zero.

This module turns one tool output into one spoken line by those rules and
nothing else: it never adds the states together and never speaks one as
another. It speaks only a read made in this conversation, with a turn bound to
it, as it arrives on this turn's tool stream; anything else (another
conversation, no turn, a malformed payload) is silence, so an earlier turn's
numbers are never replayed. A refusal is spoken from Core's own copy, which
carries no numbers.
"""
from __future__ import annotations

import re
from typing import Any

from app.services.objective_revision_copy import SPOKEN_EXPLANATIONS

GOAL_PROGRESS_TOOL_KEYS = frozenset({"assistantobjectiveprogress", "getobjectiveprogress", "objectiveprogress"})


def is_goal_progress_tool(tool_name: str) -> bool:
    return re.sub(r"[^a-z]", "", (tool_name or "").lower()) in GOAL_PROGRESS_TOOL_KEYS


def _unwrap(output: Any) -> tuple[dict[str, Any] | None, bool]:
    """The read's result and whether the envelope reported success."""
    if not isinstance(output, dict):
        return None, False
    result = output.get("result")
    if isinstance(result, dict):
        return result, output.get("success") is True and not output.get("error")
    # A bare result (no ToolRegistry envelope).
    return output, not output.get("error")


def _number(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


# Units Core's metric definitions give that are said after the number. Others
# (count, ratio, score, currency, ...) stay a bare number, as before.
_SPOKEN_UNITS = {"percent": ("percent", "percent"), "minutes": ("minute", "minutes"), "days": ("day", "days")}


def _metric_unit(result: dict[str, Any], metric_key: Any) -> str | None:
    """The unit Core's read gives for the Goal's own metric, from ``metrics``."""
    for entry in result.get("metrics") or []:
        if isinstance(entry, dict) and entry.get("metricKey") == metric_key:
            unit = entry.get("unit")
            return unit if isinstance(unit, str) and unit in _SPOKEN_UNITS else None
    return None


def _measured(value: Any, unit: str | None) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if unit == "percent":
        # One decimal, as the Web headline shows it ("66.7%").
        text = f"{value:,.1f}".rstrip("0").rstrip(".")
    else:
        text = _number(value)
    if unit is None:
        return text
    singular, plural = _SPOKEN_UNITS[unit]
    return f"{text} {singular if unit != 'percent' and float(value) == 1 else plural}"


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _metric_words(metric_key: Any) -> str:
    words = re.sub(r"[_\-]+", " ", str(metric_key or "")).strip()
    words = re.sub(r"\bsla\b", "SLA", words, flags=re.IGNORECASE)
    return words or "this metric"


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _run_line(run: Any) -> str | None:
    """Where the newest run stands. A finished run is not said as a result."""
    if not isinstance(run, dict):
        return None
    status, approval = run.get("status"), run.get("approvalStatus")
    if approval == "rejected":
        return "Its latest run was not approved."
    if status == "pending_approval":
        return "Its latest run is waiting for approval."
    stop = run.get("stopReason")
    if isinstance(stop, dict) and isinstance(stop.get("message"), str) and stop["message"]:
        return f"Its latest run {'was approved but ' if approval == 'approved' else ''}didn't finish. {stop['message']}"
    if status == "awaiting_approval":
        return "Its latest run is paused until someone approves the next step."
    said = {"completed": "has finished", "running": "is still running", "failed": "failed", "paused": "is paused",
            "cancelled": "was cancelled", "partial_success": "only partly finished", "queued": "is waiting to start",
            "waiting_on_app": "is waiting for the connected app to answer", "verifying": "is checking the result in the connected app",
            "verification_inconclusive": "ended without confirming its result, so check whether the change was made before you run it again",
            "flagged_for_review": "needs a person to review it"}.get(str(run.get("stage") or status))
    if said is None:
        return None
    return f"Its latest run was approved and {said}." if approval == "approved" else f"Its latest run {said}."


def _is_bound_here(result: dict[str, Any], conversation_id: str | None) -> bool:
    from app.services.objective_progress_read import progress_read_is_current

    scope = result.get("scope") if isinstance(result.get("scope"), dict) else {}
    turn = str(scope.get("turnId") or "").strip()
    conversation = str(conversation_id or "").strip()
    if not turn or not conversation:
        return False
    # The read arrived on this turn's own tool stream, so its turn is this
    # turn; Core's check then binds it to this conversation as well.
    return progress_read_is_current(result, conversation_id=conversation, turn_id=turn)


def render_goal_progress(output: Any, *, conversation_id: str | None) -> str | None:
    """One spoken line for a Goal progress read, or ``None`` to stay silent."""
    result, ok = _unwrap(output)
    if result is None:
        return None
    if not ok or result.get("error"):
        if result.get("refusal"):
            message = str(result.get("error") or "").strip()
            return message or "I can't read that goal's progress here."
        return None
    scope = result.get("scope") if isinstance(result.get("scope"), dict) else {}
    if str(scope.get("conversationId") or "") != str(conversation_id or "") or not str(scope.get("turnId") or ""):
        return None
    if isinstance(result.get("objectives"), list):
        names = [str(o.get("statement") or "").strip() for o in result["objectives"] if isinstance(o, dict)]
        n = len(names)
        if n == 0:
            return "There are no goals I can read in this workspace."
        named = [name for name in names if name]
        line = f"There {_plural(n, 'is', 'are')} {n} {_plural(n, 'goal', 'goals')} I can read here"
        if named and len(named) == n and n <= 3:
            listed = named[0] if n == 1 else ", ".join(named[:-1]) + f" and {named[-1]}"
            return f"{line}: {listed}."
        return f"{line}."
    if not _is_bound_here(result, conversation_id):
        return None

    if isinstance(counted := result.get("countedFromBriefing"), dict):
        # Counted over the list a business briefing kept, and said in the words the Goal page shows.
        told, goal = str(counted.get("text") or "").strip(), str(result.get("statement") or "").strip().rstrip(".")
        return (f"On {goal}: {told}" if goal else told) or None if told else None

    metric = _metric_words(result.get("metricKey"))
    parts: list[str] = [line for line in [_run_line(result.get("latestRun"))] if line]
    before_results = len(parts)
    credited = result.get("attributedToObjective") if isinstance(result.get("attributedToObjective"), dict) else {}
    # Only the goal's own metric is said as its result. Other credited keys
    # (a run also credits e.g. time-to-resolve) are not this goal's measure.
    from app.outcome_packs.monetary import currency_code
    key = result.get("metricKey")
    currencies = result.get("attributedCurrencies") if isinstance(result.get("attributedCurrencies"), dict) else {}
    unavailable = result.get("attributionUnavailable") if isinstance(result.get("attributionUnavailable"), dict) else {}
    own = _number(credited.get(key))
    currency = currency_code(currencies.get(key))
    if key in unavailable:
        parts.append(f"A combined verified total for {metric} is unavailable.")
    elif own is not None and credited.get(key):
        amount = f"{own} {currency}" if currency else own
        parts.append(f"Verified and credited to this goal: {amount} {metric}.")
    elif any(_number(v) is not None and v for v in credited.values()):
        parts.append(f"Verified results were credited to this goal, but none yet in {metric}.")
    pending_measurements = _count(result.get("measurementsAwaitingVerification"))
    if pending_measurements is not None:
        # Core 3974b89f: pending is per measurement. One action can be credited
        # on one metric and still owe another, so measurements are said, never
        # actions: a count of actions beside a credit sounds like more actions.
        if pending_measurements > 0:
            parts.append(
                f"{pending_measurements} {_plural(pending_measurements, 'measurement is', 'measurements are')} "
                f"still being confirmed, so I'm not counting {_plural(pending_measurements, 'it', 'them')} yet."
            )
    else:
        pending = _count(result.get("actionsAwaitingVerification"))
        if pending:
            parts.append(
                f"{pending} {_plural(pending, 'action is', 'actions are')} still being confirmed, "
                f"so I'm not counting {_plural(pending, 'it', 'them')} yet."
            )
    closed = _count(result.get("measurementsClosedWithoutCredit"))
    if closed:
        parts.append(
            f"{closed} {_plural(closed, 'measurement', 'measurements')} closed without credit, "
            f"and that's final."
        )
    uncredited = result.get("verifiedWithoutReceipt")
    if isinstance(uncredited, int) and not isinstance(uncredited, bool) and uncredited > 0:
        changes = _plural(uncredited, "change isn't", "changes aren't")
        parts.append(
            f"{uncredited} verified {changes} credited to this goal, "
            f"because no receipt from this goal's run backs {_plural(uncredited, 'it', 'them')}."
        )
    if len(parts) == before_results:
        parts.append("Nothing has been verified for this goal yet.")
    unit = _metric_unit(result, result.get("metricKey"))
    current = _measured(result.get("current"), unit)
    if current is None:
        parts.append(f"I don't have an independent measurement of {metric} yet.")
    else:
        target = _measured(result.get("target"), unit)
        if "currentCurrency" in result:
            current_currency = currency_code(result.get("currentCurrency"))
            target_currency = currency_code(result.get("targetCurrency"))
            if current_currency is None:
                parts.append(f"I don't have a currency-qualified independent measurement of {metric} yet.")
                current = None
            else:
                current = f"{current} {current_currency}"
                target = f"{target} {target_currency}" if target is not None and target_currency == current_currency else None
        if current is not None:
            against = f", against a target of {target}" if target is not None else ""
            parts.append(f"Measured independently, {metric} stands at {current}{against}.")
    # Keep the current turn's saved reason separate from the measured result.
    explanation = result.get("planRevisionExplanation")
    if isinstance(explanation, str) and explanation in SPOKEN_EXPLANATIONS:
        parts.append(explanation)
    statement = str(result.get("statement") or "").strip()
    lead = f"On {statement.rstrip('.')}: " if statement else ""
    return lead + " ".join(parts)
