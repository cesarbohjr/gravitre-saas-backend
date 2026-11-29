"""Strict provider context ownership and transport fencing (no vendor calls)."""
import pytest
from pipecat.frames.frames import LLMFullResponseStartFrame, TTSAudioRawFrame, InterruptionFrame
from pipecat.processors.frame_processor import FrameDirection
from app.services.pipecat_voice.tts_generation_binding import install_generation_binding
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession
from app.services.pipecat_voice.json_audio_serializer import GravitreJsonAudioSerializer, reply_audio_mark

class Adapter:
    async def process_frame(self, frame, direction):
        await self.on_turn_context_created(frame.context)
    async def on_turn_context_created(self, context_id):
        assert context_id in self.session.audio_context_replies

@pytest.mark.asyncio
async def test_creation_precedes_provider_hook_and_cannot_rebind():
    session = VoicePipelineSession()
    tts = Adapter()
    tts.session = session
    install_generation_binding(tts, session)
    frame = LLMFullResponseStartFrame()
    frame.context = "old"
    frame.gravitre_reply_id = session.begin_reply()
    await tts.process_frame(frame, FrameDirection.DOWNSTREAM)
    session.cancel_reply_audio()
    frame.gravitre_reply_id = session.begin_reply()
    with pytest.raises(RuntimeError, match="ownership conflict"):
        await tts.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert session.audio_context_replies == {"old": 1}
    frame.context = "new"
    await tts.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert session.audio_context_replies["new"] == 2

@pytest.mark.asyncio
async def test_strict_serializer_fences_unmarked_cancelled_and_malformed_audio():
    session = VoicePipelineSession()
    ser = GravitreJsonAudioSerializer(session=session)
    ser._strict_generation = True
    audio = TTSAudioRawFrame(b"\x00\x01"*160, 16000, 1)
    session.begin_reply()
    assert await ser.serialize(audio) is None
    await ser.serialize(reply_audio_mark(1))
    assert await ser.serialize(audio) is not None
    session.cancel_reply_audio()
    assert await ser.serialize(audio) is None
    await ser.serialize(InterruptionFrame())
    session.begin_reply()
    assert await ser.serialize(audio) is None
    await ser.serialize(reply_audio_mark(2))
    assert await ser.serialize(audio) is not None
