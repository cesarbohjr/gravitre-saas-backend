"""A failed analysis stops a run only when a later step uses it (founder decision 2026-12-18).

The rule itself lives in ``app.workflows.agent_dependency`` and the executors. These cases pin it
on the compiled SLA Rescue graph, the workflow the registered S1 journey runs: its approved write
takes its ticket and status from the run's declared inputs, not from the analysis.
"""
from __future__ import annotations

from app.workflows import execution_engine_runtime as runtime
from app.workflows.agent_dependency import AgentAnalysisFailed, uses_agent_output
from tests.services.test_objective_write_after_earlier_steps import ORDER, _candidate, _Run

_FAILED = {"source_output": {"status": "error", "error": "All AI providers failed",
                             "error_code": "providers_unavailable"}, "receiver_output": None, "summary": ""}


def _steps(definition: dict) -> list[dict]:
    graph = definition.get("graph") if isinstance(definition.get("graph"), dict) else {}
    return [row for rows in (graph.get("nodes"), definition.get("nodes"), definition.get("steps"))
            for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)]


def test_the_sla_rescue_write_does_not_use_its_analysis():
    steps = _steps(_candidate()["definition"])
    assert any(str(step.get("id")) == "sla-rescue-analyze" for step in steps)
    assert not any(uses_agent_output(step, "sla-rescue-analyze") for step in steps)


def test_a_write_bound_to_the_analysis_selection_uses_it():
    write = {"id": "write", "type": "invoke_tool", "config": {
        "action": "hubspot.deals.update",
        "param_sources": {"note": {"from_step": "analyze", "path": ["selection", "note"]}}}}
    assert uses_agent_output(write, "analyze") is True


def test_engine_records_the_failed_analysis_on_its_row_and_still_runs_the_approved_write(monkeypatch):
    run = _Run(monkeypatch, _candidate())
    rows: list[dict] = []
    monkeypatch.setattr(runtime, "update_step", lambda **kwargs: rows.append(kwargs))
    monkeypatch.setattr(runtime, "emit_execute_step_failed", lambda *_a, **_k: None)

    def failing_agent(_context):
        run.dispatched.append(("agent", {}, None))
        raise AgentAnalysisFailed(dict(_FAILED))

    run._agent = failing_agent
    results = run.execute()

    assert [r.halt for r in results] == [None, None, None, None]
    assert [action for action, _p, _b in run.dispatched] == ORDER  # the approved write still dispatched
    assert [block for _a, _p, block in run.dispatched] == [None] * 4
    failed = [row for row in rows if row.get("status") == "failed"]
    assert len(failed) == 1
    assert failed[0]["error_code"] == "agent_analysis_optional"
    assert failed[0]["error_message"] == "Workflow agent reported an error"  # never the provider's text
    assert failed[0]["output_snapshot"] == _FAILED
    assert all(row.get("error_code") is None for row in rows if row not in failed)
