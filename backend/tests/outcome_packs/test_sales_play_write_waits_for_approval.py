"""The six G3 sales Plays: the CRM write cannot run before the in-run approval.

deal-risk-review and meeting-next-step-coach had no approval step between the analysis and
the write (Nexus 09:11: build it, stricter). Each Play's installed definition is run through the
real graph engine with recording handlers: the read and the analysis run, the run halts at the
approval gate, and the write never executes.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import growth_pipeline, sales_pipeline
from app.workflows.constants import RUN_STATUS_AWAITING_APPROVAL
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes
from app.workflows.execution_engine import execute_workflow_graph

_RUNTIME = "app.workflows.execution_engine_runtime"
_SIX = ("pipeline-progression", "stalled-deal-recovery", "forecast-hygiene",
        "deal-risk-review", "meeting-next-step-coach", "meeting-to-opportunity")
_PLAYS = {p["key"]: p for p in [*sales_pipeline.PLAYS, *growth_pipeline.PLAYS] if p["key"] in _SIX}


def _writes(play: dict) -> list[int]:
    """Indexes of the steps that perform one of the Play's declared write actions."""
    declared = {item["capability"] for item in play["write_actions"]}
    return [i for i, s in enumerate(play["workflow_steps"])
            if s.get("type") == "invoke_tool" and (s.get("config") or {}).get("capability_id") in declared]


def test_all_six_plays_are_present():
    assert sorted(_PLAYS) == sorted(_SIX)


@pytest.mark.parametrize("key", _SIX)
def test_every_write_follows_an_approval_that_follows_the_analysis(key):
    steps = _PLAYS[key]["workflow_steps"]
    kinds = [s.get("type") for s in steps]
    analysis = kinds.index("agent")
    writes = _writes(_PLAYS[key])
    assert writes, key
    for index in writes:
        gates = [i for i in range(analysis + 1, index) if kinds[i] == "approval"]
        assert gates, f"{key}: write {steps[index]['id']} has no approval after the analysis"


@pytest.mark.parametrize("key", _SIX)
def test_the_engine_halts_at_the_approval_and_never_runs_the_write(key, monkeypatch):
    definition = definition_with_sequential_graph(_PLAYS[key]["workflow_steps"])
    executed: list[str] = []

    class Recording:
        supports_execute = True

        def __init__(self, step_type):
            self.step_type = step_type

        def execute(self, context):
            executed.append(context.step_id)
            if self.step_type == "agent":  # a selection, so the gate has the exact write to show
                return {"ok": True, "selection": {"deal_id": "D-7", "properties": {"x": 1}, "note": "n"}}
            # A read names the connection it ran on; the write after the gate is bound to it.
            return {"ok": True, "record_read_source": {"connector_id": "conn-1"},
                    "opportunity_candidate": {"contact_id": "C-1", "connector_id": "conn-1"}}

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

    client = MagicMock()
    client.rpc.side_effect = rpc
    for name, value in {
        "get_handler": Recording,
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
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", lambda *a, **k: None)

    graph = definition["graph"]
    nodes = _overlay_step_bindings_onto_graph_nodes(graph["nodes"], definition["steps"])  # as execute.py runs it
    status, _, errors, _ = execute_workflow_graph(
        MagicMock(), "org-1", "user-1", "run-1", nodes, graph["edges"], {"DEAL_ID": "D-7"}, client,
    )

    steps = _PLAYS[key]["workflow_steps"]
    gate = next(i for i, s in enumerate(steps) if s.get("type") == "approval")
    assert status == RUN_STATUS_AWAITING_APPROVAL, errors
    assert executed == [s["id"] for s in steps[:gate] if s.get("type") != "approval"]
    assert not any(s["id"] in executed for s in steps[gate:])
