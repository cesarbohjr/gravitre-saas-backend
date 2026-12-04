"""Bounded provider-free Voice test evidence. Never stores media or text."""
from __future__ import annotations

import base64
import binascii
import hashlib
import itertools
import json
import time
from collections.abc import Callable
from typing import Any


# Synthetic frames are ordinarily 10–100 ms, not arbitrary uploads.
MAX_PCM_BYTES = 192_000


class VoiceSenderProbe:
    def __init__(self, clock: Callable[[], float] = time.monotonic, limit: int = 512) -> None:
        self._clock = clock
        self._t0 = clock()
        self._limit = limit
        self._total = 0
        self._send_ids = itertools.count()
        self._rows: list[dict[str, Any]] = []
        self._pcm_hash = {"source": hashlib.sha256(), "wire": hashlib.sha256()}
        self._pcm_formats: dict[str, set[tuple[int, int]]] = {"source": set(), "wire": set()}
        self._pcm_unknown = False

    def _note(self, event: str, **metadata: Any) -> None:
        self._total += 1
        if len(self._rows) < self._limit:
            self._rows.append({"event": event, "at_ms": (self._clock() - self._t0) * 1000, **metadata})

    def _observe_pcm(self, stage: str, pcm: bytes, rate: int, channels: int) -> None:
        if self._total >= self._limit:
            return
        if not pcm or len(pcm) > MAX_PCM_BYTES or len(pcm) % (channels * 2):
            self._pcm_unknown = True
            return
        self._pcm_hash[stage].update(pcm)
        self._pcm_formats[stage].add((rate, channels))

    def produced(self, *, pcm: bytes, sample_rate: int) -> None:
        self._observe_pcm("source", pcm, sample_rate, 1)
        self._note("source_pcm_ready", pcm_frames=len(pcm) // 2, sample_rate=sample_rate)

    def _pcm_identity(self) -> str:
        source, wire = self._pcm_formats["source"], self._pcm_formats["wire"]
        if self._total > len(self._rows) or self._pcm_unknown or not source or not wire:
            return "unavailable"
        if len(source) != 1 or source != wire:
            return "format_mismatch"
        return "matched" if self._pcm_hash["source"].digest() == self._pcm_hash["wire"].digest() else "different_pcm"

    def start_send(self, text: str) -> int | None:
        # Decode bounded synthetic PCM only; hash it in memory, never export or retain it.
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
        if wire_bytes > MAX_PCM_BYTES or not wire_bytes or wire_bytes % (channels * 2):
            self._note("wire_shape_unknown")
            return None
        if self._total < self._limit:
            try:
                pcm = base64.b64decode(audio, validate=True)
            except (binascii.Error, ValueError):
                self._note("wire_shape_unknown")
                return None
            self._observe_pcm("wire", pcm, rate, channels)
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
                "pcm_identity": self._pcm_identity(), "events": [row.copy() for row in self._rows]}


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
    yielded and successfully written media durations, format and PCM sequence
    reconcile exactly. On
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
    ready_total = Fraction(0)

    def duration(row: dict[str, Any]) -> Fraction:
        frames, rate = row["pcm_frames"], row["sample_rate"]
        if type(frames) is not int or type(rate) is not int or frames <= 0 or rate <= 0:
            raise ValueError("invalid sender audio duration")
        return Fraction(frames * 1000, rate)

    for ordinal, row in enumerate(rows):
        at, kind = row["at_ms"], row["event"]
        if not isfinite(at) or at < previous:
            raise ValueError("non-monotonic sender trace")
        previous = at
        if kind == "source_pcm_ready":
            span = duration(row)
            ready_total += span
            source.append((at, span))
        elif kind == "asgi_audio_send_started":
            if row["send_id"] in seen_sends:
                raise ValueError("duplicate send start")
            seen_sends.add(row["send_id"])
            record = {**row, "media_ms": duration(row), "ready_at_start": ready_total, "started_order": ordinal}
            pending[row["send_id"]] = record
            sends.append(record)
        elif kind in {"asgi_audio_send_returned", "asgi_audio_send_aborted"}:
            start = pending.pop(row["send_id"], None)
            if start is None or "end_ms" in start:
                raise ValueError("unmatched send completion")
            start["end_ms"] = at
            start["ended_order"] = ordinal
            start["ready_at_return"] = ready_total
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

    if receipt.get("pcm_identity") != "matched":
        return {"source_attribution": "unverified_pcm_identity", "replies": replies}

    reply = next(iter(replies.values()))
    gaps = reply["gaps"]
    backlog = []
    late_returns = []
    startup_return = sends[0]["end_ms"]
    ready_idx = 0
    ready_media = source[0][1]
    written = Fraction(0)
    prior = None
    for record in sends:
        before = written
        written += record["media_ms"]
        while ready_media < written:
            ready_idx += 1
            ready_media += source[ready_idx][1]
        at = record["at_ms"]
        ready_at = source[ready_idx][0]
        if (ready_at > at or record["ready_at_start"] < written
                or record["ready_at_return"] < record["ready_at_start"]
                or (prior is not None and prior["ended_order"] > record["started_order"])):
            gaps.clear()
            return {"source_attribution": "inconsistent_order", "replies": replies}
        # These are verified source frames not yet accounted for by ASGI
        # returns, not an estimate of the SDK's internal queue occupancy.
        backlog.append({"send_id": record["send_id"],
                        "before_send_ms": float(record["ready_at_start"] - before),
                        "on_send_return_ms": float(record["ready_at_return"] - written),
                        "source_ready_during_send_ms": float(record["ready_at_return"] - record["ready_at_start"])})
        if prior is not None:
            # Counterfactual, server-only observation: after the first ASGI
            # return, consume proven media at its nominal sample rate and
            # compare subsequent return times against the accumulated credit.
            # This neither models a browser buffer nor recommends a reserve.
            deadline = startup_return + float(before)
            end = record["end_ms"]
            if end > deadline:
                late_returns.append({
                    "send_id": record["send_id"],
                    "return_lateness_ms": end - deadline,
                    "source_not_ready_ms": max(0, ready_at - deadline),
                    "ready_not_sending_ms": max(0, at - max(ready_at, deadline)),
                    "awaiting_asgi_ms": max(0, end - max(at, deadline)),
                })
            elapsed = at - prior["end_ms"]
            upstream = max(0, ready_at - prior["end_ms"])
            gaps.append({"upstream_ready_wait_ms": upstream,
                         "post_ready_pre_send_ms": elapsed - upstream})
        prior = record
    reply["verified_not_yet_written"] = backlog
    reply["nominal_asgi_continuity"] = {
        "clock_anchor": "first_asgi_audio_send_return",
        "worst_return_lateness_ms": max((row["return_lateness_ms"] for row in late_returns), default=0),
        "late_returns": late_returns,
    }
    return {"source_attribution": "reconciled_single_reply", "replies": replies}
