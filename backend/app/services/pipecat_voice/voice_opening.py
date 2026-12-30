"""Says the opening the person asked for, on the connection they just opened, as one interruptible reply.

What to say comes from the shared inbox (``voice_opening_service``). The person speaking first always wins. A notice whose audio
never played is given back, so it can be said another time; what they did hear joins the conversation, typed or spoken.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from pipecat.frames.frames import LLMFullResponseEndFrame, LLMFullResponseStartFrame

from app.core.logging import get_logger
from app.services.voice_opening_service import VoiceOpening, opening_for, release_voice_opening

logger = get_logger(__name__)
_WAIT_S = 20.0  # For the browser to report that it is playing, and then for it to finish.
_LOOK_S = 0.1
_RECOVERY_S = 2.0


def _user_first(llm: Any) -> bool:
    """They are already talking or typing, another connection took over, or an earlier result or approval is owed first."""
    session = llm._voice_session()
    return bool(session is None or llm._superseded() or llm._turn_active or llm._user_turn_starts() or llm._recovery_line
                or getattr(session, "pending_approval", None) is not None
                or not getattr(session, "client_connected", True))


async def say_voice_opening(llm: Any, *, recovering: tuple[asyncio.Task[Any], ...] = ()) -> str | None:
    """Returns what was heard, or None. Never raises except when cancelled."""
    # Recovery finds out whether an unheard result or a write waiting for a "yes" is owed first. Not knowing means silence.
    if recovering and (await asyncio.wait(recovering, timeout=_RECOVERY_S))[1]:
        return None
    if llm._conversation_id and not llm._pending_known:
        return None  # It couldn't be read. A conversation without an id yet has nothing waiting.
    org_id, user_id = str(llm._org_id or ""), str(llm._user_id or "")
    if not org_id or not user_id or _user_first(llm):
        return None
    opening = await asyncio.to_thread(opening_for, llm._app_settings, org_id=org_id, user_id=user_id)
    if opening is None:
        return None
    heard = ""
    try:
        if not _user_first(llm):
            heard = await _say(llm, opening)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - Voice works without it
        logger.warning("voice opening not said org_id=%s error=%s", org_id, type(exc).__name__)
    finally:
        if not heard:
            await asyncio.shield(asyncio.to_thread(_give_back, llm._app_settings, org_id, user_id, opening))
    if heard:
        await _remember(llm, heard)
    return heard or None


async def _say(llm: Any, opening: VoiceOpening) -> str:
    session = llm._voice_session()
    reply_id = llm._reply_id = session.begin_reply()
    start, end = LLMFullResponseStartFrame(), LLMFullResponseEndFrame()
    for frame in (start, end):
        setattr(frame, "gravitre_reply_id", reply_id)
    await llm.push_frame(start)
    llm._tts_text_pending = False
    await llm._speak_narration_now(opening.text, kind="answer")
    if llm._reply_id == reply_id:
        await llm.push_frame(end)
    return await _heard(llm, reply_id, opening.text, opening.gist)


async def _heard(llm: Any, reply_id: int, text: str, gist: int) -> str:
    """What the browser says it played, once it finished or was cut off. Audio that was only sent doesn't count."""
    until = time.monotonic() + _WAIT_S
    while True:
        reply = llm._playback_tracker.reply(reply_id, create=False) if getattr(llm, "_playback_tracker", None) else None
        played = (reply.client_played_ms or 0.0) if reply else 0.0
        if reply and played and played + 250 >= reply.sent_audio_ms and not reply.client_interrupted and _finished(llm, reply_id):
            return text
        if (reply and reply.client_interrupted) or time.monotonic() >= until or _user_first(llm):
            heard = text[: reply.char_offset_for_played_ms(played)[0]].strip() if reply and played else ""
            return heard if len(heard) >= gist else ""
        await asyncio.sleep(_LOOK_S)


def _finished(llm: Any, reply_id: int) -> bool:
    """Audio may still be on its way during a short gap, so played-everything-sent isn't enough on its own."""
    return not getattr(llm._interrupt_reporter, "_bot_speaking", False) and llm._voice_session().reply_id == reply_id


def _give_back(settings: Any, org_id: str, user_id: str, opening: VoiceOpening) -> None:
    from app.workflows.repository import get_supabase_client

    try:
        release_voice_opening(get_supabase_client(settings), org_id=org_id, user_id=user_id, ids=opening.notification_ids)
    except Exception as exc:  # noqa: BLE001 - it stays unread in the inbox
        logger.warning("voice opening not given back org_id=%s error=%s", org_id, type(exc).__name__)


async def _remember(llm: Any, heard: str) -> None:
    """Kept in the conversation, so "why?" makes sense next, spoken or typed."""
    from app.routers.assistant import _persist_conversation_turn

    if not llm._conversation_id:
        return
    await llm._prepare_conversation("")
    await asyncio.to_thread(_persist_conversation_turn, llm._app_settings, org_id=llm._org_id, user_id=llm._user_id,
                            conversation_id=llm._conversation_id, user_text="", assistant_text=heard, tool_results=[], user_row_stored=True)
