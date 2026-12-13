"""D02/D03: planning reads the metric's system of record and cites what it found.

The readers are scripted so no provider is called. They stand in for the two
governed reads production uses: the catalog list read (census) and the recipe's
per-record read. Everything else is the real recipe, contribution rule and
composer. The packets must keep facts (with record ids), estimates (with method
and sample) and unknowns apart, and must say so honestly when the source is
missing, refuses, or is empty.
"""
from __future__ import annotations

import inspect
from contextlib import ExitStack
from unittest.mock import patch

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as oc
from app.services import objective_source_evidence as ose

ORG = "00000000-0000-4000-8000-0000000000d2"


def _list_reader(rows, *, success=True, error=None, calls=None, complete=True):
    def read(action, params):
        if calls is not None:
            calls.append((action, dict(params)))
        if not success:
            return {"success": False, "data": None, "error": error}
        return {"success": True, "data": {"results": rows, "coverage": {"complete": complete}}, "error": None}

    return read


def _record_reader(evidence_by_id, *, calls=None):
    def read(recipe, record_id, windows):
        if calls is not None:
            calls.append((recipe.read_action, record_id))
        evidence = evidence_by_id.get(record_id)
        if evidence is None:
            return {"current": None, "baseline": None}
        return {"current": {"evidence": evidence}, "baseline": None}

    return read


DEALS = [{"id": "d1"}, {"id": "d2"}, {"id": "d3"}, {"id": "d4"}, {"id": "d5"}]
DEAL_EVIDENCE = {
    "d1": {"stage_outcome": "won", "amount": 1000, "currency": "usd"},
    "d2": {"stage_outcome": "won", "amount": 500, "currency": "usd"},
    "d3": {"stage_outcome": "lost", "amount": 300, "currency": "usd"},
    "d4": {"stage_outcome": "open", "amount": 700, "currency": "usd"},
    "d5": {"stage_outcome": "open"},
}


def test_won_revenue_evidence_separates_facts_estimates_and_unknowns():
    list_calls: list = []
    record_calls: list = []
    packet = ose.source_evidence(
        None, ORG, "won_revenue", connected=["hubspot"],
        list_reader=_list_reader(DEALS, calls=list_calls), record_reader=_record_reader(DEAL_EVIDENCE, calls=record_calls),
    )
    assert packet["status"] == "ok"
    # Census and per-record reads come from the catalog and the metric's recipe.
    assert packet["source"]["listAction"] == list_calls[0][0]
    assert packet["source"]["readAction"] == record_calls[0][0]
    assert [rid for _, rid in record_calls] == ["d1", "d2", "d3", "d4", "d5"]

    facts = {f["claim"]: f for f in packet["facts"]}
    counted = next(f for f in packet["facts"] if "already count" in f["claim"])
    assert counted["value"] == 2 and counted["recordIds"] == ["d1", "d2"]
    failed = next(f for f in packet["facts"] if "failure condition" in f["claim"])
    assert failed["value"] == 1 and failed["recordIds"] == ["d3"]
    total = next(f for f in packet["facts"] if f.get("unit") == "currency")
    assert total["value"] == 1500.0 and total["currency"] == "USD" and total["recordIds"] == ["d1", "d2"]
    assert len(facts) == len(packet["facts"])

    estimates = {round(e["value"], 3): e for e in packet["estimates"]}
    assert 0.667 in estimates and estimates[0.667]["basis"] == {"decided": 3, "read": 5}
    assert 700.0 in estimates and "not a forecast" in estimates[700.0]["method"]
    # The open deal without an amount is an unknown, not a zero.
    assert any("no value" in u for u in packet["unknowns"])
    assert any("not limited to a date range" in u for u in packet["unknowns"])
    assert packet["coverage"] == {"listed": 5, "read": 5, "sampleLimit": ose.DEFAULT_SAMPLE_LIMIT, "complete": True}


def test_a_different_metric_on_the_same_records_counts_with_its_own_rule():
    packet = ose.source_evidence(
        None, ORG, "deals_won", connected=["hubspot"],
        list_reader=_list_reader(DEALS), record_reader=_record_reader(DEAL_EVIDENCE),
    )
    counted = next(f for f in packet["facts"] if "already count" in f["claim"])
    assert counted["value"] == 2
    # A count metric has no value field to sum or project.
    assert not any(f.get("unit") == "currency" for f in packet["facts"])
    assert not any("would count" in e["claim"] for e in packet["estimates"])


def test_another_source_system_is_read_through_its_own_recipe_and_catalog():
    invoices = [{"Id": "i1"}, {"Id": "i2"}]
    calls: list = []
    record_calls: list = []
    packet = ose.source_evidence(
        None, ORG, "cash_collected", connected=["quickbooks"],
        list_reader=_list_reader(invoices, calls=calls), record_reader=_record_reader({}, calls=record_calls),
    )
    assert packet["source"]["system"] == "quickbooks"
    assert calls and calls[0][0] == packet["source"]["listAction"]
    assert packet["source"]["listAction"] != "hubspot.deals.list"


