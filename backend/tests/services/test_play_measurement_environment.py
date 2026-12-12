"""Provider-free scope checks for default outcome measurement readers."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.services import play_outcome_measurement as m


class Query:
    def __init__(self, rows):
        self.rows = list(rows)

    def select(self, *_):
        return self

    def eq(self, key, value):
        self.rows = [row for row in self.rows if row.get(key) == value]
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


def client():
    tables = {
        "workflow_runs": [
            {"id": "r1", "org_id": "o1", "environment": "production", "environment_id": "e1"},
            {"id": "r2", "org_id": "o1", "environment": "qa", "environment_id": "e2"},
            {"id": "r3", "org_id": "o1", "environment": "qa", "environment_id": "e3"},
        ],
        "connectors": [
            {"id": "c1", "org_id": "o1", "environment": "production", "status": "active", "deleted_at": None},
            {"id": "c2", "org_id": "o1", "environment": "qa", "status": "connected", "deleted_at": None},
            {"id": "c3", "org_id": "o2", "environment": "qa", "status": "active", "deleted_at": None},
            {"id": "c4", "org_id": "o1", "environment": "qa", "status": "inactive", "deleted_at": None},
            {"id": "c5", "org_id": "o1", "environment": "qa", "status": "active", "deleted_at": "deleted"},
        ],
        "environments": [
            {"id": "e1", "org_id": "o1", "name": "production", "is_active": True},
            {"id": "e2", "org_id": "o1", "name": "qa", "is_active": True},
            {"id": "e3", "org_id": "o2", "name": "qa", "is_active": True},
        ],
    }
    return SimpleNamespace(table=lambda name: Query(tables[name]))


@pytest.mark.parametrize("run,expected", [("r1", "production"), ("r2", "qa")])
def test_resolves_bound_environment(run, expected):
    assert m._measurement_environment(client(), "o1", {"org_id": "o1", "workflow_run_id": run}) == expected


@pytest.mark.parametrize("row", [
    {"org_id": "o1"},
    {"org_id": "o1", "workflow_run_id": "missing"},
    {"org_id": "o1", "workflow_run_id": "r3"},
    {"org_id": "o2", "workflow_run_id": "r1"},
])
def test_unbound_or_foreign_environment_refused(row):
    with pytest.raises(ValueError):
        m._measurement_environment(client(), "o1", row)


def test_scheduled_reader_cache_is_scoped_and_invalid_row_is_not_measured(monkeypatch):
    rows = [{"id": str(i), "org_id": "o1", "workflow_run_id": run, "connector_id": "c1" if run == "r1" else "c2"}
            for i, run in enumerate(("r1", "r2", "r2", "r3"))]
    monkeypatch.setattr(m, "_actioned_rows", lambda *a, **k: rows)
    factory = Mock(side_effect=lambda *a, **k: k["environment_name"])
    measure = Mock(return_value=m.MeasurementSummary())
    monkeypatch.setattr(m, "tool_reader", factory)
    monkeypatch.setattr(m, "measure_actioned_row", measure)
    summary = m.measure_pending_play_results(client())
    assert [c.kwargs["environment_name"] for c in factory.call_args_list] == ["production", "qa"]
    assert [c.kwargs["reader"] for c in measure.call_args_list] == ["production", "qa", "qa"]
    assert summary["errors"] == 1
    assert summary["scanned"] == 4


@pytest.mark.parametrize("connector", [None, "c1", "c3", "c4", "c5", "missing"])
def test_connector_scope_refuses_missing_foreign_inactive_or_deleted(connector):
    with pytest.raises(ValueError):
        m._default_reader_scope(client(), "o1", {
            "org_id": "o1", "workflow_run_id": "r2", "connector_id": connector,
        })


def test_connector_scope_preserves_original_identity():
    assert m._default_reader_scope(client(), "o1", {
        "org_id": "o1", "workflow_run_id": "r2", "connector_id": "c2",
    }) == ("qa", "c2", None)


@pytest.mark.parametrize("returned", ["c2", "foreign", None])
def test_reader_checks_returned_connector(monkeypatch, returned):
    from app.services import tool_service
    invoke = Mock(return_value=SimpleNamespace(
        connector_id=returned, success=True, data={"value": 7}))
    monkeypatch.setattr(tool_service, "invoke_tool", invoke)
    monkeypatch.setattr(m, "read_params", lambda *a, **k: {})
    reader = m.tool_reader(client(), "o1", object(), environment_name="qa", connector_id="c2")
    result = reader(SimpleNamespace(read_action="fixture.read", baseline_read=False), "record", {})
    assert invoke.call_args.args[0].connector_id == "c2"
    assert invoke.call_args.args[0].environment_name == "qa"
    assert result["current"] == ({"value": 7} if returned == "c2" else None)


def test_unscoped_observations_cannot_reach_measurement_writer(monkeypatch):
    from datetime import datetime, timezone
    from app.outcome_packs import observation_operands as operands, registry
    from app.services import tool_service

    monkeypatch.setattr(tool_service, "invoke_tool", Mock(return_value=SimpleNamespace(
        connector_id="c2", success=True, data={"value": 7})))
    monkeypatch.setattr(m, "read_params", lambda *a, **k: {})
    monkeypatch.setattr(m, "_existing_decisions", lambda *a: set())
    recipe = SimpleNamespace(read_action="fixture.read", baseline_read=False,
                             contributions=[SimpleNamespace(metric_key="metric")],
                             measure_after_hours=0, measure_window_days=30)
    monkeypatch.setattr(registry, "get_recipe", lambda _: (None, recipe))
    monkeypatch.setattr(operands, "recipe_uses_observations", lambda _: True)
    observations = Mock(side_effect=AssertionError("unscoped observation read"))
    monkeypatch.setattr(operands, "observation_operands", observations)
    writer = Mock()
    monkeypatch.setattr(m, "_write_decision", writer)
    reader = m.tool_reader(client(), "o1", object(), environment_name="qa", connector_id="c2")
    summary = m.measure_actioned_row(client(), "o1", {
        "id": "outcome", "created_at": "2026-12-01T00:00:00+00:00",
        "metadata": {"verification_state": "ACTIONED", "source_record_candidates": [
            {"system": "fixture", "record_type": "ticket", "record_id": "1", "recipe_key": "recipe"}
        ]},
    }, reader=reader, now=datetime(2026, 12, 2, tzinfo=timezone.utc))
    assert summary.pending == 1
    assert summary.verified == summary.failed == 0
    assert summary.exceptions[0]["kind"] == "evidence_gap"
    observations.assert_not_called()
    writer.assert_not_called()


def test_substituted_baseline_invalidates_current_measurement(monkeypatch):
    from app.services import tool_service
    invoke = Mock(side_effect=[
        SimpleNamespace(connector_id="c2", success=True, data={"value": 7}),
        SimpleNamespace(connector_id="foreign", success=True, data={"value": 9}),
    ])
    monkeypatch.setattr(tool_service, "invoke_tool", invoke)
    monkeypatch.setattr(m, "read_params", lambda *a, **k: {})
    reader = m.tool_reader(client(), "o1", object(), environment_name="qa", connector_id="c2")
    assert reader(SimpleNamespace(read_action="fixture.read", baseline_read=True), "record", {}) == {
        "current": None, "baseline": None,
    }
    assert invoke.call_count == 2


@pytest.mark.parametrize("field,value", [
    ("id", 99), ("workspace_id", 99), ("client_id", 99),
    ("workspace_id", None), ("client_id", None), ("id", None),
])
def test_freshservice_response_account_substitution_refused(monkeypatch, field, value):
    from app.services import tool_service
    ticket = {"id": 1, "workspace_id": 2, "client_id": 3}
    ticket[field] = value
    monkeypatch.setattr(tool_service, "invoke_tool", Mock(return_value=SimpleNamespace(
        connector_id="c2", success=True, data={"ticket": ticket})))
    monkeypatch.setattr(m, "read_params", lambda *a, **k: {})
    reader = m.tool_reader(client(), "o1", object(), environment_name="qa", connector_id="c2",
                           provider_binding={"arguments": {"ticket_id": 1},
                                             "providerWorkspaceId": 2, "providerClientId": 3})
    assert reader(SimpleNamespace(read_action="fixture.read", baseline_read=False), "1", {}) == {
        "current": None, "baseline": None,
    }


def test_freshservice_response_exact_account_accepted(monkeypatch):
    from app.services import tool_service
    ticket = {"id": 1, "workspace_id": 2, "client_id": 3}
    monkeypatch.setattr(tool_service, "invoke_tool", Mock(return_value=SimpleNamespace(
        connector_id="c2", success=True, data={"ticket": ticket})))
    monkeypatch.setattr(m, "read_params", lambda *a, **k: {})
    reader = m.tool_reader(client(), "o1", object(), environment_name="qa", connector_id="c2",
                           provider_binding={"arguments": {"ticket_id": 1},
                                             "providerWorkspaceId": 2, "providerClientId": 3})
    assert reader(SimpleNamespace(read_action="fixture.read", baseline_read=False), "1", {})["current"] == {"ticket": ticket}
