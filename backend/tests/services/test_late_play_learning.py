"""A result checked at its source after its run's own event has gone by still reaches the next choice."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import outcome_learning_handler as handler
from app.services import play_outcome_measurement as measurement
from app.services.outcome_attribution_service import OutcomeAttributionService
from app.services.recommendation_quality_engine import RecommendationQualityEngine
from tests.services import test_marketing_to_sales as chain
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG, OTHER = chain.ORG, "org-late-other"
NOW = datetime.now(timezone.utc)
ON = SimpleNamespace(outcome_learning_handler_enabled=True)


def result(n, *, run="run-1", state="VERIFIED FAILURE", verified=True, org=ORG, days=0, key="marketing_to_sales_move_budget"):
    return {"id": f"res-{n:04d}", "org_id": org, "workflow_run_id": run, "outcome_event": "play_business_result", "created_at": (NOW - timedelta(days=days)).isoformat(),
            "metadata": {"verification_state": state, "verified": verified, "source_of_record_verified": verified, "play_key": key}}


def db(*rows, **params):
    store = FakeSupabaseDB(range_filters=True)
    store.tables |= {"intelligence_outcome_events": list(rows), "work_objects": [{"id": "wo", "org_id": ORG, "department": "marketing"}],
                     "workflow_runs": [{"id": run, "org_id": org, "status": "completed", "parameters": {"play": {"key": "marketing_to_sales_move_budget"}, **params}}
                                       for org, run in sorted({(r["org_id"], r["workflow_run_id"]) for r in rows})]}
    return store


def learned(store):
    return [r for r in store.tables["intelligence_outcome_events"] if r.get("task_type") == "play_business_result"]


def late(store, settings=ON, org=ORG):
    return asyncio.run(handler.learn_late_play_results(store, settings, org_id=org, now=NOW))


def test_it_is_learned_once_however_often_the_tick_runs():
    store = db(result(1), work_object_id="wo")
    assert late(store) == {"recorded": 1, "already_recorded": 0, "errors": 0}
    assert late(store) == {"recorded": 0, "already_recorded": 0, "errors": 0}  # Found learned before its run is even read.
    (row,) = learned(store)
    assert (row["outcome_event"], row["department"], row["metadata"]["source_play_result_id"]) == ("business_metric_declined", "marketing", "res-0001")


@pytest.mark.parametrize("row, settings", [
    (result(1, state="ACTIONED", verified=False), ON), (result(1, state="INCONCLUSIVE", verified=False), ON), (result(1, org=OTHER), ON),
    (result(1, days=8), ON), (result(1, key="another-play"), ON), (result(1), SimpleNamespace(outcome_learning_handler_enabled=False)), (result(1), SimpleNamespace()),
], ids=["only done", "inconclusive", "another workspace", "long ago", "not that run's play", "learning off", "no setting"])
def test_nothing_else_is_learned(row, settings):
    store = db(row)
    assert late(store, settings)["recorded"] == 0 and not learned(store)


@pytest.mark.parametrize("status, params", [
    ("running", {}), ("awaiting_approval", {}), ("completed", {"invoke_action": "hubspot.deals.update"}), ("completed", {"requires_outcome_verification": True}),
])
def test_a_run_its_own_event_refuses_is_refused_here_too(status, params):
    store = db(result(1), **params)
    store.tables["workflow_runs"][0]["status"] = status
    event = {"event_id": "e", "org_id": ORG, "event_type": handler.EVENT_EXECUTION_OUTCOME_FINALIZED, "aggregate_type": "workflow_run", "aggregate_id": "run-1",
             "payload": {"run_id": "run-1", "status": status}}
    assert "skipped" in handler.handle_execution_outcome_finalized(store, event, ON)
    assert late(store)["recorded"] == 0 and not learned(store)


def test_a_success_credited_to_another_play_and_erased_learning_stay_out():
    helped = result(1, state="VERIFIED SUCCESS")
    helped["metadata"]["counted_in_total"] = False
    marker = {"id": "zz", "org_id": ORG, "outcome_event": "play_learning_erased", "metadata": {"erasure_scope": "org", "erased_through": (NOW - timedelta(days=1)).isoformat()}}
    store = db(helped, result(2, days=2), result(3))
    store.tables["intelligence_outcome_events"].append(marker)
    assert late(store)["recorded"] == 1 and learned(store)[0]["metadata"]["source_play_result_id"] == "res-0003"


def test_a_run_with_very_many_results_is_learned_whole():
    store = db(*(result(n, state="ACTIONED", verified=False) for n in range(70)), *(result(n) for n in range(70, 480)))
    assert late(store)["recorded"] == 410


def test_more_than_a_page_is_all_learned_and_one_that_fails_waits_for_the_next_tick(monkeypatch):
    store = db(*(result(n, run=f"run-{n:04d}") for n in range(handler._LATE_PAGE + 5)))
    whole = RecommendationQualityEngine.learn_from_run_outcome

    async def some(self, client, *, run_id, **kw):
        if run_id == "run-0003":
            raise ConnectionError("synthetic")
        return await whole(self, client, run_id=run_id, **kw)

    monkeypatch.setattr(RecommendationQualityEngine, "learn_from_run_outcome", some)
    assert late(store) == {"recorded": handler._LATE_PAGE + 4, "already_recorded": 0, "errors": 1}
    monkeypatch.undo()
    assert late(store)["recorded"] == 1 and len(learned(store)) == handler._LATE_PAGE + 5


@pytest.mark.parametrize("on", [True, False])
def test_the_measurement_tick_itself_hands_them_over(monkeypatch, on):
    store, order = db(result(1)), []
    monkeypatch.setattr(measurement, "measure_pending_play_results", lambda *_a, **_k: {"verified": 1, "learning_pending": 1})
    service = OutcomeAttributionService(settings=SimpleNamespace(outcome_learning_handler_enabled=on))
    assert asyncio.run(service._measure_play_results_due(store, ORG)) == 1 and len(learned(store)) == on

    async def broken(*_a, **_k):
        order.append("tried")
        raise RuntimeError("synthetic")

    monkeypatch.setattr(handler, "learn_late_play_results", broken)
    assert asyncio.run(service._measure_play_results_due(store, ORG)) == 1 and order == ["tried"]


def test_plans_go_first_and_the_server_answers_others_meanwhile(monkeypatch):
    from app.services import objective_capability_composer as composer
    from app.services import objective_continuation as continuation

    order, went_on = [], asyncio.Event()

    async def onward(*_a, **_k):
        order.append("continue")

    async def slow(*_a, **_k):
        order.append("learn")
        loop.call_soon_threadsafe(went_on.set)
        time.sleep(0.05)  # A database call that blocks.
        return {"recorded": 0, "errors": 0}

    async def tick():
        nonlocal loop
        loop = asyncio.get_running_loop()
        working = asyncio.create_task(OutcomeAttributionService(settings=ON)._measure_play_results_due(object(), ORG))
        await went_on.wait()
        assert not working.done()  # This ran while the learning was still blocked.
        return await working

    loop = None
    monkeypatch.setattr(measurement, "measure_pending_play_results", lambda *_a, **_k: {"verified": 2})
    monkeypatch.setattr(composer, "replan_due_objectives", lambda *_a, **_k: order.append("replan"))
    monkeypatch.setattr(continuation, "continue_due_objectives", onward)
    monkeypatch.setattr(handler, "learn_late_play_results", slow)
    assert asyncio.run(tick()) == 2 and order == ["replan", "continue", "learn"]


def test_late_results_change_the_next_choice_with_no_event_at_all(monkeypatch):
    """The run's own event came before anything was checked. Only the tick tells the ranker what the source said."""
    async def nothing_yet(*_a, **_k):
        return {}

    store = FakeSupabaseDB(range_filters=True)
    with monkeypatch.context() as early:
        early.setattr(RecommendationQualityEngine, "learn_from_run_outcome", nothing_yet)
        chain.finished(store, 5, "marketing_to_sales_move_budget", deals_now=["lost"])
    next_choice = lambda: chain.look(chain.uneven(), ranker=chain.ranker(store, opted_in=(ORG,)))["first"]  # noqa: E731
    assert not learned(store) and next_choice() == "move_budget"
    assert late(store)["recorded"] == 15 and next_choice() == "no_change"
