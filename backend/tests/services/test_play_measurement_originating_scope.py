"""C02: the default re-read measures in the environment (and on the connector) of the run that wrote.

Before this, the default reader always read ``production``, so a staging Objective's
write was measured against production data. Missing or mismatched scope now refuses
the row instead of reading somewhere else.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.services import play_outcome_measurement as m


class _Query:
    def __init__(self, rows: list[dict[str, Any]]):
        self._rows = rows
        self.filters: list[tuple[str, Any]] = []

    def select(self, *_a, **_k):
        return self

    def eq(self, col, value):
        self.filters.append((col, value))
        return self

    def limit(self, *_a):
        return self

    def execute(self):
        rows = [r for r in self._rows if all(str(r.get(c)) == str(v) for c, v in self.filters)]
        return type("R", (), {"data": rows})()


class _Client:
    def __init__(self, runs=(), connectors=(), environments=None):
        self.tables = {"workflow_runs": list(runs), "connectors": list(connectors),
                       "environments": list(ENVIRONMENTS if environments is None else environments)}

    def table(self, name):
        return _Query(self.tables.get(name, []))


# The run is bound to an active workspace and the connector is usable.
ENVIRONMENTS = [
    {"id": "env-1", "org_id": "org-1", "name": "staging", "is_active": True},
    {"id": "env-2", "org_id": "org-1", "name": "production", "is_active": True},
]
RUN = {"id": "run-1", "org_id": "org-1", "environment": "staging", "environment_id": "env-1"}
CONN = {"id": "conn-1", "org_id": "org-1", "environment": "staging", "deleted_at": None, "status": "active"}
ROW = {"id": "out-1", "org_id": "org-1", "workflow_run_id": "run-1", "connector_id": "conn-1"}


def test_scope_is_the_originating_runs_environment_and_connector():
    assert m.originating_read_scope(_Client([RUN], [CONN]), "org-1", ROW) == ("staging", "conn-1")


def test_scope_without_a_recorded_connector_is_refused():
    # Development requires the originating connector; a row without one is never measured.
    row = dict(ROW, connector_id=None)
    with pytest.raises(m.MeasurementScopeUnavailable):
        m.originating_read_scope(_Client([RUN]), "org-1", row)


@pytest.mark.parametrize(
    "client,row",
    [
        pytest.param(_Client([RUN], [CONN]), dict(ROW, workflow_run_id=None), id="no_run_id"),
        pytest.param(_Client([RUN], [CONN]), dict(ROW, org_id="org-2"), id="row_of_another_org"),
        pytest.param(_Client([dict(RUN, org_id="org-2")], [CONN]), ROW, id="run_of_another_org"),
        pytest.param(_Client([], [CONN]), ROW, id="run_missing"),
        pytest.param(_Client([dict(RUN, environment="")], [CONN]), ROW, id="run_without_environment"),
        pytest.param(_Client([RUN], [dict(CONN, environment="production")]), ROW, id="connector_in_other_env"),
        pytest.param(_Client([RUN], [dict(CONN, deleted_at="2026-12-01")]), ROW, id="connector_deleted"),
        pytest.param(_Client([RUN], [dict(CONN, org_id="org-2")]), ROW, id="connector_of_another_org"),
        pytest.param(_Client([RUN], [dict(CONN, status="error")]), ROW, id="connector_not_usable"),
        pytest.param(_Client([dict(RUN, environment_id=None)], [CONN]), ROW, id="run_without_bound_workspace"),
        pytest.param(_Client([RUN], [CONN], environments=[dict(ENVIRONMENTS[0], is_active=False)]), ROW,
                     id="workspace_inactive"),
    ],
)
def test_unprovable_scope_is_refused(client, row):
    with pytest.raises(m.MeasurementScopeUnavailable):
        m.originating_read_scope(client, "org-1", row)


def _patch_reads(monkeypatch, rows):
    built: list[dict[str, Any]] = []
    measured: list[tuple[str, Any]] = []

    def fake_tool_reader(client, org_id, settings=None, *, environment_name, connector_id=None):
        built.append({"org": org_id, "env": environment_name, "connector": connector_id})

        def read(*_a, **_k):
            return {"current": None, "baseline": None}

        read.scope = (environment_name, connector_id)
        return read

    def fake_measure(client, org_id, row, *, reader, now, only_record=None):
        measured.append((row["id"], reader.scope))
        return m.MeasurementSummary()

    monkeypatch.setattr(m, "tool_reader", fake_tool_reader)
    monkeypatch.setattr(m, "measure_actioned_row", fake_measure)
    monkeypatch.setattr(m, "_actioned_rows", lambda *a, **k: list(rows))
    return built, measured


NOW = datetime(2026, 12, 13, tzinfo=UTC)


def test_scheduled_sweep_reads_each_row_in_its_own_scope(monkeypatch):
    prod_run = {"id": "run-2", "org_id": "org-1", "environment": "production", "environment_id": "env-2"}
    prod_conn = dict(CONN, id="conn-2", environment="production")
    rows = [ROW, dict(ROW, id="out-2"),
            {"id": "out-3", "org_id": "org-1", "workflow_run_id": "run-2", "connector_id": "conn-2"}]
    built, measured = _patch_reads(monkeypatch, rows)
    client = _Client([RUN, prod_run], [CONN, prod_conn])
    summary = m.measure_pending_play_results(client, now=NOW)
    assert measured == [("out-1", ("staging", "conn-1")), ("out-2", ("staging", "conn-1")),
                        ("out-3", ("production", "conn-2"))]
    assert len(built) == 2  # one reader per (org, environment, connector)
    assert summary["errors"] == 0


def test_scheduled_sweep_refuses_a_row_without_provable_scope(monkeypatch):
    built, measured = _patch_reads(monkeypatch, [dict(ROW, workflow_run_id=None), ROW])
    summary = m.measure_pending_play_results(_Client([RUN], [CONN]), now=NOW)
    assert measured == [("out-1", ("staging", "conn-1"))]
    assert summary["errors"] == 1
    assert all(b["env"] == "staging" for b in built)


def test_webhook_measurement_reads_in_the_originating_scope(monkeypatch):
    _built, measured = _patch_reads(monkeypatch, [ROW])
    monkeypatch.setattr(
        "app.outcome_packs.registry.verification_recipes",
        lambda: [(None, type("R", (), {"record_type": "ticket", "source_system": "freshservice"})())],
    )
    m.measure_record_now(_Client([RUN], [CONN]), "org-1", system="freshservice", record_id="42", now=NOW)
    assert measured == [("out-1", ("staging", "conn-1"))]


def test_webhook_measurement_refuses_unprovable_scope_without_reading(monkeypatch):
    built, measured = _patch_reads(monkeypatch, [dict(ROW, connector_id="conn-gone")])
    monkeypatch.setattr(
        "app.outcome_packs.registry.verification_recipes",
        lambda: [(None, type("R", (), {"record_type": "ticket", "source_system": "freshservice"})())],
    )
    m.measure_record_now(_Client([RUN], [CONN]), "org-1", system="freshservice", record_id="42", now=NOW)
    assert measured == [] and built == []


def test_an_injected_reader_is_used_as_given(monkeypatch):
    built, measured = _patch_reads(monkeypatch, [dict(ROW, workflow_run_id=None)])

    def injected(*_a, **_k):
        return {}

    injected.scope = ("injected", None)
    m.measure_pending_play_results(_Client(), now=NOW, reader=injected)
    assert measured == [("out-1", ("injected", None))] and built == []


def test_the_ledger_scan_selects_the_connector():
    captured: dict[str, Any] = {}

    class C:
        def table(self, name):
            captured["table"] = name
            return self

        def select(self, cols):
            captured["cols"] = cols
            return self

        def __getattr__(self, _name):
            return lambda *a, **k: self

        def execute(self):
            return type("R", (), {"data": []})()

    m._actioned_rows(C(), org_id="org-1", since=NOW, limit=5)
    assert "connector_id" in captured["cols"] and "workflow_run_id" in captured["cols"]
