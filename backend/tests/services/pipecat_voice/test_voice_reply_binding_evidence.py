"""VS03: audio credited to a reply without its generation stamp is not verified evidence.

The live pipeline stamps every outbound frame (ReplyAudioStampProcessor) before
the playback taps. The tracker still credits an unstamped frame to the last
stamped or the current reply, for compatibility, but that credit is labelled
unverified, so it can never qualify a reply's audio or prove a cut.
"""
from __future__ import annotations

import pytest
from pipecat.frames.frames import LLMFullResponseStartFrame, TTSAudioRawFrame
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.asyncio.task_manager import TaskManager
from pipecat.utils.base_object import BaseObject

from app.services.pipecat_voice.json_audio_serializer import (
    REPLY_ID_ATTR,
    ReplyAudioStampProcessor,
)
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession
from app.services.pipecat_voice.voice_reply_playback import (
    ANSWER,
    AUDIO_REPLY_ID_ATTR,
    VoicePlaybackTracker,
    disconnect_heard_offset,
)

RATE = 24000


def _audio_ms(ms: float, reply_id: int | None = None) -> TTSAudioRawFrame:
    frame = TTSAudioRawFrame(b"\x00\x00" * int(RATE * ms / 1000), RATE, 1)
    if reply_id is not None:
        setattr(frame, AUDIO_REPLY_ID_ATTR, reply_id)
    return frame


def _tracker(current: int) -> VoicePlaybackTracker:
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: current)
    tracker.note_assistant_text("Revenue was up twelve percent.", ANSWER, reply_id=current)
    return tracker


def test_stamped_audio_is_verified():
    tracker = _tracker(3)
    tracker.note_audio_frame(_audio_ms(400, reply_id=3))
    tracker.note_generated_audio_frame(_audio_ms(400, reply_id=3))
    reply = tracker.reply(3, create=False)
    assert reply.audio_binding == "verified"
    assert reply.unbound_sent_audio_ms == 0 and reply.unbound_generated_audio_ms == 0


def test_no_audio_has_no_binding():
    reply = _tracker(3).reply(3, create=False)
    assert reply.audio_binding == "none"


def test_unstamped_audio_on_the_current_reply_fallback_is_unverified():
    tracker = _tracker(3)
    tracker.note_audio_frame(_audio_ms(400))
    reply = tracker.reply(3, create=False)
    # Compatibility accounting is kept...
    assert round(reply.sent_audio_ms) == 400
    # ...but it is labelled as such and cannot qualify the reply.
    assert round(reply.unbound_sent_audio_ms) == 400
    assert reply.audio_binding == "unverified"


def test_unstamped_audio_after_a_stamped_frame_is_unverified_too():
    # The sticky last-stamped id is a guess for an unstamped frame, not a binding.
    tracker = _tracker(3)
    tracker.note_audio_frame(_audio_ms(200, reply_id=3))
    tracker.note_audio_frame(_audio_ms(100))
    reply = tracker.reply(3, create=False)
    assert round(reply.sent_audio_ms) == 300
    assert round(reply.unbound_sent_audio_ms) == 100
    assert reply.audio_binding == "unverified"


def test_unstamped_generated_audio_is_unverified():
    tracker = _tracker(3)
    tracker.note_generated_audio_frame(_audio_ms(250))
    reply = tracker.reply(3, create=False)
    assert round(reply.unbound_generated_audio_ms) == 250
    assert reply.audio_binding == "unverified"


def test_disconnect_evidence_names_the_binding():
    tracker = _tracker(3)
    tracker.note_audio_frame(_audio_ms(400))
    _offset, meta = disconnect_heard_offset(tracker.reply(3, create=False))
    assert meta["audio_binding"] == "unverified"
    assert meta["heard_source"] == "unknown"

    stamped = _tracker(4)
    stamped.note_audio_frame(_audio_ms(400, reply_id=4))
    _offset, meta = disconnect_heard_offset(stamped.reply(4, create=False))
    assert meta["audio_binding"] == "verified"



@pytest.mark.asyncio
async def test_audio_through_the_live_stamp_processor_is_verified():
    session = VoicePipelineSession()
    rid = session.begin_reply()
    stamp = ReplyAudioStampProcessor(voice_session=session)
    await BaseObject.setup(stamp, TaskManager())
    out: list = []

    async def _push(frame, direction=FrameDirection.DOWNSTREAM):
        out.append(frame)

    stamp.push_frame = _push  # type: ignore[method-assign]
    start = LLMFullResponseStartFrame()
    setattr(start, REPLY_ID_ATTR, rid)
    await stamp.process_frame(start, FrameDirection.DOWNSTREAM)
    await stamp.process_frame(_audio_ms(300), FrameDirection.DOWNSTREAM)

    tracker = VoicePlaybackTracker(reply_id_getter=lambda: rid)
    tracker.note_assistant_text("Revenue was up.", ANSWER, reply_id=rid)
    for frame in out:
        if isinstance(frame, TTSAudioRawFrame):
            tracker.note_audio_frame(frame)
    reply = tracker.reply(rid, create=False)
    assert round(reply.sent_audio_ms) == 300
    assert reply.audio_binding == "verified"
