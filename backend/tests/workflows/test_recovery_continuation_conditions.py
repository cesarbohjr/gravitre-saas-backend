"""Conditions on continuing a run after stale-run recovery settled its interrupted write (#638).

Nexus ruling 7682749880 accepted Core's continuation path: the sweep settles the
write, completes its step and continues the run through the ordinary queue job,
whose graph execution keeps every completed step's recorded output. These tests
pin the conditions of that ruling and of 7682761944:

(a) a later gated write still stops at its own gate; the run's approval scope,
    seals and consent are untouched;
(b) a later write bound to a field only a provider response carries fails closed
    on the reconciled output (and the S2 Play has no step after its write);
(c) a redelivered ordinary job racing the continuation: one execution of each
    later node, no completed step re-run, one provider write, no duplicate
    completion audit or credit rows;
(f) step retry and run retry are unchanged;
(g) the inline fallback runs the queue job's own handler, and a crash there
    leaves the run for the sweep to flag, never ``failed``;
(h) a continuation that cannot read the run's completed steps is held, never
    restarted from the first node; ordinary jobs keep their behaviour.
"""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import sales_pipeline
from app.workflows import execution_engine_runtime as rt
from app.workflows.constants import RUN_STATUS_AWAITING_APPROVAL
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes
from app.workflows.execution_engine import execute_workflow_graph
from app.workflows.recovery_continuation import RECOVERY_CONTINUATION, recovery_job_key
from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

_RUNTIME = "app.workflows.execution_engine_runtime"
FORECAST = next(p for p in sales_pipeline.PLAYS if p["key"] == "forecast-hygiene")
SELECTION = {"deal_id": "9001000", "properties": {"amount": "16000"}}
RECONCILED = {"reconciled": True, "receipt_settlement": "settled", "invoke_action": "hubspot.deals.update",
              "resource_id": "9001000", "outcome_verified": True, "recovered_by": "stale_run_recovery"}
SCOPE = {"approval_scope": {"gate_sealed_writes": {"fix-deal": {"fingerprint": "f1"}}, "consent": {"by": "u2"}}}


class _Rows:
    """``workflow_steps`` reads for the run's prior progress."""

    def __init__(self, rows: list[dict[str, Any]], *, fail: bool = False):
        self.rows, self.fail = rows, fail

    def table(self, name):
        assert name == "workflow_steps", name
        outer = self

        class Q:
            def select(self, *_a, **_k):
                return self

            def eq(self, *_a, **_k):
                return self

            def execute(self):
                if outer.fail:
                    raise RuntimeError("step rows unreadable")
                return SimpleNamespace(data=copy.deepcopy(outer.rows))

        return Q()


def _row(step_id: str, index: int, output: dict[str, Any]) -> dict[str, Any]:
    return {"run_id": "run-1", "step_id": step_id, "step_index": index, "status": "completed", "output_snapshot": output}


def _settled_prefix() -> list[dict[str, Any]]:
    """What the sweep leaves: read, analysis and gate completed; the write completed from its reconciliation."""
    return [
        _row("read-forecast", 0, {"ok": True, "records": [{"id": "9001000"}],
                                  "record_read_source": {"connector_id": "conn-1"}}),
        _row("forecast-hygiene-analyze", 1, {"ok": True, "selection": SELECTION}),
        _row("approve-corrections", 2, {"approved": True, "decision": "approve"}),
        _row("fix-deal", 3, RECONCILED),
    ]


