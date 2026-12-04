"""Exercise production recovery ingress, cognitive bypass, TTS binding and PCM fence.

Provider network and Pipecat queue scheduling are isolated, not the recovery
processors. This is a deterministic processor-chain test, not live acceptance.
"""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pipecat.frames.frames import (
    LLMFullResponseEndFrame, LLMFullResponseStartFrame, TTSAudioRawFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.llm_service import LLMService

from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.services.pipecat_voice.json_audio_serializer import (
    GravitreJsonAudioSerializer, ReplyAudioStampProcessor,
)
from app.services.pipecat_voice.tts_generation_binding import install_generation_binding
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession

DOWN = FrameDirection.DOWNSTREAM


class Provider:
    def __init__(self):
        self.calls = []
        self.contexts = []

    async def process_frame(self, frame, direction):
        if isinstance(frame, (LLMFullResponseStartFrame, TTSSpeakFrame)):
            context = "context-" + str(len(self.contexts))
            await self.on_turn_context_created(context)
            if isinstance(frame, TTSSpeakFrame):
                self.calls.append(frame.text)

    async def on_turn_context_created(self, context_id):
        self.contexts.append(context_id)


class Harness:
    def __init__(self):
        self.session = VoicePipelineSession()
        self.rid = self.session.begin_reply()
        self.serializer = GravitreJsonAudioSerializer(session=self.session)
        self.serializer._strict_generation = True
        self.stamp = ReplyAudioStampProcessor(voice_session=self.session, strict_generation=True)
        self.provider = Provider()
        install_generation_binding(self.provider, self.session)
        self.brain = GravitreCognitiveLLMService(
            app_settings=object(), org_id="test-org", user_id="test-user",
        )
        self.brain._interrupt_reporter = SimpleNamespace(_voice_session=self.session)
        self.brain._run_gravitre_turn = AsyncMock(side_effect=AssertionError("cognitive replay"))
        self.brain._persist_completed_voice_turn = AsyncMock(side_effect=AssertionError("duplicate persistence"))
        self.brain.push_frame = AsyncMock(side_effect=self.provider.process_frame)
        self.stamp.push_frame = AsyncMock(side_effect=self.output)
        self.wire = []

    async def output(self, frame, direction):
        payload = await self.serializer.serialize(frame)
        if payload:
            self.wire.append(json.loads(payload))

    async def start(self):
        start = LLMFullResponseStartFrame()
        start.gravitre_reply_id = self.rid
        await self.provider.process_frame(start, DOWN)
        self.session.remember_completed_reply(self.rid, "Completed answer.")

    async def settle(self):
        end = LLMFullResponseEndFrame()
        end.gravitre_reply_id = self.rid
        await self.stamp.process_frame(end, DOWN)

    async def request(self):
        frame = await self.serializer.deserialize(json.dumps({
            "type": "reply.recover", "reply_id": self.rid,
            "connection_token": self.session.connection_token,
        }))
        assert frame is not None
        await self.brain.process_frame(frame, DOWN)

    async def pcm(self, context):
        frame = TTSAudioRawFrame(b"\\x00\\x01" * 160, 16000, 1)
        frame.context_id = context
        await self.stamp.process_frame(frame, DOWN)

    def assert_no_reexecution(self):
        self.brain._run_gravitre_turn.assert_not_called()
        self.brain._persist_completed_voice_turn.assert_not_called()


@pytest.mark.asyncio
async def test_recovery_processor_chain_concurrent_requests_and_late_pcm():
    with patch.object(FrameProcessor, "process_frame", new=AsyncMock()), patch.object(
        LLMService, "process_frame", new=AsyncMock()
    ):
        h = Harness()
        await h.start()
        await h.request()
        assert h.provider.calls == []
        await h.settle()
        await asyncio.gather(h.request(), h.request())
        assert h.provider.calls == ["Completed answer."]
        await h.pcm("context-0")
        assert h.wire == []
        await h.pcm("context-1")
        assert len(h.wire) == 1
        assert h.wire[0]["reply_id"] == h.rid
        h.session.cancel_reply_audio()
        await h.pcm("context-1")
        await h.request()
        assert len(h.wire) == 1
        assert len(h.provider.calls) == 1
        h.assert_no_reexecution()


@pytest.mark.asyncio
async def test_original_pcm_prevents_recovery():
    with patch.object(FrameProcessor, "process_frame", new=AsyncMock()), patch.object(
        LLMService, "process_frame", new=AsyncMock()
    ):
        h = Harness()
        await h.start()
        await h.pcm("context-0")
        await h.settle()
        await h.request()
        assert h.provider.calls == []
        assert len(h.wire) == 1
        h.assert_no_reexecution()


@pytest.mark.asyncio
async def test_cancel_between_reservation_and_provider_dispatch():
    with patch.object(FrameProcessor, "process_frame", new=AsyncMock()), patch.object(
        LLMService, "process_frame", new=AsyncMock()
    ):
        h = Harness()
        await h.start()
        await h.settle()

        async def cancel_then_dispatch(frame, direction):
            h.session.cancel_reply_audio()
            await h.provider.process_frame(frame, direction)

        h.brain.push_frame = AsyncMock(side_effect=cancel_then_dispatch)
        await h.request()
        assert h.provider.calls == []
        assert h.wire == []
        h.assert_no_reexecution()


@pytest.mark.asyncio
async def test_boolean_end_id_does_not_admit_recovery_for_reply_one():
    with patch.object(FrameProcessor, "process_frame", new=AsyncMock()), patch.object(
        LLMService, "process_frame", new=AsyncMock()
    ):
        h = Harness()
        await h.start()
        assert h.rid == 1
        invalid_end = LLMFullResponseEndFrame()
        invalid_end.gravitre_reply_id = True
        await h.stamp.process_frame(invalid_end, DOWN)
        await h.request()
        assert h.provider.calls == []
        await h.settle()
        await h.request()
        assert h.provider.calls == ["Completed answer."]
        h.assert_no_reexecution()
