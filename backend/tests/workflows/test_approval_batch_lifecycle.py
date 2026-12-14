"""Batch approval lifecycle (Nexus 7683816345, ruling on Core 7683803886's finding).

Deciding the last pending item marks a batch ``resolved``. Before this fix:
* the same decide request's resume looked for an *active* batch, found none, and failed (400);
* a later ``/resume approved`` looked the gate's batch up by active status too, found none, and
  so never saw a rejected item: a shown write could be sealed (finding 8 bypassed).

The fake here keeps status, as the database does. The PostgreSQL proof is
``tests/db/test_approval_batch_lifecycle_pg.py``.
"""
from __future__ import annotations

import copy
from unittest.mock import patch

import pytest

import app.workflows.execution_engine_runtime as rt
from app.workflows import approval_batch_service as abs_mod
from app.workflows.graph_model import GraphValidationError
from tests.workflows.test_gov_q1_hold_round2 import _approval_resume, _gate_run


@pytest.fixture(autouse=True)
def _gate_records(monkeypatch):
    """The gate step-row write is tested on its own (test_gov_q1_gate_records)."""
    monkeypatch.setattr(rt, "_record_gate_decision", lambda *a, **k: None)


class _Query:
    def __init__(self, store: dict, table: str) -> None:
        self.store, self.table, self.filters, self.patch = store, table, [], None
        self._order: tuple[str, bool] | None = None
        self._limit: int | None = None

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters.append(lambda r, c=col, v=val: str(r.get(c)) == str(v))
        return self

    def in_(self, col, vals):
        wanted = {str(v) for v in vals}
        self.filters.append(lambda r, c=col: str(r.get(c)) in wanted)
        return self

    def order(self, col, desc=False):
        self._order = (col, desc)
        return self

    def limit(self, n):
        self._limit = n
        return self

    def update(self, patch):
        self.patch = dict(patch)
        return self

    def execute(self):
        rows = [r for r in self.store.setdefault(self.table, []) if all(f(r) for f in self.filters)]
        if self.patch is not None:
            for r in rows:
                r.update(self.patch)
            return type("R", (), {"data": [dict(r) for r in rows]})()
        if self._order:
            col, desc = self._order
            rows = sorted(rows, key=lambda r: str(r.get(col) or ""), reverse=desc)
        if self._limit is not None:
            rows = rows[: self._limit]
        return type("R", (), {"data": [copy.deepcopy(r) for r in rows]})()


class StatusKeepingClient:
    def __init__(self) -> None:
        self.store: dict = {}

    def table(self, name):
        return _Query(self.store, name)


def _seed(client: StatusKeepingClient, *, node="gate", statuses=("pending", "pending"), batch_status="pending"):
    client.store["approval_batches"] = [{"id": "b-1", "org_id": "org-1", "run_id": "run-1", "node_id": node,
                                         "status": batch_status, "created_at": "2026-12-14T00:00:00Z"}]
    client.store["approval_batch_items"] = [
        {"id": f"i-{k}", "batch_id": "b-1", "org_id": "org-1", "item_key": k, "label": k, "status": s,
         "route_to_node_id": "read", "created_at": f"2026-12-14T00:00:0{n}Z"}
        for n, (k, s) in enumerate(zip(("a", "b"), statuses, strict=True))]


def test_the_decide_request_resumes_the_batch_it_just_resolved():
    client = StatusKeepingClient()
    _seed(client)
    updated = abs_mod.apply_batch_decisions(client, batch_id="b-1", org_id="org-1", actor_id="u-2", decisions=[
        {"item_key": "a", "decision": "approved"}, {"item_key": "b", "decision": "approved"}])
    assert updated["status"] == "resolved"
    assert abs_mod.get_active_batch_for_run(client, "org-1", "run-1") is None  # the old dead end

    with patch.object(rt, "resume_workflow_graph", return_value=("completed", [], [], False)) as resume:
        rt.resolve_approval_batch_and_resume(None, "org-1", "u-2", "run-1", batch_id="b-1", client=client,
                                             resolved_in_this_request=True)
    assert resume.call_args.kwargs["decision"] == "approved"


def test_no_caller_resumes_a_resolved_batch_without_resolving_it_in_the_same_request():
    client = StatusKeepingClient()
    _seed(client, statuses=("approved", "approved"), batch_status="resolved")
    with patch.object(rt, "resume_workflow_graph") as resume, pytest.raises(GraphValidationError):
        rt.resolve_approval_batch_and_resume(None, "org-1", "u-2", "run-1", batch_id="b-1", client=client)
    resume.assert_not_called()


def test_resolved_in_this_request_still_needs_a_resolved_batch_of_this_run():
    client = StatusKeepingClient()
    _seed(client, statuses=("approved", "pending"), batch_status="partial")
    with patch.object(rt, "resume_workflow_graph") as resume, pytest.raises(GraphValidationError):
        rt.resolve_approval_batch_and_resume(None, "org-1", "u-2", "run-1", batch_id="b-1", client=client,
                                             resolved_in_this_request=True)
    with pytest.raises(GraphValidationError):
        rt.resolve_approval_batch_and_resume(None, "org-1", "u-2", "run-other", batch_id="b-1", client=client,
                                             resolved_in_this_request=True)
    resume.assert_not_called()


def _seal_flag(client) -> bool:
    seen: dict = {}

    def fake_seal(ctx, gate, approval_context, stored_context, *, rejected_item=False):
        seen["rejected_item"] = rejected_item
        return approval_context

    run = _gate_run(approval_context={"batch_id": "b-1", "proposed_writes": [{"action": "write_action"}]})
    with patch.object(rt, "_seal_approved_gate_writes", side_effect=fake_seal):
        _approval_resume(run, "approved", client)
    return seen["rejected_item"]


def test_resume_after_a_resolved_batch_with_a_rejected_item_never_seals_a_shown_write():
    client = StatusKeepingClient()
    _seed(client, statuses=("approved", "rejected"), batch_status="resolved")
    assert _seal_flag(client) is True


def test_resume_after_a_resolved_all_approved_batch_seals():
    client = StatusKeepingClient()
    _seed(client, statuses=("approved", "approved"), batch_status="resolved")
    assert _seal_flag(client) is False


def test_another_gates_batch_never_vouches_for_this_gate():
    """The context names a batch, but the only one is another gate's: this gate's is missing, so
    a shown write is not sealed (Nexus 7683964102), whatever the other batch's items say."""
    for statuses in (("approved", "rejected"), ("approved", "approved")):
        client = StatusKeepingClient()
        _seed(client, node="other", statuses=statuses, batch_status="resolved")
        assert _seal_flag(client) is True


def test_a_gate_whose_recorded_batch_is_missing_never_seals_a_shown_write():
    """Nexus 7683964102: the context names a batch, the database holds none for this gate."""
    client = StatusKeepingClient()
    client.store["approval_batches"], client.store["approval_batch_items"] = [], []
    assert _seal_flag(client) is True


def test_a_gate_that_never_opened_a_batch_still_seals():
    seen: dict = {}

    def fake_seal(ctx, gate, approval_context, stored_context, *, rejected_item=False):
        seen["rejected_item"] = rejected_item
        return approval_context

    client = StatusKeepingClient()
    run = _gate_run(approval_context={"proposed_writes": [{"action": "write_action"}]})  # no batch_id
    with patch.object(rt, "_seal_approved_gate_writes", side_effect=fake_seal):
        _approval_resume(run, "approved", client)
    assert seen["rejected_item"] is False
