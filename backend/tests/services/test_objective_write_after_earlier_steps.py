"""M1 (e): an approved Objective write still matches its seal after earlier steps.

Integration's paired run (#638, 7656644948) approved a prepared SLA Rescue run.
Both reads and the analysis completed, then the governed status write was refused
with ``approval_scope_args_mismatch``. The runtime merges ``upstream_outputs`` and
``skipped_nodes`` into every step's parameters, ``params_for_step`` starts from
those parameters, and the approval fingerprint covers every argument except
dispatch metadata. So the invoke arguments carried two runtime keys that the
sealed ``{connector_id, ticket_id, status}`` never had. A write that runs first
has empty-but-present keys too, so no approved Objective write could match once
it ran through the graph runtime.

These tests drive the runtime's own ``_execute_graph_node`` over the compiled
four-node graph (get -> activities -> analyze -> update_status) with the real
``InvokeToolHandler`` and ``params_for_step``. Only persistence and the provider
call are stubbed; the stub runs the same ``block_invoke_by_approval_scope`` call
``invoke_tool`` makes, with the same arguments.
"""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.services import objective_capability_binding as binding
from app.services.tool_service import params_for_step
from app.services.tool_types import NormalizedResult
from app.services.workflow_approval_scope import (
    block_invoke_by_approval_scope,
    seal_approval_scope,
)
from app.workflows import execution_engine_runtime as runtime
from app.workflows import handlers
from tests.services.test_objective_approved_run_arguments import (
    EXPECTED,
    _stored_definition,
)
from tests.services.test_objective_execute_refusals import (
    ACTION,
    CONNECTOR,
    ENV,
    SCOPE,
    _prepared_plan,
)

ORDER = ["freshservice.tickets.get", "freshservice.tickets.activities", "agent", ACTION]


def _candidate() -> dict:
    return binding.compile_objective_approval_candidate(
        scope=SCOPE, prepared_plan=_prepared_plan(), definition=_stored_definition())


class _Run:
    """One approved run through the runtime's node executor, recording each dispatch."""

    def __init__(self, monkeypatch, candidate: dict, *, tamper=None, run_parameters: dict | None = None, acknowledge_journal=True):
        self.definition = candidate["definition"]
        self.parameters = run_parameters if run_parameters is not None else {
            "approval_scope": candidate["approval_scope"], "_core_objective_environment": ENV}
        self.run_row = {"required_approvals": 1, "parameters": self.parameters,
                        "definition_snapshot": self.definition}
        self.dispatched: list[tuple[str, dict, dict | None]] = []
        self.merged: dict[str, dict] = {}
        self.tamper = tamper
        self.acknowledge_journal = acknowledge_journal
        self.journals = []
        monkeypatch.setattr(runtime, "create_step", lambda **_k: {"id": "step-uuid"})
        monkeypatch.setattr(runtime, "claim_pending_step", lambda *_a, **_k: None)  # no pre-created rows
        for name in ("set_step_running", "update_step", "emit_execute_step_completed", "enforce_interrupt"):
            monkeypatch.setattr(runtime, name, lambda *_a, **_k: None)
        monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda _ctx: None)
        monkeypatch.setattr(handlers, "_attach_step_verification", lambda _c, _a, _p, _r, snapshot: snapshot)
        monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", self._dispatch)
        real_get_handler = runtime.get_handler

        def get_handler(step_type):
            if step_type == "invoke_tool":
                return real_get_handler(step_type)
            return SimpleNamespace(supports_execute=True, execute=self._agent)

        monkeypatch.setattr(runtime, "get_handler", get_handler)

    def _journal_rpc(self, name, args):
        assert name == "journal_graph_dispatch"
        assert (args["p_org_id"], args["p_run_id"], args["p_step_uuid"], args["p_recovery_token"]) == (
            SCOPE.org_id, "run-m1e", "step-uuid", None)
        checkpoint = deepcopy(args["p_checkpoint"])
        assert checkpoint["pause_reason"] == "executor_in_flight"
        self.journals.append(deepcopy(args))
        result = {"accepted": self.acknowledge_journal, "checkpoint": {**checkpoint,
                  "journal_step_uuid": args["p_step_uuid"],
                  "journal_step_id": checkpoint["paused_at_node"]}}
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=result))

    def _agent(self, context):
        self.merged["agent"] = dict(context.parameters)
        self.dispatched.append(("agent", {}, None))
        return {"analysis": ""}  # DISABLE_AI: degraded, empty, as in Integration's run

    def _dispatch(self, context, action, invoke_params, **_kwargs):
        self.merged[action] = dict(context.parameters)
        params = dict(invoke_params)
        if self.tamper:
            self.tamper(action, params)
        cid = params.get("connector_id")
        # Exactly the call invoke_tool makes before any provider dispatch.
        block = block_invoke_by_approval_scope(
            invoke_action=action, run_row=self.run_row, run_parameters=self.parameters,
            definition=self.definition, invoke_params={**params, **({"connector_id": cid} if cid else {})})
        self.dispatched.append((action, params, block))
        if block is not None:
            return NormalizedResult(success=False, action=action, error_code=block["error_code"],
                                    error_message=block["reason"])
        return NormalizedResult(success=True, action=action, connector_id=cid, data={"ok": True})

    def execute(self) -> list[runtime._NodeRunResult]:
        graph, batches = runtime._graph_from_run({"definition_snapshot": self.definition})
        ctx = runtime._GraphRunContext(
            settings=SimpleNamespace(), org_id=SCOPE.org_id, user_id="requester", run_id="run-m1e", graph=graph,
            edge_dicts=[{"from_node_id": a, "to_node_id": b} for a, b in graph.edges],
            parameters=dict(self.parameters), client=SimpleNamespace(rpc=self._journal_rpc), environment_name=ENV,
            node_outputs={}, skipped_nodes=[])
        results = []
        for index, batch in enumerate(batches):
            for node_id in batch:
                result = runtime._execute_graph_node(ctx, node_id, index)
                results.append(result)
                if result.halt:
                    return results
        return results


