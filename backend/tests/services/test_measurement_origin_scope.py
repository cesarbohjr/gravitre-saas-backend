"""Historical Nexus scope protection reconciled with sealed receipt provenance."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.services import play_outcome_measurement as m


class Query:
    def __init__(self, rows):
        self.rows = deepcopy(rows)

    def select(self, *_):
        return self

    def eq(self, key, value):
        self.rows = [row for row in self.rows if row.get(key) == value]
        return self

    def limit(self, size):
        self.rows = self.rows[:size]
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


@pytest.fixture
def database():
    tables = {
        "workflow_runs": [
            {"id": "run", "org_id": "org", "environment": "qa", "environment_id": "env"},
            {"id": "wrong", "org_id": "org", "environment": "qa", "environment_id": "other-env"},
        ],
        "environments": [
            {"id": "env", "org_id": "org", "name": "qa", "is_active": True},
            {"id": "other-env", "org_id": "other", "name": "qa", "is_active": True},
        ],
        "connectors": [
            {"id": "bound", "org_id": "org", "environment": "qa", "status": "connected", "deleted_at": None},
            {"id": "foreign", "org_id": "other", "environment": "qa", "status": "connected", "deleted_at": None},
            {"id": "prod", "org_id": "org", "environment": "production", "status": "connected", "deleted_at": None},
            {"id": "inactive", "org_id": "org", "environment": "qa", "status": "inactive", "deleted_at": None},
            {"id": "deleted", "org_id": "org", "environment": "qa", "status": "active", "deleted_at": "deleted"},
        ],
    }
    return SimpleNamespace(table=lambda name: Query(tables[name])), tables


ROW = {"id": "action", "org_id": "org", "workflow_run_id": "run", "connector_id": "bound"}
SOURCE = {"connector_id": "bound", "environment": "qa", "account": "portal1", "record_id": "4242"}


def test_bound_legacy_row(database):
    db, _ = database
    assert m.originating_read_scope(db, "org", ROW) == ("qa", "bound")


@pytest.mark.parametrize("connector", [None, "", "prod", "foreign", "inactive", "deleted", "missing"])
def test_invalid_connector_refused(database, connector):
    db, _ = database
    with pytest.raises(m.MeasurementScopeUnavailable):
        m.originating_read_scope(db, "org", ROW | {"connector_id": connector})


@pytest.mark.parametrize("mutation", [
    {"workflow_run_id": "wrong"}, {"workflow_run_id": "missing"}, {"org_id": "other"},
])
def test_invalid_run_refused(database, mutation):
    db, _ = database
    with pytest.raises(m.MeasurementScopeUnavailable):
        m.originating_read_scope(db, "org", ROW | mutation)


@pytest.mark.parametrize("change", [
    {"environment_id": None}, {"environment_id": "recreated"}, {"environment": "production"},
])
def test_original_workspace_identity_required(database, change):
    db, tables = database
    tables["workflow_runs"][0].update(change)
    with pytest.raises(m.MeasurementScopeUnavailable):
        m.originating_read_scope(db, "org", ROW)


def test_inactive_original_workspace_refused(database):
    db, tables = database
    tables["environments"][0]["is_active"] = False
    with pytest.raises(m.MeasurementScopeUnavailable):
        m.originating_read_scope(db, "org", ROW)


def test_sealed_source_can_supply_absent_projection_connector(database):
    db, _ = database
    row = ROW | {"connector_id": None, "metadata": {"governed_receipt": {"source": SOURCE}}}
    assert m.originating_read_scope(db, "org", row) == ("qa", "bound")


@pytest.mark.parametrize("connector,source", [
    ("prod", SOURCE), (None, SOURCE | {"environment": "production"}), (None, SOURCE | {"account": ""}),
    (None, SOURCE | {"connector_id": "foreign"}), ("bound", None),
])
def test_inconsistent_receipt_refused(database, connector, source):
    db, _ = database
    row = ROW | {"connector_id": connector, "metadata": {"governed_receipt": {"source": source}}}
    with pytest.raises(m.MeasurementScopeUnavailable):
        m.originating_read_scope(db, "org", row)


def test_default_reader_does_not_fall_back_and_reuses_exact_scope(database, monkeypatch):
    db, _ = database
    factory = Mock(return_value=object())
    monkeypatch.setattr(m, "tool_reader", factory)
    cache = {}
    first = m._default_reader(db, "org", ROW, None, cache)
    assert m._default_reader(db, "org", ROW, None, cache) is first
    with pytest.raises(m.MeasurementScopeUnavailable):
        m._default_reader(db, "org", ROW | {"connector_id": None}, None, cache)
    factory.assert_called_once_with(db, "org", None, environment_name="qa", connector_id="bound")


def test_product_reader_marks_observations_as_scope_sensitive():
    read = m.tool_reader(None, "org", SimpleNamespace(), environment_name="qa", connector_id="bound")
    assert read._requires_scoped_observations is True


def test_unscoped_observations_cannot_admit_credit_even_when_record_passes(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.marketplace.schemas import RecipeContributionConfig
    from app.outcome_packs import observation_operands, registry
    from app.services import cognitive_metrics
    from app.plays import verification

    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    recipe = SimpleNamespace(
        key="scoped-observation", measure_after_hours=1, measure_window_days=2,
        contributions=[RecipeContributionConfig(
            metric_key="test_metric",
            when={"all":[{"field":"current.stage","op":"eq","value":"won"},
                         {"field":"observations.sentiment.direction","op":"eq","value":"rising"}]})],
    )
    monkeypatch.setattr(registry, "get_recipe", lambda _: (None, recipe))
    monkeypatch.setattr(registry, "metric_definition", lambda _: {"direction":"increase"})
    monkeypatch.setattr(m, "_existing_decisions", lambda *_: set())
    monkeypatch.setattr(cognitive_metrics, "get_org_metric_semantics", lambda *_: {})
    operands = Mock(return_value={"sentiment":{"direction":"rising"}})
    monkeypatch.setattr(observation_operands, "observation_operands", operands)
    write = Mock()
    monkeypatch.setattr(m, "_write_decision", write)
    inconclusive = Mock()
    monkeypatch.setattr(verification, "record_inconclusive_play_result", inconclusive)
    def reader(*_):
        return {"current":{"stage":"won"}}
    reader._requires_scoped_observations = True
    action = ROW | {"created_at": (now-timedelta(hours=2)).isoformat(),
        "metadata":{"verification_state":"ACTIONED","source_record_candidates":[
            {"recipe_key": recipe.key, "system":"hubspot","record_type":"company","record_id":"123"}]}}
    pending = m.measure_actioned_row(object(), "org", action, reader=reader, now=now)
    assert pending.pending == 1 and pending.verified == pending.failed == 0
    expired = m.measure_actioned_row(object(), "org", action, reader=reader, now=now+timedelta(days=3))
    assert expired.inconclusive == 1
    inconclusive.assert_called_once()
    assert "provenance unavailable" in inconclusive.call_args.kwargs["reason"]
    operands.assert_not_called()
    write.assert_not_called()


def test_original_provider_binding_is_read_from_run_and_not_shared_between_runs(database, monkeypatch):
    db, tables = database
    receipt = {"action": "freshservice.tickets.update_status", "source": SOURCE}
    row = ROW | {"metadata": {"objective_id": "objective", "governed_receipt": receipt}}
    binding = {"action": receipt["action"], "providerWorkspaceId": 7, "providerClientId": 9}
    tables["workflow_runs"][0]["definition_snapshot"] = {"_core_objective_binding": binding}
    tables["workflow_runs"].append(tables["workflow_runs"][0] | {"id": "other-run", "definition_snapshot": {
        "_core_objective_binding": binding | {"providerWorkspaceId": 8}}})
    factory = Mock(side_effect=lambda *a, **kw: object())
    monkeypatch.setattr(m, "tool_reader", factory)
    cache = {}
    first = m._default_reader(db, "org", row, None, cache)
    second = m._default_reader(db, "org", row | {"workflow_run_id": "other-run"}, None, cache)
    assert first is not second
    assert factory.call_args_list[0].kwargs["provider_binding"] == binding
    assert factory.call_args_list[1].kwargs["provider_binding"]["providerWorkspaceId"] == 8
    tables["workflow_runs"][0]["definition_snapshot"] = {}
    with pytest.raises(m.MeasurementScopeUnavailable):
        m._default_reader(db, "org", row, None, cache)


@pytest.mark.parametrize("current,baseline,expected_calls,expected", [
    ("bound", "bound", 2, {"current": {"value": 7}, "baseline": {"value": 9}}),
    ("foreign", "bound", 1, {"current": None, "baseline": None}),
    (None, "bound", 1, {"current": None, "baseline": None}),
    ("bound", "foreign", 2, {"current": None, "baseline": None}),
    ("bound", None, 2, {"current": None, "baseline": None}),
])
def test_pinned_read_rejects_substituted_current_or_baseline(database, monkeypatch, current, baseline, expected_calls, expected):
    """Reconcile #643 against the canonical compiled reader, not the old direct invocation."""
    db, _ = database
    provider = Mock(side_effect=[SimpleNamespace(connector_id=current, success=True, data={"value": 7}),
                                 SimpleNamespace(connector_id=baseline, success=True, data={"value": 9})])
    monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", provider)
    monkeypatch.setattr(m, "read_params", lambda *a, **k: {})
    read = m._default_reader(db, "org", ROW, SimpleNamespace(), {})
    recipe = SimpleNamespace(key="fixture-recipe", read_action="fixture.read", baseline_read=True, read_as_evidence=False, record_from_evidence=False, record_tokens={})
    assert read(recipe, "record", {}) == expected
    assert provider.call_count == expected_calls
    assert all(call.args[0].connector_id == "bound" and call.args[0].environment_name == "qa"
               for call in provider.call_args_list)
