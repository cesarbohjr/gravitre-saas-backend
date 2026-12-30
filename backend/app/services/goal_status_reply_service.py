"""A plain "How is my goal ... doing?" is answered from the Goal's own record, with no model call.

The read is the one the assistant's Goal tool makes, so the asker's membership and the Goal's workspace and
environment are checked again each time, and nothing is remembered. The words are Voice's, so Chat and Voice say
the same thing. A question that asks for anything more, or that doesn't name exactly one Goal the asker may read,
is left to the model.
"""
from __future__ import annotations

import re
from typing import Any

from app.services.assistant_goal_start import as_said
from app.services.objective_progress_read import _LIST_LIMIT

_OPENING = r"(?:(?:hey|hi|hello|ok|okay|so|please)[,!.]?\s+)*"
_WHOSE = r"(?:my|our|the)\s+(?:goal|objective)"
_ENDING = r"(?:\s+(?:right now|now|today|so far|at the moment|please))*\s*[?.!]*"
_ASKED = (
    re.compile(rf"{_OPENING}how(?:'s|\s+is)\s+{_WHOSE}(?P<name>\s.+?)?\s+(?:doing|going|progressing|coming along|looking){_ENDING}", re.I | re.S),
    re.compile(
        rf"{_OPENING}(?:what(?:'s|\s+is)|show me|tell me|give me)\s+the\s+(?:status|progress)\s+(?:of|on|for)\s+{_WHOSE}(?P<name>\s.+?)?{_ENDING}",
        re.I | re.S),
)
_LONGEST = 600


def _plain(text: Any) -> str:
    """Case, quotes, spacing and closing punctuation don't make it another Goal."""
    words = re.sub(r"[\"'“”‘’`]", "", as_said(text)).casefold()
    return " ".join(words.split()).strip(" .!?:,")


def goal_asked_about(message: str) -> str | None:
    """The Goal's name as asked, "" when the question names none, or None when this isn't such a question."""
    text = str(message or "").replace("’", "'").strip()
    if not text or len(text) > _LONGEST:
        return None
    for form in _ASKED:
        if asked := form.fullmatch(text):
            return _plain(asked["name"])
    return None


def _the_one(listed: list[dict[str, Any]], name: str) -> str | None:
    """The only Goal with exactly this name; with no name, the only Goal there is. Otherwise nobody can say which."""
    def named(goal: dict[str, Any]) -> bool:
        said = _plain(goal.get("statement"))
        return bool(said) and name in (said, f"to {said}", f"of {said}", f"for {said}")

    if len(listed) >= _LIST_LIMIT:
        return None  # The list was cut short, so another Goal may have this name.
    fits = [goal for goal in listed if not name or named(goal)]
    return str(fits[0].get("objectiveId") or "") or None if len(fits) == 1 else None


def _next_step(progress: dict[str, Any]) -> str:
    run = progress.get("latestRun")
    waiting = isinstance(run, dict) and run.get("status") in ("pending_approval", "awaiting_approval") and run.get("approvalStatus") != "rejected"
    return " It's on the Approvals page." if waiting else ""


def goal_status_answer(message: str, *, client: Any, org_id: str, user_id: str | None, conversation_id: str | None,
                       turn_id: str | None, environment_name: str, spoken: bool) -> tuple[str, dict[str, Any]] | None:
    """What to say, and the read it says it from. None leaves the turn to the model."""
    name = goal_asked_about(message)
    if name is None or not (org_id and user_id and conversation_id and turn_id):
        return None
    from app.services.objective_progress_read import assistant_objective_progress
    from app.services.pipecat_voice.voice_goal_readback import render_goal_progress

    def read(objective_id: str | None) -> dict[str, Any]:
        return assistant_objective_progress(client, org_id=org_id, environment_name=environment_name, actor_id=user_id,
                                            conversation_id=conversation_id, turn_id=turn_id, objective_id=objective_id)

    chosen = _the_one(read(None).get("objectives") or [], name)
    if chosen is None:
        return None
    progress = read(chosen)
    if progress.get("error"):
        return None
    said = render_goal_progress(progress, conversation_id=conversation_id)
    if not said:
        return None
    return (said if spoken else said + _next_step(progress)), progress
