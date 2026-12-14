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
