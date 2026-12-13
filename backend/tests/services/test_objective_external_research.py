"""D03: authorized outside research joins the planning evidence packet, as leads only.

The reader is a deterministic fixture. No provider is called.
"""
from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as oc
from app.services.objective_external_research import external_research, research_lines, research_query

ORG = "00000000-0000-4000-8000-0000000000d3"
STATEMENT = "Increase won revenue to 50000 next month"
FIXTURE = {
    "results": [
        {"title": "Pipeline velocity benchmarks", "url": "https://www.example.org/velocity",
         "content": "x" * 900, "published_date": "2026-10-01"},
        {"title": "Duplicate", "url": "https://www.example.org/velocity", "content": "dup"},
        {"title": "No url"},
        {"title": "", "url": "https://example.net/untitled"},
        {"title": "Win-rate study", "url": "https://research.example.com/win-rate", "snippet": "Study."},
        "not-a-dict",
    ]
}


def _reader(payload=FIXTURE, calls=None):
    def read(query, limit):
        if calls is not None:
            calls.append((query, limit))
        return payload
    return read


def _contract(**extra):
    return {"metricKey": "won_revenue", "metricLabel": "Won revenue", "direction": "increase", **extra}


def test_findings_are_cleaned_deduplicated_and_never_source_of_record():
    calls = []
    packet = external_research(_contract(), authorized=True, research_reader=_reader(calls=calls))
    assert packet["status"] == "ok" and packet["sourceOfRecord"] is False
    assert [f["url"] for f in packet["findings"]] == [
        "https://www.example.org/velocity", "https://research.example.com/win-rate"]
    first = packet["findings"][0]
    assert first["domain"] == "example.org" and len(first["snippet"]) == 200
    assert all(f["kind"] == "external_lead" and f["sourceOfRecord"] is False for f in packet["findings"])
    assert calls == [(research_query(_contract()), 5)]


def test_no_reader_means_no_research_and_no_call():
    assert external_research(_contract(), authorized=True)["status"] == "not_requested"


def test_unauthorized_workspace_never_calls_the_reader():
    calls = []
    packet = external_research(_contract(), authorized=False, research_reader=_reader(calls=calls))
    assert packet["status"] == "not_authorized" and calls == [] and packet["unknowns"]


def test_failures_and_empty_results_become_unknowns_not_exceptions():
    def boom(query, limit):
        raise RuntimeError("provider down")
    assert external_research(_contract(), authorized=True, research_reader=boom)["status"] == "read_failed"
    errored = external_research(_contract(), authorized=True, research_reader=_reader({"error": "quota"}))
    assert errored["status"] == "read_failed"
    empty = external_research(_contract(), authorized=True, research_reader=_reader({"results": []}))
    assert empty["status"] == "empty" and research_lines(empty)[0].startswith("Unknown:")
    assert external_research(_contract(), authorized=True, research_reader=_reader(None))["status"] == "empty"


def test_query_comes_from_the_contract_fields_only():
    q = research_query(_contract(direction="decrease", metricLabel="Churned customers"))
    assert q.startswith("how to reduce churned customers") and "benchmarks" in q


def _tenant(vendors, *, research):
    stack = ExitStack()
    stack.enter_context(patch("app.capabilities.registry.connected_vendors", return_value=vendors))
    stack.enter_context(patch("app.services.capability_availability.web_research_available", return_value=research))
    return stack


def test_plan_objective_carries_research_in_the_same_packet_without_changing_the_plan():
    with _tenant(set(), research=True):
        without = oc.plan_objective(MemoryStore(), ORG, STATEMENT)
    with _tenant(set(), research=True):
        brief = oc.plan_objective(MemoryStore(), ORG, STATEMENT, research_reader=_reader())
    external = brief["sourceEvidence"]["external"]
    assert external["status"] == "ok" and len(external["findings"]) == 2
    assert without["sourceEvidence"]["external"]["status"] == "not_requested"
    # Leads never move the contract, baseline or ranking.
    assert brief["contract"] == without["contract"]
    assert [s.get("playKey") for s in brief["plan"]["steps"]] == [s.get("playKey") for s in without["plan"]["steps"]]
    assert any(line.startswith("Outside research (leads to check, not your results): 2 source(s)")
               for line in brief["summary"].split("\n"))
    assert not any(line.startswith("Outside research") for line in without["summary"].split("\n"))


def test_plan_objective_does_not_research_when_the_workspace_lacks_research():
    calls = []
    with _tenant(set(), research=False):
        brief = oc.plan_objective(MemoryStore(), ORG, STATEMENT, research_reader=_reader(calls=calls))
    assert brief["sourceEvidence"]["external"]["status"] == "not_authorized" and calls == []
