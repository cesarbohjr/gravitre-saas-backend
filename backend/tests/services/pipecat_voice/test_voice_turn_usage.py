"""Per-turn usage counters (voice_turn_usage): counts only, never content."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pipecat.frames.frames import InputAudioRawFrame, TTSAudioRawFrame
from pipecat.observers.base_observer import FramePushed
from pipecat.processors.frame_processor import FrameDirection

from app.config import MODEL_TIERS
from app.services.model_router import ModelRouter, PreparedStream, TaskType
from app.services.pipecat_voice.speculative_generation import (
    SpeculativeGenerationCoordinator,
    start_speculative_run,
)
from app.services.pipecat_voice.voice_latency_observer import (
    GravitreVoiceLatencyObserver,
)
from app.services.pipecat_voice.voice_turn_trace import VoiceTurnTrace
from app.services.pipecat_voice.voice_turn_usage import (
    TurnUsage,
    bound_turn_usage,
    current_usage,
    is_small_model,
    note_model_call,
    note_retrieval_call,
    timing_split_ms,
)
from app.services.providers.base import CompletionOptions, ProviderResponse, StreamChunk


def test_low_tier_models_are_small_and_the_rest_large():
    for model in MODEL_TIERS["low"].values():
        assert is_small_model(model), model
    for tier in ("medium", "high"):
        for model in MODEL_TIERS[tier].values():
            assert not is_small_model(model), model
    assert not is_small_model("")
    assert not is_small_model(
        "gemini-2.5-pro"
    )  # "mini" inside a word is not the small class


def test_hooks_do_nothing_outside_a_bound_turn():
    assert current_usage() is None
    note_model_call(model="gpt-5.5", input_tokens=10)  # must not raise
    usage = TurnUsage()
    with bound_turn_usage(usage):
        note_model_call(
            model="gpt-5.5",
            input_tokens=10,
            output_tokens=3,
            cached_tokens=4,
            task="rag_answering",
        )
        note_model_call(
            model=MODEL_TIERS["low"]["openai"],
            input_tokens=5,
            output_tokens=2,
            estimated=True,
        )
        note_model_call(model="gpt-5.5", cache_hit=True)
        note_retrieval_call()
    assert current_usage() is None
    assert (
        usage.large_model_calls,
        usage.small_model_calls,
        usage.cache_hit_calls,
    ) == (1, 1, 1)
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (
        15,
        5,
        4,
    )
    assert usage.estimated_token_calls == 1
    assert usage.retrieval_calls == 1
    assert usage.large_by_task == {"rag_answering": 1}
    assert usage.as_dict()["token_basis"] == "mixed_estimate"


def test_the_record_holds_numbers_and_fixed_labels_only():
    usage = TurnUsage(lane="small", lane_reason="content_request")
    with bound_turn_usage(usage):
        note_model_call(
            model="gpt-5.5", input_tokens=1, task="Something with spaces and CAPS!"
        )
    data = usage.as_dict()
    assert data["large_by_task"] == {}  # a non-label task name is dropped, not stored
    for key, value in data.items():
        assert isinstance(value, (int, float, str, dict, type(None))), key
    # Fixed keys; the meter is never given any text to store.
    assert set(data) == set(json.loads(json.dumps(TurnUsage().as_dict())))


def test_calls_after_the_turn_was_cancelled_are_counted_as_such():
    cancelled = {"value": False}
    usage = TurnUsage(is_cancelled=lambda: cancelled["value"])
    with bound_turn_usage(usage):
        note_model_call(model="gpt-5.5")
        cancelled["value"] = True
        note_model_call(model="gpt-5.5")
    assert usage.large_model_calls == 2
    assert usage.post_cancel_model_calls == 1


@pytest.mark.asyncio
async def test_child_tasks_and_worker_threads_count_on_the_turn():
    usage = TurnUsage()
    with bound_turn_usage(usage):
        await asyncio.create_task(
            asyncio.sleep(0, result=note_model_call(model="gpt-5.5"))
        )

        async def child() -> None:
            note_model_call(model="gpt-5.5")

        await asyncio.create_task(child())
        await asyncio.to_thread(note_model_call, model="gpt-5.5")
    assert usage.large_model_calls == 3


@pytest.mark.asyncio
async def test_router_stream_and_complete_report_to_the_bound_turn(mock_settings):
    router = ModelRouter(settings=mock_settings)
    prepared = PreparedStream(
        task_type=TaskType.RAG_ANSWERING,
        org_id="org-1",
        prompt="hello",
        system_prompt="sys",
        messages=[{"role": "user", "content": "hello"}],
        priority=[("openai", "gpt-5.5")],
        options=CompletionOptions(),
        model="gpt-5.5",
    )

    async def fake_failover_stream(*_args, **_kwargs):
        yield StreamChunk(delta="hi")
        yield StreamChunk(
            done=True,
            response=ProviderResponse(
                content="hi",
                provider_used="openai",
                model_used="gpt-5.5",
                prompt_tokens=10,
                completion_tokens=5,
                total_tokens=15,
                latency_ms=1.0,
                cached_tokens=6,
            ),
        )

    router._openai = AsyncMock()
    router._openai.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))]
        )
    )
    usage = TurnUsage()
    with (
        patch("app.services.model_router.run_failover_stream", fake_failover_stream),
        patch("app.services.model_router.moderate_output", AsyncMock()),
        patch.object(router, "_log_model_call", AsyncMock(return_value=None)),
        patch.object(router, "_log_guardrail_event", AsyncMock()),
    ):
        # Outside a turn: nothing is counted anywhere.
        _ = [e async for e in router.stream(prepared)]
        with bound_turn_usage(usage):
            _ = [e async for e in router.stream(prepared)]
            await router.complete(
                task_type=TaskType.CLASSIFICATION, prompt="x", use_cache=True
            )
            await router.complete(
                task_type=TaskType.CLASSIFICATION, prompt="x", use_cache=True
            )
    assert usage.large_model_calls == 1
    assert (
        usage.input_tokens >= 10,
        usage.output_tokens >= 5,
        usage.cached_input_tokens,
    ) == (True, True, 6)
    assert usage.small_model_calls == 1  # classification runs on the low tier
    assert (
        usage.cache_hit_calls == 1
    )  # the second identical call never reached a provider


@pytest.mark.asyncio
async def test_tool_router_reports_each_tool_model_call():
    from app.services.providers import provider_tool_router as ptr
    from app.services.providers.tool_completion import ToolCompletionResult

    result = ToolCompletionResult(
        content="ok", prompt_tokens=20, completion_tokens=4, cached_tokens=8
    )
    router = SimpleNamespace(settings=SimpleNamespace(), _openai=object())
    usage = TurnUsage()
    with (
        patch.object(
            ptr, "_complete_openai_with_tools", AsyncMock(return_value=result)
        ),
        patch("app.services.narrowed_tools.assert_tools_narrowed"),
        bound_turn_usage(usage),
    ):
        await ptr._complete_with_tools_once(
            router, model="gpt-5.5", messages=[], tools=[]
        )
    assert usage.large_model_calls == 1
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (
        20,
        4,
        8,
    )
    assert usage.large_by_task == {"tool_loop": 1}


@pytest.mark.asyncio
async def test_a_speculative_run_counts_on_its_own_meter_and_a_discard_is_duplicate_work():
    turn_usage = TurnUsage()
    coordinator = SpeculativeGenerationCoordinator()

    async def runner():
        note_model_call(model="gpt-5.5", output_tokens=7)
        yield SimpleNamespace(sse_type="text-delta", payload={"delta": "x"})

    with bound_turn_usage(turn_usage):
        # Scheduled while a turn is bound: the run's calls are still its own.
        run = start_speculative_run(
            text="hello there", runner=runner, create_task=asyncio.ensure_future
        )
        coordinator.set_run(run)
        await run.task
    assert turn_usage.model_calls == 0
    assert run.usage.large_model_calls == 1
    coordinator.cancel()
    stats = coordinator.stats.snapshot()
    assert stats["discarded_large_model_calls"] == 1
    assert stats["discarded_output_tokens"] == 7

    adopted = TurnUsage()
    adopted.absorb(run.usage, adopted=True)
    assert (
        adopted.large_model_calls == 1 and adopted.adopted_speculative_model_calls == 1
    )


def test_the_turn_record_carries_usage_audio_seconds_and_the_timing_split():
    clock = iter([float(i) for i in range(100)])
    trace = VoiceTurnTrace(clock=lambda: next(clock))
    trace.on_input_audio_seconds(1.25)
    trace.begin_turn()
    usage = TurnUsage(lane="small", lane_reason="content_request")
    usage.large_model_calls = 0
    usage.small_model_calls = 1
    trace.attach_usage(usage)
    trace.on_tts_audio_seconds(0.5)
    trace.on_tts_audio_seconds(0.25)
    record = trace.flush_pending()
    assert record is not None
    got = record["extra"]["usage"]
    assert got["small_model_calls"] == 1 and got["lane"] == "small"
    assert got["stt_audio_s"] == 1.25 and got["tts_audio_s"] == 0.75
    assert set(record["extra"]["timing_split_ms"]) == {
        "endpointing_ms",
        "context_ms",
        "model_ms",
        "rendered_audio_ms",
    }


def test_timing_split_groups_existing_stages():
    split = timing_split_ms(
        {
            "eot_detection_ms": 120,
            "durable_context_ms": 30,
            "prompt_assembly_ms": 20,
            "brain_pre_llm_ms": 400,
            "model_ttft_ms": 900,
            "tts_ttfb_ms": 150,
            "server_audio_out_ms": 10,
        }
    )
    assert split == {
        "endpointing_ms": 120,
        "context_ms": 450,
        "model_ms": 900,
        "rendered_audio_ms": 160,
    }
    assert timing_split_ms({}) == {
        "endpointing_ms": None,
        "context_ms": None,
        "model_ms": None,
        "rendered_audio_ms": None,
    }


@pytest.mark.asyncio
async def test_the_observer_counts_each_audio_frame_once_across_hops():
    trace = VoiceTurnTrace()
    observer = GravitreVoiceLatencyObserver(turn_trace=trace)
    mic = InputAudioRawFrame(
        audio=b"\x00\x00" * 1600, sample_rate=16000, num_channels=1
    )  # 0.1 s
    tts = TTSAudioRawFrame(
        audio=b"\x00\x00" * 2400, sample_rate=24000, num_channels=1
    )  # 0.1 s

    def pushed(frame):
        return FramePushed(
            source=SimpleNamespace(name="src"),
            destination=SimpleNamespace(name="dst"),
            frame=frame,
            direction=FrameDirection.DOWNSTREAM,
            timestamp=0,
        )

    for _hop in range(3):
        await observer.on_push_frame(pushed(mic))
    trace.begin_turn()
    for _hop in range(2):
        await observer.on_push_frame(pushed(tts))
    record = trace.flush_pending()
    assert record["extra"]["usage"]["stt_audio_s"] == pytest.approx(0.1)
    assert record["extra"]["usage"]["tts_audio_s"] == pytest.approx(0.1)
