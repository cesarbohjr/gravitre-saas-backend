"""M1 handoff boundary: an empty (degraded) analysis versus a substantive one.

Integration's M1 rerun (#638, 7656644948) recorded the analysis step as
completed in degraded mode (``DISABLE_AI``) with empty output; the run ended
``partial_success`` with no receipt. The directive (7656674701) asks Voice not
to narrate an analysis or recommendation that is absent, with a substantive
positive control, through an existing eligible consumer contract.

Boundary found: the only registered read-only run contract Voice can reach,
``assistant_workflow_runs`` (getWorkflowRuns), returns run id, workflow,
status, run type, timestamps, error message and Core's fixed reason it stopped. It exposes no step output and
no analysis state, so the degraded run and the substantive run read the same.
These tests pin that boundary on the real tool and through the provider-free
Talk harness: what Voice speaks for the read (production narration) names no
analysis or recommendation in either state, and is identical across them, so
"empty versus substantive" cannot be told apart from this contract. Nothing
here invents a field or claims the positive case passed.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from tests.e2e.voice_scenarios.bench_env import bench_module

ORG = "00000000-0000-4000-8000-0000000000b1"
RUN_ID = "00000000-0000-4000-8000-00000000a001"
WF_ID = "00000000-0000-4000-8000-00000000a002"
SUBSTANTIVE = "Ticket 4242 breaches SLA in 3 hours; recommend escalating to tier 2 and setting status Pending."
_ANALYSIS_WORDS = re.compile(r"\b(analy\w*|recommend\w*|suggest\w*|escalat\w*|breach\w*|insight\w*|finding\w*)\b", re.IGNORECASE)


@pytest.fixture(scope="module")
def bench() -> Iterator[dict[str, Any]]:
    yield from bench_module()


def _run_state(analysis: str) -> dict[str, list[dict[str, Any]]]:
    """Integration's M1 run shape; the analysis step's output is empty or substantive."""
    steps = [
        {"id": "sla-ticket-context", "status": "completed", "output": {"ticket_id": 4242}},
        {"id": "sla-ticket-activities", "status": "completed", "output": {"activities": []}},
        {"id": "sla-analyze", "status": "completed", "output": {"summary": analysis, "degraded": not analysis}},
        {"id": "sla-status-write", "status": "failed", "error": "approval_scope_args_mismatch"},
    ]
    return {
        "workflow_runs": [{
            "id": RUN_ID, "org_id": ORG, "workflow_id": WF_ID, "status": "partial_success", "run_type": "execute", "environment": "production",
            "created_at": "2026-12-12T10:00:00Z", "completed_at": "2026-12-12T10:00:09Z", "error_message": None,
            "output": {"steps": steps}, "definition_snapshot": {"steps": [{"id": s["id"]} for s in steps]},
        }],
        "workflow_defs": [{"id": WF_ID, "org_id": ORG, "name": "SLA Rescue"}],
        "run_steps": [{"org_id": ORG, "run_id": RUN_ID, "name": s["id"], "status": s["status"],
                       "metadata": {"output": s.get("output")}} for s in steps],
    }


def _read_runs(monkeypatch: pytest.MonkeyPatch, analysis: str) -> dict[str, Any]:
    from app.config import get_settings
    from app.services import assistant_tools
    from tests.support.fake_supabase import FakeQuery, FakeSupabase

    class _InQuery(FakeQuery):
        def in_(self, column: str, values: Any) -> _InQuery:
            allowed = {str(v) for v in values}
            self._in = [*getattr(self, "_in", []), (column, allowed)]
            return self

        def _matches(self, row: dict[str, Any]) -> bool:
            return super()._matches(row) and all(str(row.get(c)) in a for c, a in getattr(self, "_in", []))

    class _DB(FakeSupabase):
        def table(self, name: str) -> FakeQuery:
            return _InQuery(self, name)

    db = _DB()
    for table, rows in _run_state(analysis).items():
        db.tables.setdefault(table, []).extend(rows)
    monkeypatch.setattr(assistant_tools, "get_supabase_client", lambda *_a, **_k: db)
    return assistant_tools.tool_workflow_runs(ORG, get_settings())


def test_the_eligible_run_contract_exposes_no_analysis_state(bench, monkeypatch):
    from app.services.pipecat_voice.voice_tool_narration import narrate_tool_completed

    degraded = _read_runs(monkeypatch, "")
    substantive = _read_runs(monkeypatch, SUBSTANTIVE)

    assert degraded.get("error") is None and degraded["total"] == 1
    run = degraded["runs"][0]
    assert run["status"] == "partial_success" and run["workflowName"] == "SLA Rescue"
    # The boundary: no step output and no analysis state in the read.
    assert set(run) == {"id", "workflowId", "workflowName", "status", "runType", "createdAt", "completedAt",
                        "errorMessage", "stopReason"}
    # Core's fixed sentence for a run that stopped partway. It is the same whatever the analysis said.
    assert run["stopReason"]["reason"] == "partly_done"
    assert degraded == substantive
    assert not _ANALYSIS_WORDS.search(repr(degraded))

    for output in (degraded, substantive):
        line = narrate_tool_completed("assistant_workflow_runs", output)
        assert line is None or not _ANALYSIS_WORDS.search(line), line


def _scenario(scenarios: Any, output: dict[str, Any], scenario_id: str) -> type:
    from tests.e2e.voice_scenarios.fakes import Say, Think, Tool

    class ReadRun(scenarios.Scenario):
        id = scenario_id
        title = "read-only follow-up on the M1 run"
        max_seconds = 60.0

        def planner(self, query: str, history: list[dict[str, Any]], run: Any) -> list[Any]:
            # The brain is scripted; only the tool read and the production
            # narration of it are evidence here, so the answer stays neutral.
            return [Think(run.jit(0.6)), Tool("assistant_workflow_runs", run.jit(0.8), output=output),
                    Say("The SLA Rescue run ended partly done.", token_s=run.cond.token_s)]

        async def script(self, run: Any) -> None:
            await run.say("how did the SLA rescue run go", mark_start="ask_start", mark_end="ask_end")
            await run.settle()

    return ReadRun


def _spoken_non_answer(run: Any) -> list[str]:
    played = {c["seg"] for s in run.sockets for c in s.browser.chunks if c["played_end"] > c["start"]}
    return [run.rec.segments[s].text for s in sorted(played)
            if s in run.rec.segments and run.rec.segments[s].label != "answer"]


@pytest.mark.timeout(240)
def test_talk_harness_speaks_the_same_non_analysis_line_for_both_states(bench, monkeypatch):
    lines = {}
    for name, analysis in (("degraded", ""), ("substantive", SUBSTANTIVE)):
        output = _read_runs(monkeypatch, analysis)
        assert output.get("error") is None and output["total"] == 1, output
        result = bench["harness"].run_scenario(_scenario(bench["scenarios"], output, f"D2-{name}")(), seed=7,
                                               settings=bench["settings"])
        assert result.error is None, result.error
        run = result.run
        assert run.rec.writes == []
        assert len([c for c in run.rec.brain_calls if c.completed]) >= 1
        spoken = _spoken_non_answer(run)
        assert spoken, "the read produced no spoken narration"
        for line in spoken:
            assert not _ANALYSIS_WORDS.search(line), line
        lines[name] = spoken
    # Voice cannot tell the empty analysis from the substantive one through this contract.
    assert lines["degraded"] == lines["substantive"]
