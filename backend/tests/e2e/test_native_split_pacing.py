"""Loopback fixture contracts only; no live SDK endpoints."""
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from tests.e2e.native_reference_harness import ScriptedAudio


class NativeSplitPacingTests(IsolatedAsyncioTestCase):
    async def test_native_dequeue_owns_pacing_and_retains_backpressure(self):
        add_audio = AsyncMock()
        producer = ScriptedAudio(replacement=SimpleNamespace(add_audio_bytes=add_audio))
        producer.generation = 2
        # The producer cannot enqueue a second batch before the first native
        # completion, and a change in generation invalidates the next batch.
        import asyncio
        ready = asyncio.Event()
        entered = asyncio.Event()

        async def wait_for_native_bytes(pcm):
            self.assertEqual(len(pcm), 960)
            entered.set()
            await ready.wait()

        add_audio.side_effect = wait_for_native_bytes
        with patch("tests.e2e.native_reference_harness.observe"), patch(
            "tests.e2e.native_reference_harness.asyncio.sleep", new_callable=AsyncMock
        ) as sleep:
            task = asyncio.create_task(producer.emit(1700, 2))
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                add_audio.assert_awaited_once()
                producer.generation = 3
                ready.set()
                await asyncio.wait_for(task, timeout=1)
                sleep.assert_not_awaited()
                add_audio.assert_awaited_once()
            finally:
                if not task.done():
                    task.cancel()

    async def test_shared_route_retains_explicit_producer_cadence(self):
        producer = ScriptedAudio()
        producer.generation = 2

        async def push(frame):
            self.assertEqual(len(frame.audio), 960)
            producer.generation = 3

        with patch("tests.e2e.native_reference_harness.observe"), patch.object(
            producer, "push_frame", side_effect=push
        ) as native, patch("tests.e2e.native_reference_harness.asyncio.sleep", new_callable=AsyncMock) as sleep:
            await producer.emit(1700, 2)
            native.assert_awaited_once()
            sleep.assert_awaited_once_with(.02)