def _engine(monkeypatch, steps: list[dict[str, Any]], client, parameters: dict[str, Any], *,
            continuation: bool = False):
    """Run the real graph engine over ``steps`` with recording handlers and recorded side effects."""
    executed: list[str] = []
    merges: list[dict[str, Any]] = []
    transitions: list[tuple] = []

    class Recording:
        supports_execute = True

        def __init__(self, step_type):
            self.step_type = step_type

        def execute(self, context):
            executed.append(context.step_id)
            if self.step_type == "agent":
                return {"ok": True, "selection": dict(SELECTION)}
            if str(context.step_id).startswith("read-"):
                # The read lists the deal the analysis selects; a record id no read of the run
                # vouches for is never selected (C04 a6), so the write would have no input.
                # It also names the connection it read, which the write is bound to (one connector).
                return {"ok": True, "records": [{"id": SELECTION["deal_id"]}],
                        "record_read_source": {"connector_id": "conn-1"}}
            return {"ok": True}

    for name, value in {
        "get_handler": Recording,
        "enforce_interrupt": lambda *a, **k: None,
        "resolve_active_branch": lambda _o: None,
        "should_skip_for_branch": lambda *a, **k: False,
        "create_step": lambda **kw: {"id": f"row-{kw['step_index']}-{kw['step_id']}"},
        "claim_pending_step": lambda *a, **k: None,
        "set_step_running": lambda *a, **k: None,
        "update_step": lambda *a, **k: None,
        "emit_execute_step_completed": lambda *a, **k: None,
        "emit_execute_step_failed": lambda *a, **k: None,
        "write_audit_event": lambda *a, **k: None,
        "get_run_with_steps": lambda *a, **k: {"steps": []},
        "update_run": lambda *a, **k: None,
        "merge_run_parameters": lambda _c, _r, payload, *a, **k: merges.append(copy.deepcopy(payload)) or {},
        "try_transition_run": lambda *a, **k: transitions.append(a[2:]) or True,
        # Development journals each consequential dispatch through an RPC before its handler runs;
        # these engine-level cases pin continuation behaviour, not the journal (covered by its own suites).
        "_journal_graph_dispatch": lambda *a, **k: None,
    }.items():
        monkeypatch.setattr(f"{_RUNTIME}.{name}", value)
    monkeypatch.setattr("app.workers.workflow_queue.assert_current_workflow_claim_live", lambda: None)
    monkeypatch.setattr("app.workflows.repository.try_transition_run",
                        lambda *a, **k: transitions.append(a[3:5]) or True)
    # The finalizer must acknowledge the terminal it persisted (development's terminal contract).
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", acknowledge_test_terminal)
    definition = definition_with_sequential_graph(steps)
    graph = definition["graph"]
    nodes = _overlay_step_bindings_onto_graph_nodes(graph["nodes"], definition["steps"])
    # Only the sweep's continuation job reuses the run's completed steps; an ordinary job starts the
    # graph and relies on the queue's terminal check and the step claims (development's continuation rule).
    token = RECOVERY_CONTINUATION.set(True) if continuation else None
    try:
        status, _, errors, _ = execute_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", nodes, graph["edges"], parameters, client,
        )
    finally:
        if token is not None:
            RECOVERY_CONTINUATION.reset(token)
    return status, errors, executed, merges, transitions


# (a) ---------------------------------------------------------------------------------------------------------


def test_a_later_gated_write_still_stops_at_its_gate_with_scope_seals_and_consent_untouched(monkeypatch):
    steps = copy.deepcopy(FORECAST["workflow_steps"])
    gate2 = {**copy.deepcopy(steps[2]), "id": "approve-second"}
    write2 = {**copy.deepcopy(steps[3]), "id": "fix-deal-second"}
    parameters = copy.deepcopy(SCOPE)
    status, errors, executed, merges, _ = _engine(
        monkeypatch, [*steps, gate2, write2], _Rows(_settled_prefix()), parameters, continuation=True)

    assert status == RUN_STATUS_AWAITING_APPROVAL, errors
    # Nothing before the second gate ran again, and the second write did not run.
    assert executed == []
    assert parameters == SCOPE  # the run's scope, seals and consent were not changed in memory
    for payload in merges:  # nor in what the engine stored
        assert not ({"approval_scope", "gate_sealed_writes", "consent"} & set(payload)), payload


def test_a_first_gate_is_not_reopened_on_continuation(monkeypatch):
    status, errors, executed, _, _ = _engine(
        monkeypatch, FORECAST["workflow_steps"], _Rows(_settled_prefix()), copy.deepcopy(SCOPE),
        continuation=True)
    assert status == "completed", errors
    assert executed == []


# (b) ---------------------------------------------------------------------------------------------------------


