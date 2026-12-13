"""Owner decision 2 (#638), Nexus's baseline conditions.

- Core never invents a numeric baseline: the objective records its basis, ``ledger_value`` or
  ``none_yet``, and progress is reported on that same basis.
- Auto-confirm requires the run's own evidence read before any write, in place of a ledger value.
- The read's records are kept as the run's baseline evidence, without a number.
"""
from __future__ import annotations

import pytest

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests import growth_pipeline, sales_pipeline
from app.services import objective_baseline as ob
from app.workflows import handlers


@pytest.mark.parametrize(("baseline", "basis"), [
    ({"value": 1200.0, "status": "verified"}, ob.BASIS_LEDGER_VALUE),
    ({"value": 0, "status": "verified"}, ob.BASIS_LEDGER_VALUE),          # a verified zero is a value
    ({"value": None, "status": "no_verified_evidence", "verifiedResultCount": 0}, ob.BASIS_NONE_YET),
    ({"value": 5.0, "status": "insufficient_data"}, ob.BASIS_NONE_YET),   # not verified, so not a basis
    ({"value": True, "status": "verified"}, ob.BASIS_NONE_YET),
    (None, ob.BASIS_NONE_YET),
])
def test_the_basis_is_a_verified_ledger_value_or_none_yet(baseline, basis):
    assert ob.baseline_basis(baseline) == basis


def test_progress_on_a_ledger_basis_is_the_change_from_the_recorded_value():
    base = {"value": 100.0, "status": "verified", "basis": ob.BASIS_LEDGER_VALUE}
    assert ob.progress_on_basis(base, 130.0, "increase")["change"] == 30.0
    assert ob.progress_on_basis(base, 80.0, "decrease")["change"] == 20.0
    assert ob.progress_on_basis(base, None, "increase")["change"] is None


def test_progress_with_no_baseline_yet_invents_no_number():
    base = {"value": None, "status": "no_verified_evidence", "verifiedResultCount": 0, "basis": ob.BASIS_NONE_YET}
    measured = ob.progress_on_basis(base, 3.0, "increase")
    assert measured["basis"] == ob.BASIS_NONE_YET and measured["change"] is None
    assert "0 verified results at confirm" in measured["measuredAs"]


def test_the_recorded_basis_is_kept_even_if_the_ledger_later_has_a_value():
    # The verdict uses the basis recorded at confirm, not one recomputed later.
    base = {"value": 40.0, "status": "verified", "basis": ob.BASIS_NONE_YET}
    measured = ob.progress_on_basis(base, 50.0, "increase")
    assert measured["basis"] == ob.BASIS_NONE_YET and measured["change"] is None
    # A contract stored before ``basis`` existed is read from its value.
    assert ob.progress_on_basis({"value": 10.0, "status": "verified"}, 12.0, "increase")["change"] == 2.0


def test_the_contract_baseline_records_its_basis(monkeypatch):
    from app.services import objective_capability_composer as composer

    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {
        "metrics": [{"value": None, "status": "no_verified_evidence", "reason": "r", "verifiedResultCount": 0}]})
    assert composer._baseline(None, "org", "won_revenue", "month")["basis"] == ob.BASIS_NONE_YET
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {
        "metrics": [{"value": 900.0, "status": "verified", "reason": None, "verifiedResultCount": 4}]})
    assert composer._baseline(None, "org", "won_revenue", "month")["basis"] == ob.BASIS_LEDGER_VALUE


_SIX = ("pipeline-progression", "stalled-deal-recovery", "forecast-hygiene",
        "deal-risk-review", "meeting-next-step-coach", "meeting-to-opportunity")


@pytest.mark.parametrize("key", _SIX)
def test_each_of_the_six_plays_reads_evidence_before_its_first_write(key):
    play = next(p for p in [*sales_pipeline.PLAYS, *growth_pipeline.PLAYS] if p["key"] == key)
    assert ob.first_write_follows_evidence_read(definition_with_sequential_graph(play["workflow_steps"]))


def test_record_ids_are_only_listed_records_not_envelope_ids():
    data = {"request_id": "r-1", "connector": {"id": "c-1"}, "records": [{"id": "D-7"}, {"Id": "D-9"}],
            "errors": [{"id": "e-1"}]}
    assert handlers._listed_record_ids(data) == {"D-7", "D-9"}
    evidence = ob.run_read_evidence("read", "hubspot.deals.list", handlers._listed_record_ids(data))
    assert evidence == {"basis": "run_read", "stepId": "read", "action": "hubspot.deals.list", "recordCount": 2,
                        "recordIds": ["D-7", "D-9"], "truncated": False}
    assert "value" not in evidence


def _graph(steps, edges):
    return {"steps": steps, "graph": {"nodes": [{"id": s["id"]} for s in steps],
                                      "edges": [{"from_node_id": a, "to_node_id": b} for a, b in edges]}}


_R = {"id": "read", "type": "invoke_tool", "config": {"action": "hubspot.deals.list", "require_records": True}}
_W = {"id": "write", "type": "invoke_tool", "config": {"action": "hubspot.deals.update"}}
_W2 = {"id": "write2", "type": "invoke_tool", "config": {"action": "hubspot.deals.update"}}


def test_a_non_linear_definition_is_refused_not_judged_by_step_order():
    """Nexus 7676208829: definition order is execution order only for one chain."""
    assert ob.first_write_follows_evidence_read(_graph([_R, _W], [("read", "write")]))
    # A branch that reaches a write without passing the read, listed after it.
    assert not ob.first_write_follows_evidence_read(_graph([_R, _W, _W2], [("read", "write"), ("read", "write2")]))
    # The graph runs the write first, though the steps list the read first.
    assert not ob.first_write_follows_evidence_read(_graph([_R, _W], [("write", "read")]))
    assert not ob.first_write_follows_evidence_read(_graph([_R, _W], []))


def test_top_level_edges_are_judged_too():
    """Nexus 7676533747 item 4: the runtime also reads top-level nodes/edges."""
    backward = {"steps": [_R, _W], "nodes": [{"id": "read"}, {"id": "write"}],
                "edges": [{"from_node_id": "write", "to_node_id": "read"}]}
    assert not ob.first_write_follows_evidence_read(backward)
    forward = {**backward, "edges": [{"from_node_id": "read", "to_node_id": "write"}]}
    assert ob.first_write_follows_evidence_read(forward)


@pytest.mark.parametrize("data", [
    {"records": [], "paging": {"next": [{"id": "p-2"}]}},           # paging only: empty read
    {"records": [], "failures": [{"id": "x"}]},
    {"records": [{"owner": {"id": "u-1"}}]},                         # no record id of its own
    {"unknown_shape": [{"id": "x"}]},                                # unknown: fail closed
])
def test_an_empty_or_unknown_read_has_no_records(data):
    assert not handlers._read_returned_records(data)


def test_record_lists_are_top_level_or_inside_data():
    assert handlers._listed_record_ids([{"id": 1}]) == {"1"}
    assert handlers._listed_record_ids({"data": {"results": [{"id": "a"}]}}) == {"a"}
