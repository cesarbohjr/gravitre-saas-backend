"""What was already said at the start of a turn stays at the start of its saved answer, whichever way the turn then ends."""
from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import replace
from functools import wraps
from typing import Any

from app.operators.stream_events import AssistantStreamComplete


def keeps_what_was_said_first(turn: Callable[..., AsyncIterator[Any]]) -> Callable[..., AsyncIterator[Any]]:
    @wraps(turn)
    async def told(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        said: tuple[str, dict[str, Any]] | None = None
        async with aclosing(turn(*args, **kwargs)) as events:
            async for event in events:
                if isinstance(event, AssistantStreamComplete):
                    if said:
                        text, read = said
                        rest = (event.full_content or "").strip()
                        event = replace(event, full_content=f"{text}\n\n{rest}" if rest else text, tool_results=[read, *(event.tool_results or [])])
                else:
                    said = getattr(event, "said_first", None) or said
                yield event

    return told


def told_this_turn(history: Any) -> str:
    """For the model: what the person has just been told, so that it goes on from there."""
    last = history[-1] if isinstance(history, list) and history else None
    if not isinstance(last, dict) or not last.get("said_this_turn"):
        return ""
    return ("ALREADY TOLD THEM, a moment ago, from the Goal's record as it is now:\n"
            f"{last.get('content')}\nDon't repeat it or read it again. Go on with the rest of what they asked.")
