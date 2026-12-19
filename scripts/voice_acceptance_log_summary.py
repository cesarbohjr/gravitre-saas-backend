"""Print a log-safe summary of the paired voice repetitions.

The full evidence stays in the private artifact. This prints only what is safe
in a job log and enough to compare runs: per trial the engine, scenario,
verdict, failure codes, first-speech timing, interruption stage timings and the
per-stage latency breakdown. No transcripts, text, audio, ids or hashes.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
# Stage keys may carry one namespace dot ("brain.route_ready").
_STAGE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}(?:\.[A-Za-z0-9_]{1,63})?$")
_ERROR_KEYS = ("error_type", "logical_cancel_error")
_CANCEL_NUMBERS = (
    "interruption_input_start_ms",
    "received_original_reply_cutoff_ms",
    "original_token_cancel_observed_ms",
    "cutoff_limit_ms",
    "interruption_ingress_ms",
    "work_cancel_from_reference_ms",
    "work_cancel_limit_ms",
    "work_cancel_backstop_ms",
    "speech_confirmed_ms",
)
# Whether the spoken answer points at text the listener cannot see. Only the
# yes/no result is printed, never the words.
_POINTS_AT_TEXT = re.compile(
    r"previous message|my last message|(?:see|scroll) (?:up|above)|\babove\b|as i (?:said|wrote|mentioned)|already (?:sent|gave|wrote|done)",
    re.IGNORECASE,
)

_POINTER_KINDS = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("previous_message", r"previous message|my last message|last reply|earlier message"),
        ("above", r"\babove\b|scroll up|see up"),
        ("as_i_said", r"as i (?:said|wrote|mentioned)"),
        ("already_done", r"already (?:sent|gave|wrote|done|did)"),
        ("offer_redo", r"(?:want|like) me to (?:redo|repeat|go over|say it again)"),
    )
)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(float(value), 1)


def _code(value: Any) -> str | None:
    return value if isinstance(value, str) and _CODE.match(value) else None


def _turn_latency(rows: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        stages = row.get("stage_durations_ms")
        kept = {
            k: _num(v)
            for k, v in (stages.items() if isinstance(stages, dict) else [])
            if isinstance(k, str) and _STAGE.match(k) and _num(v) is not None
        }
        for key in ("tier", "first_audio_kind", "speculative_outcome"):
            if _code(row.get(key)):
                kept[key] = row[key]
        if kept:
            out.append(kept)
    return out


def summarize_trial(trial: dict[str, Any]) -> dict[str, Any]:
    timeline = [
        {"stage": e["stage"], "ms": _num(e.get("from_input_start_ms"))}
        for e in trial.get("interruption_timeline") or []
        if isinstance(e, dict) and isinstance(e.get("stage"), str) and len(e["stage"]) <= 80
    ]
    audit = trial.get("independent_audit") if isinstance(trial.get("independent_audit"), dict) else {}
    cancel = {k: _num(trial.get(k)) for k in _CANCEL_NUMBERS if _num(trial.get(k)) is not None}
    start = cancel.get("interruption_input_start_ms")
    spoken = trial.get("synthetic_output_transcript")
    return {
        "engine": _code(trial.get("engine")),
        "scenario": _code(trial.get("scenario")),
        "status": _code(trial.get("status")),
        "errors": [c for c in (_code(trial.get(k)) for k in _ERROR_KEYS) if c],
        "first_speech_from_input_end_ms": _num(trial.get("first_speech_from_input_end_ms")),
        "interruption_timeline": timeline[:16],
        "cancel": cancel,
        # The same stages, measured from when the cancel input started.
        "from_cancel_start": (
            [{"stage": e["stage"], "ms": round(e["ms"] - start, 1)} for e in timeline if e["ms"] is not None and e["ms"] >= start]
            if start is not None
            else []
        ),
        "answer_content_valid": trial.get("answer_content_valid") if isinstance(trial.get("answer_content_valid"), bool) else None,
        "answer_points_at_text": bool(_POINTS_AT_TEXT.search(spoken)) if isinstance(spoken, str) else None,
        # Which kind of pointer (a fixed label) and how long the answer was.
        "answer_pointer_kinds": sorted({
            label for label, pattern in _POINTER_KINDS if isinstance(spoken, str) and pattern.search(spoken)
        }),
        "answer_words": len(spoken.split()) if isinstance(spoken, str) else None,
        "turn_latency": _turn_latency(audit.get("turn_latency")),
    }


def summarize(root: Path) -> list[dict[str, Any]]:
    out = []
    for manifest in sorted(root.glob("repetition-*/voice/manifest.json")):
        data = json.loads(manifest.read_text())
        for trial in data.get("trials") or []:
            if isinstance(trial, dict):
                out.append({"repetition": manifest.parent.parent.name, **summarize_trial(trial)})
    return out


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else "acceptance-results/repeated-paired")
    for row in summarize(root):
        print("VOICE_TRIAL_SUMMARY " + json.dumps(row, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
