"""Nexus G3-2 review lows (7676939960 N3-N6) and the records-path fallback (7676533747 item 6)."""
from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import tool_service
from app.services.objective_baseline import first_write_follows_evidence_read
from app.workflows import execution_engine_runtime as rt
from app.workflows import handlers
from app.workflows.handlers import WRITE_INPUT_UNRESOLVED, ToolStepFailedError
from tests.workflows.test_write_input_unresolved_stops import _run, calls  # noqa: F401 - fixture

WRITE = "hubspot.deals.update"


# --- N3: a records envelope under a record key ---------------------------------------------------

def test_a_query_envelope_under_a_record_key_lists_its_records():
    soql = {"results": {"totalSize": 2, "done": True, "records": [{"Id": "006A"}, {"Id": "006B"}]}}
    assert handlers._listed_record_ids(soql) == {"006A", "006B"}
    assert handlers._read_returned_records({"data": soql})


@pytest.mark.parametrize("value", [
    {"results": {"totalSize": 0, "records": []}},
    {"results": {"paging": {"next": {"after": "2"}}, "items": [{"id": "p"}]}},  # only "records" counts
    {"associations": {"records": [{"id": "x"}]}},  # not a record key
])
def test_other_nested_lists_still_are_not_records(value):
    assert handlers._listed_record_ids(value) == set()


# --- N4: a same-name run parameter does not stand in for "$NAME" ---------------------------------

def test_a_same_name_run_parameter_does_not_resolve_a_static_alias(calls):  # noqa: F811
    with pytest.raises(ToolStepFailedError) as exc:
        _run(WRITE, {"deal_id": "$DEAL_ID"}, parameters={"deal_id": "ambient-7"})
    assert exc.value.reason_code == WRITE_INPUT_UNRESOLVED
    assert calls == []


def test_the_alias_itself_still_resolves(calls):  # noqa: F811
    _run(WRITE, {"deal_id": "$DEAL_ID"}, parameters={"DEAL_ID": "D-1"})
    assert calls and calls[0][1]["deal_id"] == "D-1"


# --- N5: an isolated graph node fails the baseline order check -----------------------------------

def _definition(extra_nodes=()):
    steps = [
        {"id": "read", "type": "invoke_tool", "config": {"action": "hubspot.deals.list", "require_records": True}},
        {"id": "write", "type": "invoke_tool", "config": {"action": WRITE}},
    ]
    nodes = [{"id": s["id"]} for s in steps] + [{"id": n} for n in extra_nodes]
    return {"steps": steps, "graph": {"nodes": nodes, "edges": [{"from": "read", "to": "write"}]}}


def test_a_chain_in_step_order_passes():
    assert first_write_follows_evidence_read(_definition()) is True


def test_an_isolated_node_fails_the_check():
    assert first_write_follows_evidence_read(_definition(extra_nodes=("stray-write",))) is False


def test_top_level_nodes_are_read_like_the_runtime():
    definition = _definition()
    definition["nodes"] = [*definition["graph"].pop("nodes"), {"id": "stray"}]
    assert first_write_follows_evidence_read(definition) is False


# --- N6: expiry robustness ---------------------------------------------------------------------

def test_a_failed_decision_record_still_hands_the_objective_back(monkeypatch):
    handed: list = []
    monkeypatch.setattr(rt, "_record_gate_decision", MagicMock(side_effect=RuntimeError("db down")))
    monkeypatch.setattr(rt, "_gate_record_failed", lambda _ctx, _exc: "failed")
    monkeypatch.setattr("app.services.objective_continuation.return_objective_to_member",
                        lambda *a, **k: handed.append((a, k)))
    ctx = SimpleNamespace(node_outputs={}, parameters={"play": {"objective_id": "obj-1"}}, client=MagicMock(),
                          org_id="org-1", run_id="run-1")
    assert rt._expire_gate(ctx, "gate", {}, "approval_gate_expired") == "failed"
    assert len(handed) == 1 and handed[0][0][2] == "obj-1"


class _Rows:
    def __init__(self, rows):
        self.rows, self.filters = rows, []

    def table(self, _name):
        return self

    def select(self, *_a):
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def lt(self, *_a):
        return self

    def limit(self, *_a):
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


def _gate(paused="gate"):
    return {"_graph_execution": {"paused_at_node": paused}}


def test_the_sweep_survives_errors_uses_each_runs_environment_and_reports_run_level_approvals(monkeypatch, caplog):
    rows = [
        {"id": "boom", "environment": "production", "parameters": _gate()},
        {"id": "run-level", "environment": "production", "parameters": {"approval_scope": {}}},
        {"id": "staging-run", "environment": "staging", "parameters": _gate()},
    ]
    seen: list = []

    def expire(_s, _org, run_id, *, client, environment_name):
        seen.append((run_id, environment_name))
        if run_id == "boom":
            raise RuntimeError("unexpected")

    monkeypatch.setattr(rt, "expire_approval_gate", expire)
    client = _Rows(rows)
    with caplog.at_level(logging.WARNING):
        expired = rt.expire_stale_approval_gates(MagicMock(), client, "org-1", older_than="2026-12-01")
    assert expired == ["staging-run"]
    assert seen == [("boom", "production"), ("staging-run", "staging")]
    assert ("environment", "default") not in client.filters  # no silent environment narrowing
    text = caplog.text
    assert "approval_gate_expiry_failed run_id=boom" in text
    assert "approval_gate_expiry_not_supported run_id=run-level" in text


def test_the_sweep_can_still_be_narrowed_to_one_environment(monkeypatch):
    monkeypatch.setattr(rt, "expire_approval_gate", lambda *a, **k: None)
    client = _Rows([])
    rt.expire_stale_approval_gates(MagicMock(), client, "org-1", older_than="x", environment_name="staging")
    assert ("environment", "staging") in client.filters


# --- records path: an empty declared source is not filled from an unrelated step ----------------

def test_an_empty_declared_records_source_is_not_filled_from_another_step():
    outputs = {"read_a": {"records": []}, "other": {"records": [{"id": "x"}]}}
    value = tool_service._resolve_param_source({"from_step": "read_a", "path": ["records"]}, {}, outputs)
    assert value == []


def test_the_named_fallback_still_applies():
    outputs = {"apollo_contacts_search": {"records": []}, "apollo_people_search": {"records": [{"email": "p"}]}}
    spec = {"from_step": "apollo_contacts_search", "path": ["records"]}
    assert tool_service._resolve_param_source(spec, {}, outputs) == [{"email": "p"}]


def test_an_empty_records_write_input_stops_the_write(calls):  # noqa: F811
    with pytest.raises(ToolStepFailedError) as exc:
        _run(WRITE, {"properties": {"from_step": "read_a", "path": ["records"]}},
             step_outputs={"read_a": {"records": []}, "other": {"records": [{"id": "x"}]}})
    assert exc.value.reason_code == WRITE_INPUT_UNRESOLVED
    assert calls == []
