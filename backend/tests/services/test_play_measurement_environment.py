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
    rows = [{"id": str(i), "org_id": "o1", "workflow_run_id": run}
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
