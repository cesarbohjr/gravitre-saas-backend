"""Bounded provider-free Voice test evidence. Never stores media or text."""
from __future__ import annotations

import itertools
import json
import time
from collections.abc import Callable
from typing import Any


class VoiceSenderProbe:
    def __init__(self, clock: Callable[[], float] = time.monotonic, limit: int = 512) -> None:
        self._clock = clock
        self._t0 = clock()
        self._limit = limit
        self._total = 0
        self._send_ids = itertools.count()
        self._rows: list[dict[str, Any]] = []

    def _note(self, event: str, **metadata: Any) -> None:
        self._total += 1
        if len(self._rows) < self._limit:
            self._rows.append({"event": event, "at_ms": (self._clock() - self._t0) * 1000, **metadata})

    def produced(self, *, byte_count: int, sample_rate: int) -> None:
        self._note("source_pcm_ready", pcm_frames=byte_count // 2, sample_rate=sample_rate)

    def start_send(self, text: str) -> int | None:
        # Synthetic JSON only. Read shape, never decode or keep the base64.
        try:
            frame = json.loads(text)
        except ValueError:
            return None
        if not isinstance(frame, dict) or frame.get("type") != "audio":
            return None
        audio = frame.get("pcm16_b64")
        rate = frame.get("sample_rate")
        channels = frame.get("num_channels")
        if (not isinstance(audio, str) or not audio or len(audio) % 4
                or type(rate) is not int or rate <= 0 or type(channels) is not int or channels <= 0):
            self._note("wire_shape_unknown")
            return None
        wire_bytes = len(audio) // 4 * 3 - (2 if audio.endswith("==") else int(audio.endswith("=")))
        if wire_bytes % (channels * 2):
            self._note("wire_shape_unknown")
            return None
        send_id = next(self._send_ids)
        reply_id = frame.get("reply_id")
        self._note("asgi_audio_send_started", send_id=send_id,
                   reply_id=reply_id if type(reply_id) is int else None,
                   pcm_frames=wire_bytes // (channels * 2), sample_rate=rate)
        return send_id

    def end_send(self, send_id: int, *, returned: bool) -> None:
        self._note("asgi_audio_send_returned" if returned else "asgi_audio_send_aborted", send_id=send_id)

    def snapshot(self) -> dict[str, Any]:
        return {"scope": "harness_only", "clock": "socket_monotonic_elapsed_ms",
                "entry_count": self._total, "truncated": self._total > len(self._rows),
                "events": [row.copy() for row in self._rows]}


class ObservedHarnessWebSocket:
    """Delegate FastAPI behavior, instrumenting only the actual audio write."""

    def __init__(self, websocket: Any, probe: VoiceSenderProbe) -> None:
        self._websocket = websocket
        self._probe = probe

    def __getattr__(self, name: str) -> Any:
        return getattr(self._websocket, name)

    async def send_text(self, data: str) -> None:
        send_id = self._probe.start_send(data)
        if send_id is None:
            await self._websocket.send_text(data)
            return
        returned = False
        try:
            await self._websocket.send_text(data)
            returned = True
        finally:
            self._probe.end_send(send_id, returned=returned)
