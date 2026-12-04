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


@pytest.mark.parametrize("model", ["eleven_flash_v2_5", "eleven_v3"])
@pytest.mark.asyncio
async def test_real_sdk_adapter_context_creation_without_provider_network(model):
    import asyncio
    from app.services.pipecat_voice.tts_factory import build_live_tts_service
    from pipecat.services.tts_service import TTSService
    session = VoicePipelineSession()
    adapter = build_live_tts_service(api_key="test", voice_id="fixture", model=model, sample_rate=24000)
    # Run the real SDK turn creation path. Isolate only network/lifecycle
    # side effects; no provider activation or credential required.
    original = adapter.on_turn_context_created
    observed = []
    async def observe(context_id):
        observed.append((context_id, session.audio_context_replies[context_id]))
    adapter.on_turn_context_created = observe
    adapter._serialization_queue = asyncio.Queue()
    # Base processor bookkeeping needs a task manager in the real pipeline;
    # patch only that layer, preserving TTSService.process_frame itself.
    from unittest.mock import patch, AsyncMock
    from pipecat.services.ai_service import AIService
    install_generation_binding(adapter, session)
    frame = LLMFullResponseStartFrame()
    frame.gravitre_reply_id = session.begin_reply()
    with patch.object(AIService, "process_frame", new=AsyncMock()):
        await adapter.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert len(observed) == 1
    assert observed[0][1] == 1
    assert session.audio_context_replies[observed[0][0]] == 1


@pytest.mark.asyncio
async def test_delayed_open_never_starts_a_retired_provider_context():
    from pipecat.frames.frames import TTSSpeakFrame

    session = VoicePipelineSession()
    tts = Adapter()
    tts.session = session
    install_generation_binding(tts, session)
    old_id = session.begin_reply()
    new_id = session.begin_reply()

    def open_frame(frame, context, reply_id):
        frame.context = context
        frame.gravitre_reply_id = reply_id
        return frame

    await tts.process_frame(open_frame(LLMFullResponseStartFrame(), "current", new_id), FrameDirection.DOWNSTREAM)
    await tts.process_frame(open_frame(LLMFullResponseStartFrame(), "stale", old_id), FrameDirection.DOWNSTREAM)
    await tts.process_frame(open_frame(TTSSpeakFrame("stale filler"), "stale-filler", old_id), FrameDirection.DOWNSTREAM)
    assert session.audio_context_replies == {"current": new_id}