def test_b_a_later_write_bound_to_a_provider_response_field_fails_closed_on_the_reconciled_output():
    from app.workflows.handlers import _refuse_write_with_unresolved_inputs

    cfg = {"action": "hubspot.deals.update",
           "param_sources": {"deal_id": {"from_step": "fix-deal", "path": ["data", "deal", "id"]},
                             "lastmodified": {"from_step": "fix-deal", "path": ["data", "deal", "hs_lastmodifieddate"]}}}
    context = SimpleNamespace(parameters={}, step_outputs={"fix-deal": dict(RECONCILED)})
    with patch("app.services.catalog_write_authority.invoke_action_requires_write_approval", lambda a: True), \
            pytest.raises(Exception) as refused:
        _refuse_write_with_unresolved_inputs("hubspot.deals.update", cfg, {}, context)
    assert getattr(refused.value, "reason_code", None) == "WRITE_INPUT_UNRESOLVED"
    assert "deal_id" in str(refused.value) and "lastmodified" in str(refused.value)


def test_b_no_step_of_the_s2_play_binds_the_write_output():
    steps = FORECAST["workflow_steps"]
    write = next(i for i, s in enumerate(steps) if s["id"] == "fix-deal")
    assert write == len(steps) - 1  # nothing runs after the reconciled write in S2
    blob = json.dumps(steps)
    assert '"from_step": "fix-deal"' not in blob and "steps.fix-deal" not in blob


# (c) ---------------------------------------------------------------------------------------------------------


class _Ledger:
    """One run's durable rows across two job deliveries: run status, step rows (with the step claim),
    completion audit rows, credit rows and provider writes."""

    def __init__(self):
        self.status = "running"
        self.steps: dict[str, dict[str, Any]] = {r["step_id"]: dict(r) for r in _settled_prefix()}
        self.steps["notify"] = {"run_id": "run-1", "step_id": "notify", "step_index": 4, "status": "pending"}
        self.audits: list[tuple] = []
        self.credits: list[str] = []
        self.provider_writes = 1  # the write the dead worker delivered


def _deliver(ledger: _Ledger, steps: list[dict[str, Any]], monkeypatch, *, continuation: bool = False) -> str:
    """One delivery of the run's job through the queue handler's terminal check and the graph engine."""
    if ledger.status in ("completed", "failed", "flagged_for_review", "cancelled", "rejected"):
        return "terminal_skip"  # process_workflow_run_job: redelivered terminal runs never repeat effects

    class Claim:
        def table(self, name):
            assert name == "workflow_steps"
            outer = ledger

            class Q:
                def select(self, *_a, **_k):
                    return self

                def eq(self, *_a, **_k):
                    return self

                def execute(self):
                    return SimpleNamespace(data=[dict(r) for r in outer.steps.values()])

            return Q()

    def claim_pending(_client, *, run_id, org_id, step_id, step_type, started_at):
        row = ledger.steps.get(step_id)
        if row is None or row["status"] != "pending":
            if row is not None and row["status"] != "pending":
                raise rt.StepClaimConflict(step_id)
            return None
        row["status"] = "running"
        return {"id": f"row-{step_id}"}

    class Notify:
        supports_execute = True

        def __init__(self, step_type):
            self.step_type = step_type

        def execute(self, context):
            if context.step_id in ("fix-deal", "fix-deal-second"):
                ledger.provider_writes += 1
            ledger.credits.append(context.step_id)
            return {"ok": True}

    def update_step(*_a, status=None, **_k):
        node = str(_a[1]).removeprefix("row-") if len(_a) > 1 else None
        if node in ledger.steps and status:
            ledger.steps[node]["status"] = status

    for name, value in {
        "get_handler": Notify,
        "enforce_interrupt": lambda *a, **k: None,
        "resolve_active_branch": lambda _o: None,
        "should_skip_for_branch": lambda *a, **k: False,
        "create_step": lambda **kw: {"id": f"row-{kw['step_id']}"},
        "claim_pending_step": claim_pending,
        "set_step_running": lambda *a, **k: None,
        "update_step": update_step,
        "emit_execute_step_completed": lambda *a, **k: None,
        "emit_execute_step_failed": lambda *a, **k: None,
        "write_audit_event": lambda *a, **kw: ledger.audits.append((kw.get("action"), (kw.get("metadata") or {})
                                                                     .get("step_id"))),
        "get_run_with_steps": lambda *a, **k: {"steps": []},
        "update_run": lambda *a, **k: None,
        "merge_run_parameters": lambda *a, **k: {},
        "try_transition_run": lambda *a, **k: True,
    }.items():
        monkeypatch.setattr(f"{_RUNTIME}.{name}", value)

    def finalize(ctx, **kw):
        ledger.status = kw["final_status"]
        return kw["final_status"], [], kw["errors"], False

    monkeypatch.setattr(f"{_RUNTIME}._finalize_run", finalize)
    definition = definition_with_sequential_graph(steps)
    graph = definition["graph"]
    nodes = _overlay_step_bindings_onto_graph_nodes(graph["nodes"], definition["steps"])
    token = RECOVERY_CONTINUATION.set(True) if continuation else None
    try:
        status, *_ = execute_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", nodes, graph["edges"],
                                            copy.deepcopy(SCOPE), Claim())
    finally:
        if token is not None:
            RECOVERY_CONTINUATION.reset(token)
    return status


