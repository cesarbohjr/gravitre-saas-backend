"""D04: plan calculations are reproducible from the cited evidence, never defaulted."""
from __future__ import annotations

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as oc
from app.services.objective_calculations import calculation_lines, calculations, verify
from tests.services.test_objective_source_evidence import DEAL_EVIDENCE, DEALS, ORG, _list_reader, _record_reader, _tenant


def _packet(share=0.5, potential=8000.0, decided=4, records=2):
    return {"status": "ok", "estimates": [
        {"claim": "Share of decided records that counted", "value": share, "basis": {"decided": decided}},
        {"claim": "Value on records that would count toward won revenue", "value": potential,
         "basis": {"records": records}},
    ]}


def test_open_value_gap_coverage_and_remainder_are_computed_and_verifiable():
    calcs = calculations(_packet(), {"unit": "USD", "gap": 10000})
    assert [c["name"] for c in calcs] == [
        "open_value_at_observed_rate", "gap_covered_by_open_records", "gap_left_for_the_plan"]
    assert [c["result"] for c in calcs] == [4000.0, 0.4, 6000.0]
    assert all(verify(c) and c["forecast"] is False for c in calcs)
    assert calcs[0]["inputs"][1]["source"] == "source evidence, 4 decided records"


def test_a_tampered_result_fails_verification():
    calc = calculations(_packet(), {"gap": 10000})[0]
    calc["result"] = 4100.0
    assert verify(calc) is False
    assert verify({"op": "multiply", "inputs": [{"value": "x"}, {"value": 1}], "result": 1}) is False


def test_missing_inputs_leave_calculations_out_instead_of_defaulting():
    assert calculations(_packet(), {"gap": None})[0]["name"] == "open_value_at_observed_rate"
    assert len(calculations(_packet(), {"gap": None})) == 1
    assert calculations({"status": "ok", "estimates": _packet()["estimates"][:1]}, {"gap": 10}) == []
    assert calculations({"status": "not_connected"}, {"gap": 10}) == []
    assert calculations(None, {}) == []


def test_lines_show_formula_inputs_and_result():
    line = calculation_lines(calculations(_packet(), {"gap": 10000}))[0]
    assert line.startswith("Calculation: open value × observed rate = 4,000.0 (open value 8,000.0, observed rate 0.5).")


def test_plan_objective_carries_reproducible_calculations():
    with _tenant({"hubspot"}):
        brief = oc.plan_objective(
            MemoryStore(), ORG, "Increase won revenue to 50000 next month",
            list_reader=_list_reader(DEALS), record_reader=_record_reader(DEAL_EVIDENCE),
        )
    calcs = brief["plan"]["calculations"]
    assert calcs and all(verify(c) for c in calcs)
    assert any(line.startswith("Calculation:") for line in brief["summary"].split("\n"))
