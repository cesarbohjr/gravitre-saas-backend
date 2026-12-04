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


def attribute_sender_timing(receipt: dict[str, Any]) -> dict[str, Any]:
    """Partition observed intra-reply sender gaps, not network/playout time.

    Source readiness is attributable only for a complete single reply whose
    yielded and successfully written media durations reconcile exactly. On
    incomplete or multi-reply receipts report only observed ASGI awaits.
    """
    from fractions import Fraction
    from math import isfinite

    rows = receipt["events"]
    if receipt.get("truncated") or len(rows) != receipt.get("entry_count") or len(rows) > 512:
        return {"source_attribution": "incomplete_receipt", "replies": {}}
    pending: dict[int, dict[str, Any]] = {}
    seen_sends: set[int] = set()
    sends: list[dict[str, Any]] = []
    source: list[tuple[float, Fraction]] = []
    previous = 0.0
    uncertain = False

    def duration(row: dict[str, Any]) -> Fraction:
        frames, rate = row["pcm_frames"], row["sample_rate"]
        if type(frames) is not int or type(rate) is not int or frames <= 0 or rate <= 0:
            raise ValueError("invalid sender audio duration")
        return Fraction(frames * 1000, rate)

    for row in rows:
        at, kind = row["at_ms"], row["event"]
        if not isfinite(at) or at < previous:
            raise ValueError("non-monotonic sender trace")
        previous = at
        if kind == "source_pcm_ready":
            source.append((at, duration(row)))
        elif kind == "asgi_audio_send_started":
            if row["send_id"] in seen_sends:
                raise ValueError("duplicate send start")
            seen_sends.add(row["send_id"])
            record = {**row, "media_ms": duration(row)}
            pending[row["send_id"]] = record
            sends.append(record)
        elif kind in {"asgi_audio_send_returned", "asgi_audio_send_aborted"}:
            start = pending.pop(row["send_id"], None)
            if start is None or "end_ms" in start:
                raise ValueError("unmatched send completion")
            start["end_ms"] = at
            start["returned"] = kind == "asgi_audio_send_returned"
            uncertain |= not start["returned"]
        else:
            uncertain = True

    replies: dict[int, Any] = {}
    for record in sends:
        rid = record["reply_id"]
        if type(rid) is not int:
            uncertain = True
            continue
        reply = replies.setdefault(rid, {"asgi_await_ms": [], "gaps": []})
        if "end_ms" in record:
            reply["asgi_await_ms"].append(record["end_ms"] - record["at_ms"])

    total_source = sum(span for _, span in source)
    total_wire = sum(row["media_ms"] for row in sends)
    if (uncertain or pending or len(replies) != 1 or not source or not sends
            or total_source != total_wire):
        return {"source_attribution": "unreconciled_source", "replies": replies}

    gaps = next(iter(replies.values()))["gaps"]
    ready_idx = 0
    ready_media = source[0][1]
    written = Fraction(0)
    prior = None
    for record in sends:
        written += record["media_ms"]
        while ready_media < written:
            ready_idx += 1
            ready_media += source[ready_idx][1]
        at = record["at_ms"]
        ready_at = source[ready_idx][0]
        if ready_at > at or (prior is not None and prior["end_ms"] > at):
            gaps.clear()
            return {"source_attribution": "inconsistent_order", "replies": replies}
        if prior is not None:
            elapsed = at - prior["end_ms"]
            upstream = max(0, ready_at - prior["end_ms"])
            gaps.append({"upstream_ready_wait_ms": upstream,
                         "post_ready_pre_send_ms": elapsed - upstream})
        prior = record
    return {"source_attribution": "reconciled_single_reply", "replies": replies}
