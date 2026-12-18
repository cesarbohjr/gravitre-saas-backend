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
from app.services.gate_write_seal import GATE_SEALS_KEY, SEAL_SPENT_KEY
from app.services.tool_service import _gate_seal_backed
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
    RUN_STATUS_PAUSED,
)
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes
from app.workflows.execution_engine import execute_workflow_graph, resume_workflow_graph
from app.workflows.execution_engine_runtime import (
    expire_approval_gate,
    resume_paused_workflow_graph,
)
from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

_RUNTIME = "app.workflows.execution_engine_runtime"
_PLAYS = {p["key"]: p for p in [*sales_pipeline.PLAYS, *growth_pipeline.PLAYS]}
_SCHEDULED = ("pipeline-progression", "stalled-deal-recovery", "forecast-hygiene", "deal-risk-review")
_READ = {"records": [{"id": "D-7", "properties": {"dealname": "Acme"}}, {"id": "D-9"}]}


class _StepRows:
    """The run's step rows as the F1b provenance check reads them (workflow_steps)."""

    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        assert name == "workflow_steps"
        rows, filters = self.rows, {}

        unset: list[str] = []
        patch: list[dict] = []

        class Query:
            def select(self, *_a):
                return self

            def update(self, values):
                patch.append(values)
                return self

            def eq(self, key, value):
                filters[key] = value
                return self

            def is_(self, key, value):
                assert value == "null"
                unset.append(key.removeprefix("output_snapshot->>"))
                return self

            def limit(self, _n):
                return self

            def execute(self):
                data = [r for r in rows.values() if all(r.get(k) == v for k, v in filters.items())
                        and all((r.get("output_snapshot") or {}).get(k) is None for k in unset)]
                for r in data:
                    for values in patch:
                        r.update(values)
                return SimpleNamespace(data=data)

        return Query()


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
            # The read's source connection comes from execution metadata, never the provider payload.
            return SimpleNamespace(success=True, action="hubspot.deals.search", connector_id="conn-hubspot",
                                   to_step_output=lambda: dict(_READ))
        # The capability dispatch as invoke_capability_with_fallback sends it, then tool_service's
        # F1b check against the run's persisted approval scope: the write reaches the provider
        # only if F1b admits it.
        capability = action.removeprefix("capability.")
        concrete = next(b.action_key for b in CAPABILITY_REGISTRY[capability].bindings if b.vendor == "hubspot")
        call = {k: v for k, v in params.items() if k not in {"_capability_fallback", "preferred_vendor"}}
        call.update(_capability_resolved_from=capability, _capability_resolved_vendor="hubspot")
        block = block_invoke_by_approval_scope(
            invoke_action=concrete, run_row={"required_approvals": 1}, run_parameters=state["params"],
            definition=definition, invoke_params={**call, "connector_id": "conn-hubspot"},
            step_id=_ctx.step_id,
            seal_backed=_gate_seal_backed(SimpleNamespace(client=_StepRows(rows), org_id="org-1", run_id="run-1")))
        if block is not None:
            refused.append(block["error_code"])
            raise ToolValidationError(block["reason"], code=block["error_code"])
        provider.append((concrete, call))
        return SimpleNamespace(success=True, action=concrete, to_step_output=lambda: {"ok": True})

    def create_step(**kw):
        uuid = f"row-{len(rows)}"
        rows[uuid] = {"id": uuid, "org_id": "org-1", "run_id": "run-1", "step_id": kw["step_id"],
                      "step_index": kw["step_index"], "status": "running", "output_snapshot": None}
        return rows[uuid]

    def update_step(client=None, step_uuid=None, status=None, output_snapshot=None, *_a, **_k):
        row = rows[step_uuid]
        row["status"] = status
        if output_snapshot is not None:
            row["output_snapshot"] = output_snapshot
        if _k.get("error_message"):
            row["error_message"] = _k["error_message"]

    def store():
        """A client whose dispatch journal acknowledges the claimed step and its checkpoint."""
        client = MagicMock()

        def rpc(name, args):
            if name != "journal_graph_dispatch":
                return MagicMock()
            step_uuid = args["p_step_uuid"]
            checkpoint = {**args["p_checkpoint"], "journal_step_uuid": step_uuid,
                          "journal_step_id": rows[step_uuid]["step_id"]}
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"accepted": True, "checkpoint": checkpoint}))

        client.rpc.side_effect = rpc
        return client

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
    monkeypatch.setattr("app.workflows.approval_batch_service.get_batch_for_gate", lambda *a, **k: None)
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
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", acknowledge_test_terminal)
    monkeypatch.setattr("app.workflows.repository.merge_run_parameters", merge)  # the gate seal's write

    def go(key: str, answer: str, parameters: dict | None = None, tamper=None, decision: str = "approved",
           tail: list | None = None, then: str | None = None, agent_status: str = "completed"):
        tasks: list[str] = []

        async def agent(_settings, *, step_def, **_k):
            tasks.append(step_def["metadata"]["task"])
            if agent_status == "error":  # the failover chain's result when no provider answered
                return {"source_output": {"status": "error", "answer": "", "summary": "",
                                          "error": "All AI providers failed (openai: not-configured)",
                                          "error_code": "providers_unavailable"}}
            if agent_status == "error_uncoded":  # any other agent error (e.g. moderation)
                return {"source_output": {"status": "error", "answer": "", "summary": "",
                                          "error": "All AI providers failed (spoofed text)"}}
            return {"source_output": {"answer": answer, "summary": "analysis"}, "summary": "analysis"}

        monkeypatch.setattr(handlers, "execute_agent_step_with_handoff", agent)
        definition.update(definition_with_sequential_graph(_PLAYS[key]["workflow_steps"] + (tail or [])))
        nodes = _overlay_step_bindings_onto_graph_nodes(definition["graph"]["nodes"], definition["steps"])
        state["params"].update(parameters or {})
        state["params"][APPROVAL_SCOPE_KEY] = seal_approval_scope(definition)  # as at run creation
        status, _, errors, _ = execute_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", nodes, definition["graph"]["edges"], dict(state["params"]),
            store(),
        )
        assert [a for a, _ in provider if not a.endswith(".read")] == []  # nothing written before approval
        if status == RUN_STATUS_FAILED:  # stopped before a gate that would show no write: never offered
            go.shown, go.refused, go.rows, go.params = {}, refused, rows, state["params"]
            return status, errors, [], tasks
        assert status == RUN_STATUS_AWAITING_APPROVAL, errors
        state["status"] = RUN_STATUS_AWAITING_APPROVAL
        go.shown = json.loads(json.dumps(state["params"]))
        if tamper is not None:
            tamper(state["params"])
        if decision == "expired":  # the system path: no caller can pass "expired" (N2)
            status, _, errors, _ = expire_approval_gate(MagicMock(), "org-1", "run-1", client=store())
        else:
            status, _, errors, _ = resume_workflow_graph(
                MagicMock(), "org-1", "user-1", "run-1", decision=decision, client=store(),
            )
        if then is not None:  # a second gate after the sealed write
            assert status == RUN_STATUS_AWAITING_APPROVAL, errors
            state["status"] = RUN_STATUS_AWAITING_APPROVAL
            status, _, errors, _ = resume_workflow_graph(
                MagicMock(), "org-1", "user-1", "run-1", decision=then, client=store(),
            )
        if status == RUN_STATUS_PAUSED:  # an operator paused the run; the operator resumes it
            state["status"] = RUN_STATUS_PAUSED
            status, _, errors, _ = resume_paused_workflow_graph(
                MagicMock(), "org-1", "user-1", "run-1", client=store())
        writes = [(a, p) for a, p in provider if not a.endswith(".read")]
        go.refused = refused
        go.rows = rows
        go.params = state["params"]
        return status, errors, writes, tasks

    go.rows = rows  # live: a test's own stubs can read the run's step rows mid-run
    return go


