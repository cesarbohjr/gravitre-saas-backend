"""A spoken request asked again is answered again, in full.

Nothing a voice reply said is on a screen, so "it's in my previous message"
is never an answer. Live reconnect re-asks still got that reply even with a
system-prompt rule against it, because the earlier answer sat in the model's
history. For this turn only, the model's view of history leaves out the
earlier answers to the same request; durable history is untouched.
"""
from __future__ import annotations

from typing import Any

from app.services.gravitre_voice import is_repeated_request, same_spoken_request

# Short replies and commands ("yes", "send it to Dana") repeat by nature and
# drive approvals: their earlier read-backs must stay visible, so only a
# content-sized request counts as a repeat here.
MIN_REPEAT_WORDS = 6


def is_spoken_repeat(user_text: str, history: list[dict[str, Any]] | None) -> bool:
    return len((user_text or "").split()) >= MIN_REPEAT_WORDS and is_repeated_request(user_text, history)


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
            continue
        out.append(message)
    return out
