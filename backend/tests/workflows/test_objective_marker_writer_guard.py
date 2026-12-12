"""Only the Objective path may write an Objective-governed run marker (DEC-012 / CR-3).

Generic run creators (manual Play route, assistant tools, schedules, event triggers,
extension bridge) pass caller-shaped parameters to ``create_execute_run``; a
``_core_objective_environment`` key arriving that way must not reach the row.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from app.workflows import repository

MARKER = "_core_objective_environment"


class _Insert:
    def __init__(self, rows):
        self.rows = rows

    def insert(self, row):
        self.rows.append(row)
        return self

    def execute(self):
        return SimpleNamespace(data=[{"id": "run-1", **self.rows[-1]}])


def _create(monkeypatch, parameters, **kwargs):
    rows: list[dict] = []
    monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", lambda *_: None)
    client = SimpleNamespace(table=lambda _t: _Insert(rows))
    repository.create_execute_run(
        client, "org-1", "wf-1", "user-1", {"steps": []}, parameters, "hash",
        "pending_approval", "pending_approval", 1, ["admin"], **kwargs)
    return rows[0]


def test_caller_supplied_marker_is_dropped(monkeypatch, caplog):
    caller = {"play": {"objective_id": "goal-1"}, MARKER: "env-1"}
    with caplog.at_level(logging.WARNING, logger=repository.__name__):
        row = _create(monkeypatch, caller)
    assert MARKER not in row["parameters"] and "environment_id" not in row
    assert row["parameters"]["play"] == {"objective_id": "goal-1"}
    assert caller[MARKER] == "env-1"  # caller's dict is not mutated
    assert "objective_marker_dropped" in caplog.text


def test_objective_path_keeps_its_marker(monkeypatch):
    row = _create(monkeypatch, {MARKER: "env-1"}, objective_environment_id="env-1")
    assert row["parameters"][MARKER] == "env-1" and row["environment_id"] == "env-1"


def test_objective_path_still_requires_matching_marker(monkeypatch):
    with pytest.raises(ValueError):
        _create(monkeypatch, {}, objective_environment_id="env-1")


def test_unmarked_parameters_pass_through(monkeypatch):
    params = {"play": {"key": "sla-rescue"}}
    assert _create(monkeypatch, params)["parameters"] is params