def test_approved_write_after_both_reads_and_analysis_runs_in_scope(monkeypatch):
    run = _Run(monkeypatch, _candidate())
    results = run.execute()
    assert [r.halt for r in results] == [None, None, None, None]
    assert [action for action, _p, _b in run.dispatched] == ORDER
    assert [block for _a, _p, block in run.dispatched] == [None, None, None, None]
    write = next(params for action, params, _b in run.dispatched if action == ACTION)
    # Exactly the reviewed arguments plus the dispatcher's scope (excluded from the fingerprint).
    assert {k: v for k, v in write.items() if k != "approval_scope"} == EXPECTED[ACTION]
    assert write["approval_scope"] == run.parameters["approval_scope"]
    # The runtime context really was there: the write saw both reads upstream.
    assert set(run.merged[ACTION]["upstream_outputs"]) == {"sla-rescue-analyze"}
    assert "skipped_nodes" in run.merged[ACTION]
    # Reads keep their sealed arguments too.
    for action in ORDER[:2]:
        sent = next(params for a, params, _b in run.dispatched if a == action)
        assert {k: sent[k] for k in EXPECTED[action]} == EXPECTED[action]


@pytest.mark.parametrize("change", ["status", "ticket_id", "connector_id", "extra"])
def test_unapproved_argument_change_after_earlier_steps_is_refused_before_dispatch(monkeypatch, change):
    def tamper(action, params):
        if action == ACTION:
            params[change] = {"status": 5, "ticket_id": 43, "connector_id": "another-connector",
                              "extra": "unreviewed"}[change]

    run = _Run(monkeypatch, _candidate(), tamper=tamper)
    results = run.execute()
    assert results[-1].halt == "failed"
    assert "approval_scope_args_mismatch" in (results[-1].error or "")
    assert [(a, b and b["error_code"]) for a, _p, b in run.dispatched] == [
        ("freshservice.tickets.get", None), ("freshservice.tickets.activities", None), ("agent", None),
        (ACTION, "approval_scope_args_mismatch")]


def test_unacknowledged_dispatch_journal_refuses_provider_write(monkeypatch):
    run = _Run(monkeypatch, _candidate(), acknowledge_journal=False)
    results = run.execute()
    assert results[-1].halt == "failed"
    assert results[-1].error == "graph_dispatch_journal_unavailable"
    assert run.journals
    assert ACTION not in [a for a, _, _ in run.dispatched]


