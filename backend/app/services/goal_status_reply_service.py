"""A plain "How is my goal ... doing?" is answered from the Goal's own record, with no model call.

The read is the one the assistant's Goal tool makes, so the asker's membership and the Goal's workspace and
environment are checked again each time, and nothing is remembered. The words are Voice's, so Chat and Voice say
the same thing. A question that asks for anything more, or that doesn't name exactly one Goal the asker may read,
is left to the model.

When such a question opens a message that goes on to ask for more ("... doing? Check our documents too."), what the
record says is said at once and the model answers the rest, so nobody waits for the documents to hear what is known.
"""
from __future__ import annotations

import re
from typing import Any

from app.services.assistant_goal_start import as_said
from app.services.objective_progress_read import _LIST_LIMIT

_OPENING = r"(?:(?:hey|hi|hello|ok|okay|so|please)[,!.]?\s+)*"
_WHOSE = r"(?:my|our|the)\s+(?:goal|objective)"
# A recogniser writes the breath before a name as a comma, a colon or even the end of a question. The name must still be a saved Goal's, exactly.
_NAME = r"(?P<name>[,:?.]?\s.+?)"
_ENDING = r"(?:\s+(?:right now|now|today|so far|at the moment|please))*\s*[?.!]*"
_ASKED = (
    re.compile(rf"{_OPENING}how(?:'s|\s+is)\s+{_WHOSE}{_NAME}?\s+(?:doing|going|progressing|coming along|looking){_ENDING}", re.I | re.S),
    re.compile(
        rf"{_OPENING}(?:what(?:'s|\s+is)|show me|tell me|give me)\s+the\s+(?:status|progress)\s+(?:of|on|for)\s+{_WHOSE}{_NAME}?{_ENDING}",
        re.I | re.S),
)
_LONGEST = 600
_NAMES_ONE = re.compile(r"\b(?:goal|objective) (?:(?:to|of|for|called|named) )?")
# After the name, only how it is doing, so a longer name isn't taken for the shorter one saved.
_THEN = r"(?:$| (?:doing|going|progressing|coming along|looking|on track|at risk|behind)\b(?! (?:and(?! (?:why|what)\b)|or|but|in|for|than|with|versus|vs|compared|against|like|as)\b))"
_MORE_THAN_ONE = re.compile(r"\b(?:goals|objectives|others?|another|else|not|besides|except|instead|both|all|every|each|which|than|or|any|anything|everything|(?:what|how) about)\b")


def _in_words(text: Any) -> str:
    return " ".join(re.findall(r"[^\W_]+", as_said(text).casefold()))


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


# What follows may take the question back, widen it, or ask for something to be done. Then nothing is said ahead of the model.
_NOT_SIMPLY_MORE = re.compile(
    r"\b(?:no|don't|actually|sorry|never ?mind|wait|hold on|scratch|mean|meant|rather|unless|if|one|goal|objective|"
    r"start|run|launch|begin|cancel|stop|pause|resume|retry|approve|reject|send|email|post|create|make|add|update|change|set|delete|remove|assign|"
    r"yes|yep|yeah|go ahead|do it|confirm|close|book|schedule|reply|respond|move|merge|notify|call|message|invite|share|mark|resolve|escalate|refund|pay|file|submit|"
    r"publish|open|turn|switch|remind|apply|fix|execute|deploy|restart|reopen|sign|buy|order|fill)\b", re.I)
# And each sentence of it must itself ask or look something up, so a request in words nobody listed isn't passed over either.
_LOOKS_UP = re.compile(
    r"(?:(?:and|also|then|please|now|can you|could you|would you)[, ]+)*(?:check(?! (?:\w+ )?(?:off|out|in)\b)|look|search|see|read|find|review|show|tell me|list|compare|include|explain|summari[sz]e|"
    r"what|what's|why|when|who|who's|where|how|how's|which|is|are|was|were|has|have|does|do|did)\b", re.I)


def goal_asked_first(message: str) -> str | None:
    """The opening question, when it is a plain one about a Goal and the message then simply asks for more."""
    text = str(message or "").replace("’", "'").strip()
    if len(text) > _LONGEST:
        return None
    for end in re.finditer(r"[?.!]+(?=\s+\S)", text):
        first, rest = text[:end.end()], text[end.end():]
        if goal_asked_about(first) is not None:
            asks = [part.strip() for part in re.split(r"[?.!;\n]+", rest) if re.search(r"\w", part)]
            if all(map(_LOOKS_UP.match, asks)) and not _NOT_SIMPLY_MORE.search(rest) and not _MORE_THAN_ONE.search(_in_words(rest)):
                return first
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


def goal_named_in(message: str, *, client: Any, org_id: str, user_id: str | None, conversation_id: str | None,
                  turn_id: str | None, environment_name: str) -> str | None:
    """The ID of the one Goal the message names in full, right after "goal" or "objective". None when it isn't certain.

    For a Goal read the model asked for without saying which one: this saves asking it again only to copy the ID out
    of the list. It is no answer and no permission. The read that follows checks both again.
    """
    text = _in_words(message)
    if not (_NAMES_ONE.search(text) and not _MORE_THAN_ONE.search(text) and org_id and user_id and turn_id):
        return None
    from app.services.objective_progress_read import assistant_objective_progress

    listed = assistant_objective_progress(client, org_id=org_id, environment_name=environment_name, actor_id=user_id,
                                          conversation_id=conversation_id, turn_id=turn_id, objective_id=None).get("objectives") or []
    if len(listed) >= _LIST_LIMIT:
        return None
    named = [(goal, said) for goal in listed if (said := _in_words(goal.get("statement"))) and f" {said} " in f" {text} "]
    if len(named) != 1 or not re.search(f"{_NAMES_ONE.pattern}{re.escape(named[0][1])}{_THEN}", text):
        return None
    return str(named[0][0].get("objectiveId") or "") or None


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
