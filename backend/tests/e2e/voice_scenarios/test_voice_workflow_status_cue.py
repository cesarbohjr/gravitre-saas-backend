"""Spoken progress cue for the registered workflow-status read (#638, 7657226073).

Baseline: Voice said the raw registered tool name, "Let me check assistant
workflow runs." (observed in 7657189341). Three provider-free cases on the
Talk harness (production pipeline, scripted STT/brain/TTS, virtual clock):

1. a neutral status cue: the read is announced in customer words, the same
   for the registered name and the display name;
2. a read cancelled by a bare "stop" while its cue plays: no late cue for
   it afterwards (no "still checking", no completion line), with an
   uncancelled control that shows the late cue would be heard;
3. an unchanged approved status read twice: no cue or narration implies
   execution or a recommendation.

The brain is scripted, so only the runtime's cue and narration lines are
evidence here; the answer text is neutral and not graded.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from tests.e2e.voice_scenarios.bench_env import bench_module

REGISTERED = "assistant_workflow_runs"
DISPLAY = "getWorkflowRuns"
NEUTRAL_CUE = "Let me check workflow runs."
RAW_BASELINE = "Let me check assistant workflow runs."
_EXECUTION_OR_ADVICE = re.compile(
    r"\b(done|ran|running it|executed?|executing|went through|updated?|updating|moved|sent|approved it|"
    r"recommend\w*|suggest\w*|should|analy\w*)\b",
    re.IGNORECASE,
)


@pytest.fixture(scope="module")
def bench() -> Iterator[dict[str, Any]]:
    yield from bench_module()


def _runs_output(status: str) -> dict[str, Any]:
    return {"runs": [{"id": "run-1", "workflowId": "wf-1", "workflowName": "SLA Rescue", "status": status,
                      "runType": "execute", "createdAt": "2026-12-12T10:00:00Z", "completedAt": None,
                      "errorMessage": None}], "total": 1}


def _cue_lines(run: Any, *, after: float | None = None) -> list[tuple[str, str, float]]:
    """(label, text, first-recorded time) of every non-answer segment, optionally after a time."""
    out = []
    for seg in run.rec.segments.values():
        if seg.label == "answer":
            continue
        t = seg.requested_at
        if after is None or t > after:
            out.append((seg.label, seg.text.strip(), t))
    return out


def _played_non_answer(run: Any) -> list[str]:
    played = {c["seg"] for s in run.sockets for c in s.browser.chunks if c["played_end"] > c["start"]}
    return [run.rec.segments[s].text.strip() for s in sorted(played)
            if s in run.rec.segments and run.rec.segments[s].label != "answer"]


def _status_scenario(scenarios: Any, *, tool: str, output: dict[str, Any], tool_s: float, scenario_id: str,
                     stop_during_cue: bool = False, reads: int = 1) -> type:
    from tests.e2e.voice_scenarios.fakes import Say, Think, Tool

    class StatusRead(scenarios.Scenario):
        id = scenario_id
        title = "workflow-status read"
        max_seconds = 90.0

        def planner(self, query: str, history: list[dict[str, Any]], run: Any) -> list[Any]:
            if scenarios._has(query, "stop"):
                return self.short_ack_plan(run, "Okay.")
            return [Think(run.jit(0.6)), Tool(tool, tool_s, output=output),
                    Say("The SLA Rescue run is waiting.", token_s=run.cond.token_s)]

        async def script(self, run: Any) -> None:
            for i in range(reads):
                await run.say("is the SLA rescue run still approved" if i else "how is the SLA rescue run doing",
                              mark_start=f"ask{i}_start", mark_end=f"ask{i}_end")
                if stop_during_cue:
                    await run.wait_for(lambda: run.audio_playing("progress"), timeout=15)
                    await run.sleep(0.4)
                    await run.say("stop", role="barge_in", mark_start="barge_start", mark_end="barge_end")
                await run.settle()

    return StatusRead


def _run(bench: dict[str, Any], cls: type) -> Any:
    result = bench["harness"].run_scenario(cls(), seed=7, settings=bench["settings"])
    assert result.error is None, result.error
    return result.run


# --- 1. neutral status cue ---------------------------------------------------

def test_the_raw_name_baseline_no_longer_applies_to_this_read():
    from app.services.pipecat_voice.voice_tool_narration import narrate_tool_started

    # Pinned before the wording candidate: the registered name was spoken raw.
    assert narrate_tool_started("assistant_unmapped_runs") == "Let me check assistant unmapped runs."
    assert narrate_tool_started(REGISTERED) != RAW_BASELINE


def test_neutral_status_cue_names_the_read_in_customer_words(bench):
    from app.services.pipecat_voice.voice_tool_narration import (
        narrate_tool_started,
        narrate_tool_still_running,
    )

    for name in (REGISTERED, DISPLAY):
        assert narrate_tool_started(name) == NEUTRAL_CUE, name
        assert narrate_tool_still_running(name) == "Still checking workflow runs.", name
    run = _run(bench, _status_scenario(bench["scenarios"], tool=REGISTERED, output=_runs_output("approved"),
                                       tool_s=0.8, scenario_id="W1"))
    assert NEUTRAL_CUE in _played_non_answer(run), _played_non_answer(run)


# --- 2. a cancelled read issues no late cue ----------------------------------

def test_a_cancelled_read_issues_no_late_cue(bench):
    from app.services.pipecat_voice.voice_tool_narration import narrate_tool_started

    cue = narrate_tool_started(REGISTERED)
    scenarios = bench["scenarios"]
    # Control: uncancelled, the 8 s read draws the slow-read notice.
    control = _run(bench, _status_scenario(scenarios, tool=REGISTERED, output=_runs_output("approved"), tool_s=8.0,
                                           scenario_id="W2c"))
    assert any(text.lower().startswith("still") for text in _played_non_answer(control)), _played_non_answer(control)

    run = _run(bench, _status_scenario(scenarios, tool=REGISTERED, output=_runs_output("approved"), tool_s=8.0,
                                       scenario_id="W2", stop_during_cue=True))
    assert cue in _played_non_answer(run)  # the cue for the read had started
    barge = run.marks["barge_start"]
    late = [(label, text) for label, text, t in _cue_lines(run, after=barge)
            if text.lower().startswith("still") or text == cue or "workflow" in text.lower()]
    assert late == [], late
    # The cancelled turn never produced its answer.
    assert not any("waiting" in seg.text.lower() for seg in run.rec.segments.values() if seg.label == "answer")
    assert run.rec.writes == []


# --- 3. an unchanged approved status implies no execution or advice ----------

def test_an_unchanged_approved_status_implies_no_execution_or_recommendation(bench):
    run = _run(bench, _status_scenario(bench["scenarios"], tool=REGISTERED, output=_runs_output("approved"),
                                       tool_s=0.8, scenario_id="W3", reads=2))
    lines = _played_non_answer(run)
    assert lines, "the reads produced no cue"
    for line in lines:
        assert not _EXECUTION_OR_ADVICE.search(line), line
    assert run.rec.writes == []
    assert not [m for _, m in run.socket.ws.sent if "approval" in str(m.get("type"))]