def test_c_a_redelivered_job_racing_the_continuation_runs_each_later_node_once(monkeypatch):
    """The Redis queue claims at most one job per org:run at a time (``_CLAIM``'s run owner key), so the
    redelivered original job and the ``stale_recovery:`` continuation run one after the other; the second
    finds the run terminal. Each later node runs once, nothing completed re-runs, and the provider holds
    the one write the dead worker delivered."""
    steps = [*copy.deepcopy(FORECAST["workflow_steps"]), {"id": "notify", "type": "noop", "config": {}}]
    ledger = _Ledger()

    first = _deliver(ledger, steps, monkeypatch, continuation=True)  # the sweep's continuation
    second = _deliver(ledger, steps, monkeypatch)  # the original job, redelivered after its lease lapsed

    assert first == "completed" and second == "terminal_skip"
    assert ledger.credits == ["notify"]  # one execution of the one later node; no completed step re-ran
    assert ledger.provider_writes == 1
    completions = [a for a in ledger.audits if a[1] is not None]
    assert len(completions) == len(set(completions))


def test_c_a_concurrent_second_execution_of_a_claimed_later_node_is_refused(monkeypatch):
    steps = [*copy.deepcopy(FORECAST["workflow_steps"]), {"id": "notify", "type": "noop", "config": {}}]
    ledger = _Ledger()
    ledger.steps["notify"]["status"] = "running"  # the other execution already claimed it
    status = _deliver(ledger, steps, monkeypatch)
    assert status == "failed"  # step_claim_conflict: this executor must not run the node
    assert ledger.credits == [] and ledger.provider_writes == 1


def test_c_the_queue_serialises_jobs_of_one_run():
    from app.workers import workflow_queue

    # The claim script passes over a job whose org:run already has a live owner; the Redis tests in
    # tests/workers prove it stays queued and is handed out once that owner is done.
    assert "not (key and redis.call('HGET', KEYS[9], key))" in workflow_queue._CLAIM


# (f) ---------------------------------------------------------------------------------------------------------


