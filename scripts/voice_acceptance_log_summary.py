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
_ERROR_KEYS = ("error_type", "logical_cancel_error")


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
            if _code(k) and _num(v) is not None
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
    return {
        "engine": _code(trial.get("engine")),
        "scenario": _code(trial.get("scenario")),
        "status": _code(trial.get("status")),
        "errors": [c for c in (_code(trial.get(k)) for k in _ERROR_KEYS) if c],
        "first_speech_from_input_end_ms": _num(trial.get("first_speech_from_input_end_ms")),
        "interruption_timeline": timeline[:12],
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
