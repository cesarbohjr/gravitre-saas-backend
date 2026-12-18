"""Owner decision 2 (#638): a G3 Play whose evidence read returns nothing stops before any write.

Each of the six Plays' installed definitions runs through the real runtime with the real
invoke_tool handler; only the provider and the model are stubbed. An empty read fails the run at
that read (reason EVIDENCE_READ_EMPTY): the analysis, the approval and the write never run. A read
with records continues to the approval gate. No write is dispatched in either case.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import growth_pipeline, sales_pipeline
from app.workflows import handlers
from app.workflows.constants import RUN_STATUS_AWAITING_APPROVAL, RUN_STATUS_FAILED
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes
from app.workflows.execution_engine import execute_workflow_graph
from app.workflows.registry import get_handler
from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

_RUNTIME = "app.workflows.execution_engine_runtime"
_SIX = ("pipeline-progression", "stalled-deal-recovery", "forecast-hygiene",
        "deal-risk-review", "meeting-next-step-coach", "meeting-to-opportunity")
_PLAYS = {p["key"]: p for p in [*sales_pipeline.PLAYS, *growth_pipeline.PLAYS] if p["key"] in _SIX}
_SELECTION = {"deal_id": "D-7", "properties": {"hs_next_step": "Call"}, "note": "Champion left"}
# meeting-to-opportunity binds its write's contact and connection to the meeting read's candidate.
_CANDIDATE = {"contact_id": "C-1", "connector_id": "conn-hubspot"}


def _evidence_reads(key: str) -> list[dict]:
    """The reads before the analysis; a read-back after the write is not evidence."""
    steps = _PLAYS[key]["workflow_steps"]
    analysis = next(i for i, s in enumerate(steps) if s.get("type") == "agent")
    return [s for s in steps[:analysis]
            if s.get("type") == "invoke_tool" and str(s["config"]["action"]).endswith(".read")]


@pytest.fixture
def run(monkeypatch):
    calls: list[str] = []
    ran: list[str] = []
    claimed: dict[str, str] = {}

    def create_step_row(**kw):
        row_id = f"row-{kw['step_index']}-{kw['step_id']}"
        claimed[row_id] = kw["step_id"]
        return {"id": row_id}

    def rpc(name, args):
        # The dispatch journal acknowledges the claimed step and its checkpoint, as the database does.
        if name != "journal_graph_dispatch":
            return MagicMock()
        step_uuid = args["p_step_uuid"]
        checkpoint = {**args["p_checkpoint"], "journal_step_uuid": step_uuid, "journal_step_id": claimed[step_uuid]}
        return SimpleNamespace(execute=lambda: SimpleNamespace(data={"accepted": True, "checkpoint": checkpoint}))

    def runtime_handler(step_type):
        real = get_handler(step_type)

        class Recording:
            supports_execute = True

            def execute(self, context):
                ran.append(context.step_id)
                if step_type == "agent":  # selects a record the read listed, so the gate has a write to show
                    return {"summary": "analysis", "selection": _SELECTION}
                return real.execute(context)

        return Recording()

    monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda _ctx: None)
    monkeypatch.setattr("app.services.action_selection_gate.gate_workflow_invoke", lambda *, action, args: action)
    monkeypatch.setattr(handlers, "_attach_step_verification", lambda _c, _a, _p, _r, snapshot: snapshot)
    for name, value in {
        "get_handler": runtime_handler,
        "enforce_interrupt": lambda *a, **k: None,
        "resolve_active_branch": lambda _o: None,
        "should_skip_for_branch": lambda *a, **k: False,
        "create_step": create_step_row,
        "claim_pending_step": lambda *a, **k: None,
        "set_step_running": lambda *a, **k: None,
        "update_step": lambda *a, **k: None,
        "emit_execute_step_completed": lambda *a, **k: None,
        "emit_execute_step_failed": lambda *a, **k: None,
        "write_audit_event": lambda *a, **k: None,
        "get_run_with_steps": lambda *a, **k: {"steps": []},
        "update_run": lambda *a, **k: None,
        "merge_run_parameters": lambda *a, **k: {},
        "try_transition_run": lambda *a, **k: True,
    }.items():
        monkeypatch.setattr(f"{_RUNTIME}.{name}", value)
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", acknowledge_test_terminal)

    def go(key: str, read_output: dict):
        def provider(_ctx, action, params, **_k):
            calls.append(action)
            # The read's source connection comes from execution metadata, never the provider payload.
            return SimpleNamespace(success=True, action="hubspot.deals.search", connector_id="conn-hubspot",
                                   to_step_output=lambda: dict(read_output))

        monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", provider)
        client = MagicMock()
        client.rpc.side_effect = rpc
        definition = definition_with_sequential_graph(_PLAYS[key]["workflow_steps"])
        nodes = _overlay_step_bindings_onto_graph_nodes(definition["graph"]["nodes"], definition["steps"])
        status, _, errors, _ = execute_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", nodes, definition["graph"]["edges"],
            {"DEAL_ID": "D-7", "CONTACT_ID": "C-1"}, client,
        )
        return status, errors, list(calls), list(ran)

    return go


@pytest.mark.parametrize("key", _SIX)
@pytest.mark.parametrize("empty", [
    {}, {"records": []}, {"results": [], "total": 0}, {"data": {"items": []}},
    # envelope ids around an empty record list are not records (Nexus afe242964 follow-up)
    {"id": "req-1", "records": []},
    {"request_id": "r", "connector": {"id": "conn-1"}, "data": {"id": "page-1", "results": []}},
    {"records": [], "errors": [{"id": "E-1", "message": "rate limited"}]},
])
def test_an_empty_evidence_read_stops_the_run_before_the_analysis_and_any_write(run, key, empty):
    status, errors, calls, ran = run(key, empty)
    read = _PLAYS[key]["workflow_steps"][0]
    assert status == RUN_STATUS_FAILED
    assert any("returned no records" in e for e in errors), errors
    assert ran == [read["id"]]                       # nothing after the read ran
    assert calls == [read["config"]["action"]]       # the only provider call is the read itself


@pytest.mark.parametrize("key", _SIX)
@pytest.mark.parametrize("found", [
    {"records": [{"id": "D-7"}]},
    {"id": "req-1", "data": {"results": [{"Id": "006A"}]}},
])
def test_a_read_with_records_continues_to_the_approval_gate(run, key, found):
    status, errors, calls, _ = run(key, {**found, "opportunity_candidate": _CANDIDATE})
    assert status == RUN_STATUS_AWAITING_APPROVAL, errors
    assert calls == [s["config"]["action"] for s in _evidence_reads(key)]   # the reads; no write before approval


@pytest.mark.parametrize("key", _SIX)
def test_every_evidence_read_requires_records(key):
    reads = _evidence_reads(key)
    assert reads and all(s["config"].get("require_records") is True for s in reads)
