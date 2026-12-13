"""Owner decision 2 (#638): the sales Plays resolve their write inputs inside the run.

The analysis returns the fields its write needs as one JSON object. An id field must be a record
the run's own read returned. The write binds those fields from the analysis step. When the analysis
selects nothing usable, the write stops before any provider call, and the run fails with the reason
recorded.

The engine runs the installed definition with the real agent and invoke_tool handlers; only the
provider call, the model and the run store are stubbed. Each run halts at the gate with nothing
written, is approved, and resumes through the runtime's own trusted-resume checks.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.capability_ontology.registry import CAPABILITY_REGISTRY
from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import growth_pipeline, sales_pipeline
from app.services.gate_write_seal import GATE_SEALS_KEY
from app.services.tool_types import ToolValidationError
from app.services.workflow_approval_scope import (
    APPROVAL_SCOPE_KEY,
    block_invoke_by_approval_scope,
    seal_approval_scope,
)
from app.workflows import handlers
from app.workflows.constants import (
    RUN_STATUS_AWAITING_APPROVAL,
    RUN_STATUS_COMPLETED,
    RUN_STATUS_FAILED,
)
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes
from app.workflows.execution_engine import execute_workflow_graph, resume_workflow_graph

_RUNTIME = "app.workflows.execution_engine_runtime"
_PLAYS = {p["key"]: p for p in [*sales_pipeline.PLAYS, *growth_pipeline.PLAYS]}
_SCHEDULED = ("pipeline-progression", "stalled-deal-recovery", "forecast-hygiene", "deal-risk-review")
_READ = {"records": [{"id": "D-7", "properties": {"dealname": "Acme"}}, {"id": "D-9"}]}


@pytest.fixture
def run(monkeypatch):
    """Execute to the gate, approve, resume: the real runtime against an in-memory run store."""
    provider: list[tuple[str, dict]] = []
    refused: list[str] = []
    rows: dict[str, dict] = {}
    state: dict = {"status": "running", "params": {}}

    def invoke(_ctx, action, params, **_k):
        if action.endswith(".read"):
            provider.append((action, dict(params)))
            return SimpleNamespace(success=True, action=action, to_step_output=lambda: dict(_READ))
        # The capability dispatch as invoke_capability_with_fallback sends it, then tool_service's
        # F1b check against the run's persisted approval scope: the write reaches the provider
        # only if F1b admits it.
        capability = action.removeprefix("capability.")
        concrete = next(b.action_key for b in CAPABILITY_REGISTRY[capability].bindings if b.vendor == "hubspot")
        call = {k: v for k, v in params.items() if k not in {"_capability_fallback", "preferred_vendor"}}
        call.update(_capability_resolved_from=capability, _capability_resolved_vendor="hubspot")
        block = block_invoke_by_approval_scope(
            invoke_action=concrete, run_row={"required_approvals": 1}, run_parameters=state["params"],
            definition=definition, invoke_params={**call, "connector_id": "conn-hubspot"})
        if block is not None:
            refused.append(block["error_code"])
            raise ToolValidationError(block["reason"], code=block["error_code"])
        provider.append((concrete, call))
        return SimpleNamespace(success=True, action=concrete, to_step_output=lambda: {"ok": True})

    def create_step(**kw):
        uuid = f"row-{len(rows)}"
        rows[uuid] = {"id": uuid, "step_id": kw["step_id"], "step_index": kw["step_index"],
                      "status": "running", "output_snapshot": None}
        return rows[uuid]

    def update_step(client=None, step_uuid=None, status=None, output_snapshot=None, *_a, **_k):
        row = rows[step_uuid]
        row["status"] = status
        if output_snapshot is not None:
            row["output_snapshot"] = output_snapshot

    def merge(_client, _run_id, patch):
        state["params"].update(patch)
        return state["params"]

    monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda _ctx: None)
    monkeypatch.setattr("app.services.action_selection_gate.gate_workflow_invoke", lambda *, action, args: action)
    monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", invoke)
    monkeypatch.setattr(handlers, "_attach_step_verification", lambda _c, _a, _p, _r, snapshot: snapshot)
    monkeypatch.setattr("app.services.agent_activity_notifications.notify_agent_started", lambda *a, **k: None)
    monkeypatch.setattr("app.services.agent_activity_notifications.notify_agent_completed", lambda *a, **k: None)
    monkeypatch.setattr("app.workflows.approval_batch_service.get_active_batch_for_run", lambda *a, **k: None)
    definition: dict = {}
    for name, value in {
        "enforce_interrupt": lambda *a, **k: None,
        "resolve_active_branch": lambda _o: None,
        "should_skip_for_branch": lambda *a, **k: False,
        "create_step": create_step,
        "claim_pending_step": lambda *a, **k: None,
        "set_step_running": lambda *a, **k: None,
        "update_step": update_step,
        "emit_execute_step_completed": lambda *a, **k: None,
        "emit_execute_step_failed": lambda *a, **k: None,
        "write_audit_event": lambda *a, **k: None,
        "get_run_with_steps": lambda *a, **k: {"id": "run-1", "status": state["status"], "parameters": state["params"],
                                               "definition_snapshot": definition, "steps": list(rows.values())},
        "update_run": lambda *a, **k: None,
        "merge_run_parameters": merge,
        "try_transition_run": lambda *a, **k: True,
        "try_resume_run": lambda *a, **k: True,
    }.items():
        monkeypatch.setattr(f"{_RUNTIME}.{name}", value)
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", lambda *a, **k: None)
    monkeypatch.setattr("app.workflows.repository.merge_run_parameters", merge)  # the gate seal's write

    def go(key: str, answer: str, parameters: dict | None = None, tamper=None):
        tasks: list[str] = []

        async def agent(_settings, *, step_def, **_k):
            tasks.append(step_def["metadata"]["task"])
            return {"source_output": {"answer": answer, "summary": "analysis"}, "summary": "analysis"}

        monkeypatch.setattr(handlers, "execute_agent_step_with_handoff", agent)
        definition.update(definition_with_sequential_graph(_PLAYS[key]["workflow_steps"]))
        nodes = _overlay_step_bindings_onto_graph_nodes(definition["graph"]["nodes"], definition["steps"])
        state["params"].update(parameters or {})
        state["params"][APPROVAL_SCOPE_KEY] = seal_approval_scope(definition)  # as at run creation
        status, _, errors, _ = execute_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", nodes, definition["graph"]["edges"], dict(state["params"]),
            MagicMock(),
        )
        assert status == RUN_STATUS_AWAITING_APPROVAL, errors
        assert [a for a, _ in provider if not a.endswith(".read")] == []  # nothing written before approval
        state["status"] = RUN_STATUS_AWAITING_APPROVAL
        go.shown = json.loads(json.dumps(state["params"]))
        if tamper is not None:
            tamper(state["params"])
        status, _, errors, _ = resume_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", decision="approved", client=MagicMock(),
        )
        writes = [(a, p) for a, p in provider if not a.endswith(".read")]
        go.refused = refused
        go.rows = rows
        go.params = state["params"]
        return status, errors, writes, tasks

    return go


# The write's source-of-record verification is stubbed out, so the honesty rollup reports the
# finished run as partial_success (an unverified write); it must not be stopped (failed).
_FINISHED = {RUN_STATUS_COMPLETED, "partial_success"}


def _answer(**fields) -> str:
    return "Deal D-7 has gone quiet for 40 days.\n" + json.dumps(fields)


@pytest.mark.parametrize("key", _SCHEDULED)
def test_the_write_targets_the_record_the_analysis_selected_from_the_read(run, key):
    fields = {"deal_id": "D-7", "properties": {"hs_next_step": "Call"}, "note": "Champion left"}
    status, errors, writes, tasks = run(key, _answer(**fields))
    assert status in _FINISHED, errors
    assert len(writes) == 1 and writes[0][1]["deal_id"] == "D-7"
    assert "JSON object" in tasks[0] and "record ids" in tasks[0]


@pytest.mark.parametrize("key", _SCHEDULED)
@pytest.mark.parametrize("answer", [
    "No deal qualifies this week.",                                   # nothing selected
    _answer(deal_id="D-404", properties={"x": 1}, note="n"),          # not a record the run read
    _answer(properties={"x": 1}, note="n"),                           # id missing
])
def test_missing_or_foreign_evidence_stops_the_run_before_any_write(run, key, answer):
    status, errors, writes, _ = run(key, answer)
    assert status == RUN_STATUS_FAILED
    assert writes == []
    assert any("not resolved in this run" in e for e in errors), errors


def test_meeting_next_step_coach_logs_the_note_on_the_triggering_deal(run):
    status, errors, writes, _ = run("meeting-next-step-coach", _answer(note="Send the MAP by Friday"),
                                    {"DEAL_ID": "D-7"})
    assert status in _FINISHED, errors
    assert writes[0][1]["deal_id"] == "D-7" and writes[0][1]["body"] == "Send the MAP by Friday"


def test_meeting_to_opportunity_without_proposed_properties_creates_nothing(run):
    status, _, writes, _ = run("meeting-to-opportunity", "Not qualified yet.", {"CONTACT_ID": "C-1"})
    assert status == RUN_STATUS_FAILED and writes == []


# --- #638 option (a): the gate shows the exact write and approving seals exactly that ---------

_FIELDS = {"deal_id": "D-7", "properties": {"hs_next_step": "Call"}, "note": "Champion left"}


def _shown_writes(params: dict) -> list[dict]:
    checkpoint = params.get("_graph_execution") or {}
    context = checkpoint.get("approval_context") or params.get("approval_context") or {}
    return context.get("proposed_writes") or []


@pytest.mark.parametrize("key", _SCHEDULED)
def test_the_approver_sees_the_exact_write_and_approval_seals_exactly_it(run, key):
    status, errors, writes, _ = run(key, _answer(**_FIELDS))
    assert status in _FINISHED, errors
    shown = _shown_writes(run.shown)
    assert len(shown) == 1 and shown[0]["arguments"]["deal_id"] == "D-7"
    seals = run.params[APPROVAL_SCOPE_KEY][GATE_SEALS_KEY]
    assert [{k: v for k, v in s.items() if k != "gate_node_id"} for s in seals] == shown
    # The provider received the sealed record and values, nothing ambient.
    sent = {k: v for k, v in writes[0][1].items() if not k.startswith("_capability_")}
    assert sent == {k: v for k, v in shown[0]["arguments"].items() if not k.startswith("_capability_")}


def test_a_write_that_differs_from_what_the_approver_was_shown_is_not_run(run):
    def tamper(params):
        _shown_writes(params)[0]["arguments"]["deal_id"] = "D-9"

    status, errors, writes, _ = run("pipeline-progression", _answer(**_FIELDS), tamper=tamper)
    assert status == RUN_STATUS_FAILED and writes == []
    assert any("differs from the write the approver was shown" in e for e in errors), errors
    assert not (run.params.get(APPROVAL_SCOPE_KEY) or {}).get(GATE_SEALS_KEY)


def test_a_write_whose_step_arguments_differ_from_its_seal_stops_before_the_provider(run, monkeypatch):
    from app.services import gate_write_seal

    real = gate_write_seal.seal_gate_writes

    def seal_other_record(client, run_id, parameters, gate, writes):
        other = [{**w, "arguments": {**w["arguments"], "deal_id": "D-9"}} for w in writes]
        return real(client, run_id, parameters, gate, other)

    monkeypatch.setattr(gate_write_seal, "seal_gate_writes", seal_other_record)
    status, errors, writes, _ = run("pipeline-progression", _answer(**_FIELDS))
    assert status == RUN_STATUS_FAILED and writes == []
    assert any("differ from the approved write" in e for e in errors), errors


@pytest.mark.parametrize("key", _SCHEDULED)
def test_two_json_objects_select_nothing_and_stop_before_any_write(run, key):
    answer = "Two candidates.\n" + json.dumps(_FIELDS) + "\n" + json.dumps({**_FIELDS, "deal_id": "D-9"})
    status, _, writes, _ = run(key, answer)
    assert status == RUN_STATUS_FAILED and writes == []
    assert _shown_writes(run.shown) == []  # nothing sealable was shown, so nothing was sealed


def test_the_runs_own_read_is_kept_as_its_baseline_evidence(run):
    run("pipeline-progression", _answer(**_FIELDS))
    evidence = [r["output_snapshot"]["baseline_evidence"] for r in run.rows.values()
                if isinstance(r.get("output_snapshot"), dict) and "baseline_evidence" in r["output_snapshot"]]
    assert len(evidence) == 1
    assert evidence[0]["recordIds"] == ["D-7", "D-9"] and evidence[0]["basis"] == "run_read"