# The write's source-of-record verification is stubbed out, so the honesty rollup reports the
# finished run as partial_success (an unverified write); it must not be stopped (failed).
_FINISHED = {RUN_STATUS_COMPLETED, "partial_success"}


# Nexus (S2 empty gate): a gate whose writes' inputs ran but resolved to nothing is never offered.
_NOT_OFFERED = "Approval not requested: no write after this gate has resolved inputs"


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
    assert any(e.startswith(_NOT_OFFERED) for e in errors), errors


def test_meeting_next_step_coach_keeps_its_caller_supplied_deal_write_refused(run):
    """Nexus finding 4: ``$DEAL_ID`` is not a record this run read, so the write is not sealable
    and F1b refuses it, as before option (a). Binding it to a read is an owner decision."""
    status, _, writes, _ = run("meeting-next-step-coach", _answer(note="Send the MAP by Friday"),
                                    {"DEAL_ID": "D-7"})
    assert status == RUN_STATUS_FAILED and writes == []
    assert _shown_writes(run.shown) == []
    assert run.refused and set(run.refused) <= {"approval_scope_mismatch", "approval_scope_args_unsealed"}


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


@pytest.mark.parametrize("read", [
    {"records": [{"id": "D-9"}], "errors": [{"id": "D-7", "message": "x"}]},  # an id in an error list
    {"records": [{"id": "D-9", "owner": {"id": "D-7"}}]},                 # a nested id, not a record
    {"request_id": "D-7", "records": [{"id": "D-9"}]},                    # an envelope id
])
def test_only_a_listed_record_of_the_runs_read_can_be_selected(run, monkeypatch, read):
    """Nexus finding 3: ids outside the read's record lists are not members."""
    import sys

    monkeypatch.setattr(sys.modules[__name__], "_READ", read)
    status, _, writes, _ = run("pipeline-progression", _answer(**_FIELDS))
    assert status == RUN_STATUS_FAILED and writes == []