def test_tampered_definition_after_approval_is_still_refused(monkeypatch):
    candidate = _candidate()
    tampered = deepcopy(candidate)
    node = next(n for n in tampered["definition"]["graph"]["nodes"]
                if (n.get("config") or {}).get("action") == ACTION)
    node["config"]["params"]["status"] = 5
    run = _Run(monkeypatch, tampered)
    run.execute()
    assert run.dispatched[-1][0] == ACTION
    assert run.dispatched[-1][2]["error_code"] == "approval_scope_digest_mismatch"


def test_nothing_the_runtime_adds_reaches_the_approved_write(monkeypatch):
    run = _Run(monkeypatch, _candidate())
    run.execute()
    assert set(run.merged[ACTION]) > set(run.parameters)  # It does add some.
    assert set(run.dispatched[-1][1]) == {"approval_scope", "connector_id", "ticket_id", "status"}


@pytest.mark.parametrize(("event", "sent"), [
    ({"event": "e1", "priority": 4, "status": 2, "ticket_id": 99, "body": {"a": 1}}, True),
    ({"connector_id": "the-event-names-a-connection"}, False),
])
def test_an_events_body_neither_changes_nor_blocks_what_was_approved(event, sent):
    cfg = {"action": ACTION, **({"connector_id": CONNECTOR} if sent else {}), "params": {"ticket_id": 42, "status": 4}}
    definition = {"steps": [{"id": "only", "type": "invoke_tool", "config": cfg}]}
    parameters = {**event, "approval_scope": seal_approval_scope(definition)}
    payload = params_for_step("invoke_tool", cfg, parameters)
    assert (payload["ticket_id"], payload["status"]) == (42, 4) and "priority" not in payload and "body" not in payload
    refused = block_invoke_by_approval_scope(invoke_action=ACTION, run_row={"required_approvals": 1}, run_parameters=parameters,
                                             definition=definition, invoke_params=payload)
    assert (refused is None) is sent  # A connection nobody reviewed is still refused.


def test_single_step_approved_write_is_unchanged():
    cfg = {"action": ACTION, "connector_id": CONNECTOR, "params": {"ticket_id": 42, "status": 4}}
    definition = {"steps": [{"id": "only", "type": "invoke_tool", "config": cfg}]}
    context = {"approval_scope": seal_approval_scope(definition), "_core_objective_environment": ENV,
               "play": {"key": "sla-rescue"}, "upstream_outputs": {}, "skipped_nodes": []}
    payload = params_for_step("invoke_tool", cfg, context)
    assert payload == {"connector_id": CONNECTOR, "ticket_id": 42, "status": 4, "approval_scope": context["approval_scope"]}
    assert block_invoke_by_approval_scope(invoke_action=ACTION, run_row={"required_approvals": 1},
                                          run_parameters=context, definition=definition,
                                          invoke_params=payload) is None


def test_reviewed_step_that_binds_a_runtime_key_keeps_it():
    """Only unbound context is dropped: an explicit reviewed binding still reaches the provider."""
    cfg = {"action": ACTION, "connector_id": CONNECTOR,
           "params": {"ticket_id": 42, "status": 4, "skipped_nodes": ["reviewed"]}}
    context = {"approval_scope": {"definition_digest": "x"}, "_core_objective_environment": ENV,
               "upstream_outputs": {"a": {}}, "skipped_nodes": ["runtime"]}
    payload = params_for_step("invoke_tool", cfg, context)
    assert payload["skipped_nodes"] == ["reviewed"] and "upstream_outputs" not in payload


def test_reads_and_unapproved_runs_keep_parameters_but_all_approved_writes_isolate_context():
    """Static sealed writes use one boundary independent of entry surface."""
    context = {"upstream_outputs": {"a": {}}, "skipped_nodes": [], "_core_objective_environment": ENV}
    read = params_for_step("invoke_tool", {"action": "freshservice.tickets.get", "params": {"ticket_id": 42}},
                           {**context, "approval_scope": {"definition_digest": "x"}})
    assert "upstream_outputs" in read and "skipped_nodes" in read
    unapproved = params_for_step("invoke_tool", {"action": ACTION, "params": {"ticket_id": 42, "status": 4}}, context)
    assert "upstream_outputs" in unapproved
    ordinary = params_for_step("invoke_tool", {"action": ACTION, "params": {"ticket_id": 42, "status": 4}},
                               {"upstream_outputs": {}, "skipped_nodes": [], "approval_scope": {"definition_digest": "x"}})
    assert "upstream_outputs" not in ordinary and "skipped_nodes" not in ordinary