def test_f_step_retry_does_not_go_through_prior_progress_seeding(monkeypatch):
    run = {"status": "failed", "parameters": {},
           "steps": [{"id": "s1", "step_id": "read-forecast", "step_index": 0, "status": "completed",
                      "output_snapshot": {"ok": True}},
                     {"id": "s2", "step_id": "forecast-hygiene-analyze", "step_index": 1, "status": "failed",
                      "is_retryable": True}]}
    definition = definition_with_sequential_graph(copy.deepcopy(FORECAST["workflow_steps"]))
    graph = rt._graph.build_execution_graph(definition["graph"]["nodes"], definition["graph"]["edges"])
    calls: list[Any] = []
    monkeypatch.setattr(rt, "get_run_with_steps", lambda *a, **k: run)
    monkeypatch.setattr(rt, "_graph_from_run", lambda _r: (graph, rt._graph.topological_batches(graph)))
    monkeypatch.setattr(rt, "try_transition_run", lambda *a, **k: True)
    monkeypatch.setattr(rt, "merge_run_parameters", lambda *a, **k: {})
    monkeypatch.setattr(rt, "_prior_attempt_progress", lambda *a, **k: calls.append(a) or ({}, 0, True))
    seen: dict[str, Any] = {}

    def batches(ctx, _batches, *, start_batch, skip_nodes_with_outputs):
        seen.update(outputs=dict(ctx.node_outputs), step_index=ctx.step_index, start=start_batch)
        return "completed", [], False

    monkeypatch.setattr(rt, "_run_graph_batches", batches)
    monkeypatch.setattr(rt, "_finalize_run", lambda ctx, **kw: (kw["final_status"], [], kw["errors"], False))
    client = MagicMock()
    rt.retry_workflow_step(SimpleNamespace(), "org-1", "u1", "run-1", "s2", client=client)
    assert calls == []
    assert seen["outputs"] == {"read-forecast": {"ok": True}} and seen["step_index"] == 1


def test_f_run_retry_opens_a_new_run_so_there_is_no_prior_progress():
    import inspect

    from app.routers import workflows

    source = inspect.getsource(workflows.retry_run_alias)
    assert "_execute_workflow_with_context(" in source and 'trigger_type="manual"' in source


def test_f_a_new_run_with_no_rows_starts_at_its_first_node(monkeypatch):
    status, errors, executed, _, _ = _engine(monkeypatch, FORECAST["workflow_steps"], _Rows([]), {})
    assert status == RUN_STATUS_AWAITING_APPROVAL, errors
    assert executed == ["read-forecast", "forecast-hygiene-analyze"]


# (g) ---------------------------------------------------------------------------------------------------------


def test_g_inline_continuation_runs_the_queue_handler_and_a_crash_is_flagged_not_failed(monkeypatch):
    from app.services import stale_run_recovery as srr
    from app.workers import workflow_worker

    finalized: list[dict] = []
    seen_marker: list[bool] = []
    monkeypatch.setattr(workflow_worker, "get_supabase_client", lambda s: MagicMock())
    monkeypatch.setattr(workflow_worker, "get_run_with_steps",
                        lambda *a, **k: {"status": "running", "definition_snapshot": {}, "parameters": {}})

    def crash(**kw):
        seen_marker.append(RECOVERY_CONTINUATION.get())
        raise RuntimeError("worker crashed mid-continuation")

    monkeypatch.setattr(workflow_worker, "execute_workflow_steps", crash)
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome",
                        lambda *a, **k: finalized.append(k))
    monkeypatch.setattr("app.workers.workflow_dispatch.try_enqueue_workflow_run_sync", lambda *a, **k: False)

    out = srr._continue_run(MagicMock(), {"org_id": "org-1", "id": "run-1", "workflow_id": "wf"}, object())
    assert out is None  # the caller then flags the run (settled_continuation_not_queued)
    assert finalized == []  # never finalized as failed
    assert seen_marker == [True]  # the inline job is the recovery continuation
    assert RECOVERY_CONTINUATION.get() is False  # reset after the job


def test_g_a_continuation_whose_queue_answer_was_lost_is_not_also_done_here(monkeypatch):
    from types import SimpleNamespace

    from app.services import stale_run_recovery as srr
    from app.workers import workflow_worker

    def lost(*_a, **_k):
        raise RuntimeError("kept, but the answer was lost")

    done: list = []
    monkeypatch.setattr("app.workers.workflow_dispatch.try_enqueue_workflow_run_sync", lost)
    monkeypatch.setattr(workflow_worker, "process_workflow_run_job", lambda *a, **k: done.append(a) or True)
    run = {"org_id": "org-1", "id": "run-1", "workflow_id": "wf"}
    assert srr._continue_run(MagicMock(), run, SimpleNamespace(workflow_worker_process_isolation_enabled=True)) == "queued_unconfirmed"
    assert srr._continue_run(MagicMock(), run, SimpleNamespace(workflow_queue_fail_closed=True)) == "queued_unconfirmed"
    assert done == []
    assert srr._continue_run(MagicMock(), run, SimpleNamespace()) == "inline" and len(done) == 1

    from app.workers.workflow_queue import QueueAnswerUnknown

    def unknown(*_a, **_k):
        raise QueueAnswerUnknown("not confirmed")

    monkeypatch.setattr("app.workers.workflow_dispatch.try_enqueue_workflow_run_sync", unknown)
    assert srr._continue_run(MagicMock(), run, SimpleNamespace()) == "queued_unconfirmed" and len(done) == 1  # Fail-closed or not.


