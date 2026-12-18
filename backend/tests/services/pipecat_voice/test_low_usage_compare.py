"""The offline low-usage comparison runs and keeps its own quality bar.

It reports the reduction honestly; this test does not assert the 50% target,
only that the candidate never buys savings with a quality or continuity
failure and that the report is labelled as simulator output.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

# Loaded by file path: the repo root also has a `scripts/` package (see
# tests/test_postgrest_contract.py).
_PATH = Path(__file__).resolve().parents[3] / "scripts" / "voice_low_usage_compare.py"
_spec = importlib.util.spec_from_file_location("_voice_low_usage_compare", _PATH)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _mod
_spec.loader.exec_module(_mod)
_load, compare, run_arm = _mod._load, _mod.compare, _mod.run_arm


def test_candidate_passes_every_check_and_never_uses_more_large_calls():
    report = compare()
    current, candidate = report["current"], report["candidate"]
    assert candidate["checks_failed"] == []
    assert (
        candidate["tasks_completed"] == current["tasks_completed"] == current["tasks"]
    )
    assert candidate["large_model_calls"] <= current["large_model_calls"]
    assert report["basis"].startswith("offline simulator")
    assert set(candidate["latency_ms_simulator"]) >= {
        "endpointing",
        "context",
        "model_ttft",
        "rendered_audio",
    }
    assert report["not_modelled"]


def test_every_must_escalate_turn_stays_on_todays_path():
    tasks = _load()
    flagged = {
        (t["id"], i)
        for t in tasks
        for i, turn in enumerate(t["turns"])
        if turn.get("must_escalate")
    }
    assert flagged
    for result in run_arm("candidate", tasks):
        if (result.task, result.index) in flagged:
            assert result.lane == "current", (result.task, result.index, result.reason)


def test_fixture_covers_the_required_categories():
    categories = {t["category"] for t in _load()}
    assert {
        "multilingual",
        "corrections",
        "tool_approval",
        "uncertainty",
        "ambiguous",
    } <= categories


def test_a_check_failure_marks_the_task_incomplete(tmp_path):
    import json

    fixture = tmp_path / "f.json"
    fixture.write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "id": "x",
                        "category": "ambiguous",
                        "turns": [
                            {
                                "text": "Please rewrite this note warmer: Welcome to the team, Alex.",
                                "must_escalate": True,
                            }
                        ],
                    }
                ]
            }
        )
    )
    report = compare(fixture)
    assert report["candidate"]["tasks_completed"] == 0
    assert report["candidate"]["checks_failed"] == ["x#0:must_escalate"]
    assert report["candidate"]["large_calls_per_completed_task"] is None
