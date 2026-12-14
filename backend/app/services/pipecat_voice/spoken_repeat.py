"""A spoken request asked again is answered again, in full.

Nothing a voice reply said is on a screen, so "it's in my previous message"
is never an answer. Live reconnect re-asks still got that reply even with a
system-prompt rule against it, because the earlier answer sat in the model's
history. For this turn only, the model's view of history leaves out the
earlier answers to the same request; durable history is untouched.
"""
from __future__ import annotations

import re
from typing import Any

from app.services.conversational_planning_engine import is_direct_connector_write_intent
from app.services.gravitre_voice import is_repeated_request, same_spoken_request

# Short replies and commands ("yes", "send it to Dana") repeat by nature and
# drive approvals: their earlier read-backs must stay visible, so only a
# content-sized request counts as a repeat here.
MIN_REPEAT_WORDS = 6


# Only a request for content to be said (not done) qualifies: an allow-list,
# so anything else, including every action, keeps its full history.
_CONTENT_REQUEST = re.compile(
    r"^\s*(?:(?:please|can you|could you|would you|ok(?:ay)?|so)\s+)*"
    r"(?:rewrite|rephrase|reword|draft|summari[sz]e|explain|describe|translate|polish|"
    r"shorten|tighten|simplify|tell me|give me (?:a|an|the|some)|what(?:'s| is| are| was| were)|"
    r"how (?:do|does|did|can|should))\b",
    re.IGNORECASE,
)
# An earlier reply that asked for approval, reported an action, or refused is
# never hidden: the brain must see it to avoid planning the same step again.
# Matched on how such replies are phrased (first person, a leading "Done" /
# "Sorry", a question offering the step), not on words a content answer can
# contain ("we can't wait to have you", "the note we sent").
_PAST = (
    r"(?:sent|scheduled|created|updated|deleted|removed|saved|posted|booked|submitted|"
    r"completed|queued|marked|moved|archived|shared|forwarded|published|cancel(?:l)?ed|"
    r"approved|paid|added|emailed|texted|messaged|replied|invited|filed|closed|merged|"
    r"assigned|uploaded|logged|notified|ordered|drafted|done)"
)
_PRESENT = (
    r"(?:send|schedule|create|update|delete|remove|save|post|book|submit|queue|mark|move|"
    r"archive|share|forward|publish|cancel|approve|pay|add|email|text|message|reply|invite|"
    r"file|close|merge|assign|upload|log|notify|order)"
)
_KEEP_REPLY = re.compile(
    "|".join((
        # A leading outcome: "Done.", "Sorry, ...", "Sent the invoice to Dana."
        r"^\s*(?:(?:okay|ok|alright|all right|great|sure),?\s*)?(?:done|sorry|all set|got it|"
        + _PAST + r")\b",
        # A question offering the step, or asking for approval.
        r"\b(?:shall|should|can|may) i\b|\b(?:want|like) me to\b|\bdo you want me\b",
        r"\b(?:confirm|approve|approval|go ahead)\b|\bready to " + _PRESENT + r"\b",
        # "I" as the subject, in the same clause: "I emailed Dana", "I've drafted it and sent it".
        r"\bi(?:'ve|'ll|'d)?\b[^.!?;]{0,40}?\b" + _PAST + r"\b",
        # Outcomes without a subject: "it's been scheduled", "Okay, it's sent", "that's done".
        r"\b(?:it|that|this|everything)(?:'s| is| has| was| got)(?: (?:been|now|all|already))* " + _PAST + r"\b",
        r"\b(?:has|have|was|were|is|are) (?:been |now |already )*" + _PAST + r"\b",
        r"\balready (?:did|done|took care|handled)\b",
        # Refusals and failures.
        (
            r"\bi (?:can't|cannot|can not|won't|am unable|'m unable|am not able|'m not able|"
            r"don't have (?:access|permission))\b"
        ),
        r"\b(?:couldn't|could not|wasn't able|was not able|weren't able|failed to|unable to)\b",
        r"\b(?:it|that|this|which|everything|the \w+)(?:'s| is| has| was)?(?: just| already)? failed\b",
        r"\bon (?:its|their) way\b",
        r"\bnot (?:something|anything) i can\b|\bnot allowed\b|\b(?:declin|refus)\w*",
    )),
    re.IGNORECASE,
)


# An action verb anywhere ("draft it and send it") makes it not a content request.
_ACTION_VERB = re.compile(
    r"\b(?:send|post|schedule|book|create|update|delete|remove|cancel|approve|submit|pay|"
    r"assign|mark|archive|invite|share|forward|publish|save|file|close|merge|move|"
    r"(?:and|then)\s+(?:email|text|message|reply))\b",
    re.IGNORECASE,
)


def is_content_request(user_text: str) -> bool:
    text = user_text or ""
    return (
        bool(_CONTENT_REQUEST.search(text))
        and not _ACTION_VERB.search(text)
        and not is_direct_connector_write_intent(text)
    )


def is_spoken_repeat(user_text: str, history: list[dict[str, Any]] | None) -> bool:
    return (
        len((user_text or "").split()) >= MIN_REPEAT_WORDS
        and is_content_request(user_text)
        and is_repeated_request(user_text, history)
    )


def without_answers_to_repeat(user_text: str, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """History with the assistant replies to earlier asks of this request removed.

    The earlier user messages stay, so the repeat is still visible; everything
    else (other requests and their answers) is kept in order.
    """
    out: list[dict[str, Any]] = []
    answering_repeat = False
    for message in history:
        role = message.get("role") if isinstance(message, dict) else None
        if role == "user":
            content = message.get("content")
            answering_repeat = isinstance(content, str) and same_spoken_request(content, user_text)
        elif role == "assistant" and answering_repeat:
            content = message.get("content")
            if isinstance(content, str) and content.strip() and not _KEEP_REPLY.search(content):
                continue  # a content answer, said before: answered again now
        out.append(message)
    return out
