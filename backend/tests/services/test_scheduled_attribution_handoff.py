"""Disposable scheduler handoff regression (no provider or database)."""
import asyncio
from types import SimpleNamespace

import pytest

from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services.outcome_attribution_service import OutcomeAttributionService


@pytest.mark.parametrize("verified", [0, 1])
def test_scheduled_measurement_finishes_before_same_org_replan(monkeypatch, verified):
    calls = []
    settings = SimpleNamespace()
    service = OutcomeAttributionService(settings=settings)
    client = object()

    def measure(actual_client, *, org_id, settings):
        calls.append(("measure", actual_client, org_id, settings))
        return {"verified": verified}

    def replan(actual_client, *, org_id, settings):
        calls.append(("replan", actual_client, org_id, settings))

    monkeypatch.setattr(measurement, "measure_pending_play_results", measure)
    monkeypatch.setattr(composer, "replan_due_objectives", replan)

    assert asyncio.run(service._measure_play_results_due(client, "fixture-org")) == verified
    assert calls == [
        ("measure", client, "fixture-org", settings),
        ("replan", client, "fixture-org", settings),
    ]


def test_failed_measurement_does_not_pass_into_replan(monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("fixture measurement failure")

    def unexpected(*_args, **_kwargs):
        pytest.fail("replan ran after a failed measurement")

    monkeypatch.setattr(measurement, "measure_pending_play_results", fail)
    monkeypatch.setattr(composer, "replan_due_objectives", unexpected)
    service = OutcomeAttributionService(settings=SimpleNamespace())
    assert asyncio.run(service._measure_play_results_due(object(), "fixture-org")) == 0


@pytest.mark.parametrize("summary", [
    {"measurement_scan_failed": True},
    {"learning_pending": 1},
    {"learning_delivery": {"errors": 1}},
    {"learning_delivery": {"pending": 1}},
])
def test_incomplete_measurement_or_learning_defers_adaptation(monkeypatch, summary):
    monkeypatch.setattr(measurement, "measure_pending_play_results",
                        lambda *_a, **_kw: {"verified": 1, **summary})
    monkeypatch.setattr(composer, "replan_due_objectives",
                        lambda *_a, **_kw: pytest.fail("replanned on incomplete delivery"))
    service = OutcomeAttributionService(settings=SimpleNamespace())
    assert asyncio.run(service._measure_play_results_due(object(), "fixture-org")) == 1


def test_bounded_measurement_scan_rotates_past_blocked_page_and_wraps(monkeypatch):
    from collections import OrderedDict
    monkeypatch.setattr(measurement, "_SCAN_CURSORS", OrderedDict())
    visited = []
    def scan(_client, *, org_id, limit, after_id, **_kw):
        return [{"id": i, "org_id": org_id} for i in ("a", "b", "c") if i > (after_id or "")][:limit]
    def measure(_client, org_id, row, **_kw):
        visited.append((org_id, row["id"]))
        if row["id"] == "a":
            raise RuntimeError("blocked record")
        return measurement.MeasurementSummary(verified=1)
    monkeypatch.setattr(measurement, "_actioned_rows", scan)
    monkeypatch.setattr(measurement, "measure_actioned_row", measure)
    monkeypatch.setattr(measurement, "recover_play_learning", lambda *_a, **_kw: {})
    def run(org):
        return measurement.measure_pending_play_results(object(), org_id=org, limit=2, reader=lambda *_: {})
    assert run("org-a")["errors"] == 1
    assert run("org-b")["errors"] == 1
    assert run("org-a")["verified"] == 1
    assert run("org-a")["errors"] == 1
    assert visited == [("org-a", "a"), ("org-a", "b"), ("org-b", "a"), ("org-b", "b"),
                       ("org-a", "c"), ("org-a", "a"), ("org-a", "b")]


def test_learning_recovery_rotates_and_retries_without_provider(monkeypatch):
    from collections import OrderedDict
    from app.services import verified_play_learning as learning
    monkeypatch.setattr(measurement, "_SCAN_CURSORS", OrderedDict())
    visited = []
    class Query:
        cursor = ""
        def select(self, *_): return self
        def eq(self, *_): return self
        def gte(self, *_): return self
        def gt(self, _, value): self.cursor = value; return self
        def order(self, *_, **_kw): return self
        def limit(self, cap): self.cap = cap; return self
        def execute(self):
            return SimpleNamespace(data=[{"id": i, "org_id": "org"} for i in ("a","b","c")
                                         if i > self.cursor][:self.cap])
    def deliver(_client, org, result, *, delivered_at):
        assert delivered_at.utcoffset() is not None     # recovery passes its own trusted tick instant
        visited.append((org, result))
        return "pending" if result == "a" else "complete"
    monkeypatch.setattr(learning, "deliver_verified_play_learning", deliver)
    client = SimpleNamespace(table=lambda _: Query())
    def run():
        return measurement.recover_play_learning(client, org_id="org", limit=2, now=measurement._now())
    assert run()["pending"] == 1
    assert run()["complete"] == 1
    assert run()["pending"] == 1
    assert visited == [("org","a"),("org","b"),("org","c"),("org","a"),("org","b")]
