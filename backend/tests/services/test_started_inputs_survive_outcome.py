"""A retry starts from what the run was given, not from what its last attempt recorded about itself."""
from __future__ import annotations

from types import SimpleNamespace

from app.services.execution_outcome import with_started_inputs, without_recorded_outcome
from app.workflows import repository


def test_an_input_the_outcome_overwrites_is_restored():
    given = {"ticket_id": 4, "summary": "Printer is down", "tool_name": "mine"}
    stored = with_started_inputs(given)
    finished = {**stored, "summary": "1 of 2 done", "tool_name": "theirs", "step_results": [1], "outcome_source": "x"}
    assert without_recorded_outcome(finished) == given


def test_a_run_without_such_inputs_is_stored_as_given_and_loses_only_what_was_recorded():
    assert with_started_inputs({"ticket_id": 4}) == {"ticket_id": 4}
    assert without_recorded_outcome({"ticket_id": 4, "summary": "done", "verified_output": {}}) == {"ticket_id": 4}


def test_a_caller_cannot_plant_the_stored_copy():
    assert with_started_inputs({"ticket_id": 4, "_started_with": {"ticket_id": 9}}) == {"ticket_id": 4}


def test_every_new_run_keeps_them(monkeypatch):
    rows = []
    table = SimpleNamespace(insert=lambda row: rows.append(row) or SimpleNamespace(execute=lambda: SimpleNamespace(data=[{"id": "r", **row}])))
    monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", lambda *_a: None)
    repository.create_run(SimpleNamespace(table=lambda _n: table), "org", "user", {}, {"summary": "Printer is down"}, "hash")
    assert rows[0]["parameters"] == {"summary": "Printer is down", "_started_with": {"summary": "Printer is down"}}


def test_no_tool_is_given_the_stored_copy():
    from app.services.tool_service import params_for_step

    stored = with_started_inputs({"summary": "Printer is down"})
    given = params_for_step("invoke_tool", {"action": "jira.issues.create", "arguments": {}}, stored)
    assert "_started_with" not in str(given) and given["summary"] == "Printer is down"