def test_an_ambient_parameter_cannot_stand_in_for_an_unresolved_selection(run):
    """Nexus finding 7: the stop rule reports the unresolved input, not a later refusal."""
    ambient = {"deal_id": "D-7", "properties": {"hs_next_step": "Call"}}  # every bound field has an ambient twin
    status, errors, writes, _ = run("pipeline-progression", "No deal qualifies.", ambient)
    assert status == RUN_STATUS_FAILED and writes == []
    assert any(e.startswith(_NOT_OFFERED) for e in errors), errors


def test_a_rejected_item_in_the_gates_batch_seals_nothing(run, monkeypatch):
    """Nexus finding 8: approving the gate does not seal a write whose batch item was rejected."""
    monkeypatch.setattr(f"{_RUNTIME}._gate_batch", lambda *_a: {"id": "batch-1", "node_id": "approve-stage-change"})
    monkeypatch.setattr("app.workflows.approval_batch_service.list_items_for_batch",
                        lambda _c, batch_id: [{"status": "approved"}, {"status": "rejected"}] if batch_id == "batch-1" else [])
    status, errors, writes, _ = run("pipeline-progression", _answer(**_FIELDS))
    assert status == RUN_STATUS_FAILED and writes == []
    assert any("was rejected" in e for e in errors), errors
    assert not (run.params.get(APPROVAL_SCOPE_KEY) or {}).get(GATE_SEALS_KEY)


def test_a_seal_the_gate_decision_does_not_carry_is_refused_at_dispatch(run, monkeypatch):
    """Nexus finding 1, end to end: a seal in the run scope without the settled decision is refused."""
    monkeypatch.setattr(f"{_RUNTIME}._record_gate_decision", lambda *_a, **_k: None)
    status, _, writes, _ = run("pipeline-progression", _answer(**_FIELDS))
    assert status == RUN_STATUS_FAILED and writes == []
    assert run.refused == ["approval_scope_seal_unverified"]



def test_an_expired_gate_writes_nothing_records_the_stop_and_returns_the_objective(run, monkeypatch):
    """Nexus condition 4: an unanswered gate expires; no write, the stop is recorded, a member takes over."""
    handed_back: list[tuple] = []
    monkeypatch.setattr("app.services.objective_continuation.return_objective_to_member",
                        lambda _c, org, objective, **kw: handed_back.append((org, objective, kw["reason"])))
    status, errors, writes, _ = run("pipeline-progression", _answer(**_FIELDS),
                                    {"play": {"key": "pipeline-progression", "objective_id": "obj-1"}},
                                    decision="expired")
    assert status == RUN_STATUS_FAILED and writes == []
    assert errors == ["Approval gate expired; nothing was written"]
    decisions = [r["output_snapshot"] for r in run.rows.values() if r["step_id"] == "approve-stage-change"]
    assert [(d["approved"], d["decision"]) for d in decisions] == [(False, "expired")]
    assert not (run.params.get(APPROVAL_SCOPE_KEY) or {}).get(GATE_SEALS_KEY)
    assert handed_back == [("org-1", "obj-1", "approval_gate_expired")]


def test_an_expired_gate_without_an_objective_hands_nothing_back(run, monkeypatch):
    handed_back: list = []
    monkeypatch.setattr("app.services.objective_continuation.return_objective_to_member",
                        lambda *a, **k: handed_back.append(a))
    status, _, writes, _ = run("pipeline-progression", _answer(**_FIELDS), decision="expired")
    assert status == RUN_STATUS_FAILED and writes == [] and handed_back == []