def test_not_connected_source_reads_nothing_and_says_so():
    calls: list = []
    packet = ose.source_evidence(
        None, ORG, "won_revenue", connected=["slack"],
        list_reader=_list_reader(DEALS, calls=calls), record_reader=_record_reader(DEAL_EVIDENCE, calls=calls),
    )
    assert packet["status"] == "not_connected"
    assert calls == []
    assert packet["facts"] == [] and packet["estimates"] == []
    assert "not connected" in packet["unknowns"][0]


def test_the_connected_system_is_preferred_when_a_metric_has_several_recipes():
    with patch.object(ose, "census_action", return_value=None):
        packet = ose.source_evidence(None, ORG, "won_revenue", connected=["salesforce"])
    assert packet["source"]["system"] == "salesforce"
    # Salesforce has no catalog list read for opportunities, so that is an unknown, not a guess.
    assert packet["status"] == "unavailable"
    assert "no list read" in packet["unknowns"][0]


def test_refused_survey_read_is_an_unknown_and_reads_no_records():
    record_calls: list = []
    packet = ose.source_evidence(
        None, ORG, "won_revenue", connected=["hubspot"],
        list_reader=_list_reader([], success=False, error="PREFLIGHT_REQUIRED"),
        record_reader=_record_reader(DEAL_EVIDENCE, calls=record_calls),
    )
    assert packet["status"] == "read_failed"
    assert record_calls == []
    assert "PREFLIGHT_REQUIRED" in packet["unknowns"][0]


def test_empty_source_has_no_history():
    packet = ose.source_evidence(
        None, ORG, "won_revenue", connected=["hubspot"], list_reader=_list_reader([]), record_reader=_record_reader({}),
    )
    assert packet["status"] == "empty"
    assert packet["facts"] == []


def test_unreadable_records_and_partial_coverage_are_reported():
    packet = ose.source_evidence(
        None, ORG, "won_revenue", connected=["hubspot"], sample_limit=3,
        list_reader=_list_reader(DEALS, complete=False), record_reader=_record_reader({"d1": DEAL_EVIDENCE["d1"]}),
    )
    assert packet["status"] == "ok"
    assert packet["coverage"]["read"] == 1 and packet["coverage"]["complete"] is False
    assert any("could not be re-read" in u for u in packet["unknowns"])
    assert any("sample" in u for u in packet["unknowns"])
    assert all("No record has been decided" not in u for u in packet["unknowns"])


def test_metric_without_a_recipe_plans_from_play_results_only():
    packet = ose.source_evidence(None, ORG, "approval_latency", connected=["hubspot"])
    assert packet["status"] == "unavailable"
    assert packet["facts"] == []


def test_reader_exceptions_never_break_planning():
    def boom(*_a, **_k):
        raise RuntimeError("provider down")

    packet = ose.source_evidence(None, ORG, "won_revenue", connected=["hubspot"], list_reader=boom)
    assert packet["status"] == "error"


def test_module_names_no_provider():
    """Provider choice comes from metric recipes and the catalog, never from this module."""
    from app.connectors.action_catalog.registry import list_catalog_vendors

    source = inspect.getsource(ose).lower()
    named = [v for v in list_catalog_vendors() if len(v) > 3 and f'"{v}' in source]
    assert named == []


def _tenant(vendors):
    stack = ExitStack()
    stack.enter_context(patch("app.capabilities.registry.connected_vendors", return_value=vendors))
    stack.enter_context(patch("app.services.capability_availability.web_research_available", return_value=False))
    return stack


def test_plan_objective_carries_cited_evidence_into_the_brief():
    with _tenant({"hubspot"}):
        brief = oc.plan_objective(
            MemoryStore(), ORG, "Increase won revenue to 50000 next month",
            list_reader=_list_reader(DEALS), record_reader=_record_reader(DEAL_EVIDENCE),
        )
    assert brief["contract"]["metricKey"] == "won_revenue"
    evidence = brief["sourceEvidence"]
    assert evidence["status"] == "ok"
    assert evidence["records"][0]["recordId"] == "d1"
    lines = brief["summary"].split("\n")
    found = next(i for i, line in enumerate(lines) if line.startswith("What I found"))
    baseline = next(i for i, line in enumerate(lines) if line.startswith("Baseline:"))
    assert found == baseline + 1
    assert any(line.startswith("Estimate:") for line in lines)
    assert any(line.startswith("Unknown:") for line in lines)


def test_plan_objective_without_the_source_connected_still_plans_and_says_what_is_unknown():
    with _tenant(set()):
        brief = oc.plan_objective(MemoryStore(), ORG, "Increase won revenue to 50000 next month")
    assert brief["sourceEvidence"]["status"] == "not_connected"
    assert brief["plan"] is not None
    assert any(line.startswith("Unknown:") for line in brief["summary"].split("\n"))
