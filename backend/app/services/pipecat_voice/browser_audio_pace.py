"""Sends the start of each reply to the browser at once, then at the usual pace.

The page holds a reserve before it plays a reply, so late audio leaves no gap. The SDK sends a
reply no faster than it plays, so every reply waited a quarter of a second for that reserve.
Audio already sent can't be taken back, but the page drops what it hasn't played when the person
interrupts, and it is never sent more than HEAD_START_S before it is due.
"""
from __future__ import annotations

import asyncio
import time

from pipecat.transports.websocket.fastapi import FastAPIWebsocketOutputTransport, FastAPIWebsocketTransport

# Just over the reserve the page starts at (PCM_WORKLET_READY_S in apps/web/lib/voice-pcm-player.ts). The server
# counts a reply as over once its last audio is sent, this long before it is heard, so keep it small.
# Measured each way in scripts/ci/m2/overtalk.py: it saves about 130 to 280 ms and doesn't slow an interruption.
HEAD_START_S = 0.30


class BrowserAudioOutput(FastAPIWebsocketOutputTransport):
    async def _write_audio_sleep(self) -> None:
        now = time.monotonic()
        wait = self._next_send_time - now
        await asyncio.sleep(max(0.0, wait))
        # Further behind than that means the audio had stopped: what comes next gets its own head start.
        self._next_send_time = max(self._next_send_time, now - HEAD_START_S) + self._send_interval


class BrowserAudioTransport(FastAPIWebsocketTransport):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._output = BrowserAudioOutput(self, self._client, self._params, name=self._output_name)