def test_a_seal_is_spent_once_its_write_step_completed(run, monkeypatch):
    """Nexus condition 2: one seal, one write. A completed write step leaves the seal unusable."""
    from app.services import gate_write_seal

    seen: list[bool] = []
    real = gate_write_seal.gate_seal_is_current

    def spy(client, org, run_id, seal):
        result = real(client, org, run_id, seal)
        seen.append(result)
        return result

    monkeypatch.setattr(gate_write_seal, "gate_seal_is_current", spy)
    status, errors, writes, _ = run("pipeline-progression", _answer(**_FIELDS))
    assert status in _FINISHED and len(writes) == 1, errors
    assert seen == [True]  # checked at the one dispatch, while the step was still running
    # The write step's row is now completed: the same seal no longer backs a dispatch.
    seal = run.params[APPROVAL_SCOPE_KEY][GATE_SEALS_KEY][0]
    assert real(_StepRows(run.rows), "org-1", "run-1", seal) is False



_SECOND_GATE = [
    {"id": "approve-follow-up", "name": "Approve follow-up", "type": "approval",
     "config": {"reason": "Confirms the follow-up", "required_approvals": 1}},
    {"id": "summarize", "name": "Summarize", "type": "agent", "metadata": {"task": "Summarize the change."}},
]


@pytest.mark.parametrize(("then", "expected"), [("approved", _FINISHED), ("rejected", {RUN_STATUS_FAILED})])
def test_a_second_gate_after_the_sealed_write_resumes(run, then, expected):
    """Nexus 7677396862: the seal's spend binding on the first gate's decision row must not make
    the carried-state check refuse a later resume (approve or reject at the second gate)."""
    status, errors, writes, _ = run("pipeline-progression", _answer(**_FIELDS), tail=_SECOND_GATE, then=then)
    assert status in expected, errors
    assert "Resume checkpoint does not match the run's approved definition" not in errors
    assert len(writes) == 1  # the sealed write ran once, before the second gate
    gate = next(r for r in run.rows.values() if r["step_id"] == "approve-stage-change")
    assert gate["output_snapshot"][SEAL_SPENT_KEY]  # the approval stayed bound to its one attempt


def test_an_operator_pause_after_the_sealed_write_resumes(run, monkeypatch):
    """Nexus 7677396862: an operator pause and resume after the sealed write is not refused."""
    from app.services.agent_interrupt_service import AgentExecutionInterrupted

    paused: list[bool] = []

    def interrupt(*_a, **_k):
        written = any(r["step_id"] == "advance-deal" and r["status"] == "completed" for r in run.rows.values())
        if written and not paused:
            paused.append(True)
            raise AgentExecutionInterrupted("pause", "workflow_run", "run-1")

    monkeypatch.setattr(f"{_RUNTIME}.enforce_interrupt", interrupt)
    status, errors, writes, _ = run("pipeline-progression", _answer(**_FIELDS), tail=_SECOND_GATE[1:])
    assert paused == [True]
    assert status in _FINISHED, errors
    assert len(writes) == 1


def test_a_static_dollar_alias_is_ambient_and_never_sealable(run, monkeypatch):
    """Nexus 7676533747 item 2: ``params: {"deal_id": "$DEAL_ID"}`` resolves from the caller too."""
    import copy

    play = copy.deepcopy(_PLAYS["pipeline-progression"])
    write = next(s for s in play["workflow_steps"] if s.get("type") == "invoke_tool"
                 and "deal" in str((s.get("config") or {}).get("action")) and "update" in str(s["config"]["action"]))
    write["config"]["params"] = {**(write["config"].get("params") or {}), "deal_id": "$DEAL_ID"}
    write["config"]["param_sources"].pop("deal_id")
    monkeypatch.setitem(_PLAYS, "pipeline-progression", play)
    status, _, writes, _ = run("pipeline-progression", _answer(**_FIELDS), {"DEAL_ID": "D-404"})
    assert status == RUN_STATUS_FAILED and writes == []
    assert _shown_writes(run.shown) == []