def test_g_a_queued_job_crash_is_still_finalized_as_before(monkeypatch):
    from app.workers import workflow_worker

    finalized: list[dict] = []
    monkeypatch.setattr(workflow_worker, "get_supabase_client", lambda s: MagicMock())
    monkeypatch.setattr(workflow_worker, "get_run_with_steps",
                        lambda *a, **k: {"status": "running", "definition_snapshot": {}, "parameters": {}})
    monkeypatch.setattr(workflow_worker, "execute_workflow_steps",
                        lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome",
                        lambda *a, **k: finalized.append(k))
    raw = json.dumps({"run_id": "run-1", "org_id": "org-1", "workflow_id": "wf"})
    assert workflow_worker.process_workflow_run_job(SimpleNamespace(), raw) is False
    assert [f["status"] for f in finalized] == ["failed"]


# (h) ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("rows", ["unreadable", "empty"])
def test_h_a_continuation_that_cannot_see_its_completed_steps_is_held_not_restarted(monkeypatch, rows):
    client = _Rows([], fail=True) if rows == "unreadable" else _Rows([])
    token = RECOVERY_CONTINUATION.set(True)
    try:
        status, errors, executed, _, transitions = _engine(
            monkeypatch, FORECAST["workflow_steps"], client, copy.deepcopy(SCOPE))
    finally:
        RECOVERY_CONTINUATION.reset(token)
    assert status == "flagged_for_review" and executed == []
    assert transitions == [("running", "flagged_for_review")]
    assert "not continued" in errors[0]


def test_h_an_ordinary_job_with_unreadable_rows_still_starts_from_the_first_node(monkeypatch):
    status, errors, executed, _, _ = _engine(
        monkeypatch, FORECAST["workflow_steps"], _Rows([], fail=True), {})
    assert status == RUN_STATUS_AWAITING_APPROVAL, errors
    assert executed == ["read-forecast", "forecast-hygiene-analyze"]


def test_h_the_step_list_path_holds_a_continuation(monkeypatch):
    from app.workflows import execute

    transitions: list[tuple] = []
    monkeypatch.setattr("app.workflows.repository.try_transition_run",
                        lambda *a, **k: transitions.append(a[3:5]) or True)
    token = RECOVERY_CONTINUATION.set(True)
    try:
        status, _, _errors, _ = execute._execute_workflow_steps(
            SimpleNamespace(), "org-1", "u1", "run-1", {"steps": [{"id": "s", "type": "noop"}]}, {}, MagicMock())
    finally:
        RECOVERY_CONTINUATION.reset(token)
    assert status == "flagged_for_review" and transitions == [("running", "flagged_for_review")]


def test_h_only_recovery_job_keys_mark_a_continuation(monkeypatch):
    from app.workers import workflow_worker

    seen: list[bool] = []
    monkeypatch.setattr(workflow_worker, "_process_workflow_run_job",
                        lambda *a, **k: seen.append(RECOVERY_CONTINUATION.get()) or True)
    for key in (recovery_job_key("run-1"), "run-1", None):
        workflow_worker.process_workflow_run_job(
            SimpleNamespace(), json.dumps({"run_id": "run-1", "org_id": "o", "workflow_id": "w", "idempotency_key": key}))
    assert seen == [True, False, False]
    assert RECOVERY_CONTINUATION.get() is False