@pytest.mark.parametrize("read", [
    {"records": [{"id": "D-9", "associations": {"deals": [{"id": "D-7"}]}}]},  # an associated record
    {"records": [{"id": "D-9"}], "failures": [{"id": "D-7"}]},                 # a failure list
    {"records": [{"id": "D-9"}], "paging": {"pages": [{"id": "D-7"}]}},         # paging
])
def test_only_the_reads_top_level_records_are_members(run, monkeypatch, read):
    import sys

    monkeypatch.setattr(sys.modules[__name__], "_READ", read)
    status, _, writes, _ = run("pipeline-progression", _answer(**_FIELDS))
    assert status == RUN_STATUS_FAILED and writes == []


# --- Nexus (S2 empty gate): no analysis, no empty approval ----------------------------------------

_OBJECTIVE = {"play": {"key": "forecast-hygiene", "objective_id": "obj-1"}}


@pytest.fixture
def handed_back(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr("app.services.objective_continuation.return_objective_to_member",
                        lambda _c, org, objective, **kw: calls.append((org, objective, kw["reason"])))
    return calls


def test_no_model_provider_fails_the_analysis_and_no_gate_is_offered(run, handed_back):
    status, errors, writes, _ = run("forecast-hygiene", "", _OBJECTIVE, agent_status="error")
    assert errors == ["Workflow agent reported an error"]  # never the provider's text
    assert status == RUN_STATUS_FAILED and writes == []
    assert run.shown == {}  # stopped before the gate: nothing shown, nothing sealed
    assert not (run.params.get(APPROVAL_SCOPE_KEY) or {}).get(GATE_SEALS_KEY)
    failed = [r for r in run.rows.values() if r.get("status") == "failed"]
    assert [r.get("error_message") for r in failed] == ["Workflow agent reported an error"]
    assert not [r for r in run.rows.values() if r.get("status") == "completed"
                and "analy" in str(r.get("step_id"))]  # the analysis is never recorded completed
    assert handed_back == [("org-1", "obj-1", "providers_unavailable")]


def test_any_other_agent_error_fails_as_agent_step_error_whatever_its_text(run, handed_back):
    status, errors, writes, _ = run("forecast-hygiene", "", _OBJECTIVE, agent_status="error_uncoded")
    assert status == RUN_STATUS_FAILED and writes == [] and run.shown == {}
    assert errors == ["Workflow agent reported an error"]
    assert handed_back == [("org-1", "obj-1", "agent_step_error")]


def test_a_gate_whose_writes_resolved_nothing_is_never_offered_and_consent_is_kept(run, handed_back):
    """Nexus ruling: the analysis ran and selected nothing (nothing qualified), so the run stops
    before the gate with the exact reason, but the Objective keeps its continuation consent."""
    status, errors, writes, _ = run("forecast-hygiene", "No deal qualifies this week.", _OBJECTIVE)
    assert status == RUN_STATUS_FAILED and writes == []
    assert run.shown == {} and not (run.params.get(APPROVAL_SCOPE_KEY) or {}).get(GATE_SEALS_KEY)
    assert errors == [f"{_NOT_OFFERED} (fix-deal); nothing was written"]
    assert handed_back == []


_UNRESOLVED_TAIL = [  # a second write fed by the analysis whose input the analysis did not give
    {"id": "log-task", "name": "Log the correction", "type": "invoke_tool",
     "config": {"action": "capability.crm.task.create", "tool_action": "capability.crm.task.create",
                "capability_id": "crm.task.create",
                "param_sources": {"deal_id": {"from_step": "forecast-hygiene-analyze", "path": ["selection", "deal_id"]},
                                  "body": {"from_step": "forecast-hygiene-analyze", "path": ["selection", "note"]}}}},
]


def test_k9_a_partial_gate_is_offered_with_only_its_resolved_writes(run, handed_back):
    answer = _answer(deal_id="D-7", properties={"hs_next_step": "Call"})  # no note: log-task is unresolved
    run("forecast-hygiene", answer, _OBJECTIVE, tail=_UNRESOLVED_TAIL)
    assert [w["node_id"] for w in _shown_writes(run.shown)] == ["fix-deal"]
    assert handed_back == []


def test_control_a_selection_still_reaches_the_gate_with_its_exact_write(run, handed_back):
    status, errors, writes, _ = run("forecast-hygiene", _answer(**_FIELDS), _OBJECTIVE)
    assert status in _FINISHED, errors
    shown = _shown_writes(run.shown)
    assert len(shown) == 1 and shown[0]["arguments"]["deal_id"] == "D-7"
    assert len(writes) == 1 and handed_back == []
