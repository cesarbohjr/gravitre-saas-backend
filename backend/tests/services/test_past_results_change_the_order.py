"""What past results do to a later decision, with and without them, on the product's own path. No model is called."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.outcome_learning_service import OutcomeLearningService, success_rate
from app.services.recommendation_quality_engine import RecommendationQualityEngine

ORG, OTHER = "org-1", "org-2"
CARDS = [{"id": "renewals", "confidence": 0.7}, {"id": "overdue", "confidence": 0.65}]


class _Events:
    def __init__(self, rows):
        self.rows = rows

    def table(self, _name):
        return _Events(list(self.rows))

    def select(self, *_a):
        return self

    def eq(self, key, value):
        self.rows = [r for r in self.rows if r.get(key) == value]
        return self

    def gte(self, key, value):
        self.rows = [r for r in self.rows if r[key] >= value]
        return self

    def order(self, *_a, **_k):
        return self

    limit = order

    def execute(self):
        return SimpleNamespace(data=self.rows)


def was(event, card="renewals", *, n=5, org=ORG, days=1, **more):
    at = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return [{"org_id": org, "entity_type": "recommendation", "entity_id": card, "outcome_event": event, "created_at": at, **more} for _ in range(n)]


def service(rows):
    it = OutcomeLearningService(SimpleNamespace())
    it._client = lambda: _Events(rows)
    return it


OPTED_IN = "app.services.org_learning_profile_service.OrgLearningProfileService.private_outcome_opt_in"


def allowed(yes):
    """Whether the workspace said its own results may be used again."""
    return patch(OPTED_IN, new=lambda _self, org: "2027-01-01" if yes and org == ORG else None)


async def order(rows, yes=True):
    engine = RecommendationQualityEngine(SimpleNamespace(outcome_learning_handler_enabled=False))
    engine._outcomes = service(rows)
    with allowed(yes):
        return await _ranked(engine)


async def _ranked(engine):
    ranked = await engine.rank_recommendations([dict(c) for c in CARDS], org_id=ORG)
    return [c["id"] for c in ranked], any(c["past_results_used"] for c in ranked)


FIRST, SWAPPED = ["renewals", "overdue"], ["overdue", "renewals"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("rows", "expected", "used"), [
    ([], FIRST, False),
    (was("recommendation_rejected"), SWAPPED, True),  # Turned down every time. This used to count as "don't know".
    (was("recommendation_approved", "overdue"), SWAPPED, True),
    (was("recommendation_approved"), FIRST, True),
    (was("recommendation_created", n=40), FIRST, False),  # Shown often isn't turned down.
    (was("recommendation_created", n=40) + was("recommendation_approved", n=5), FIRST, True),
    (was("recommendation_rejected", n=4), FIRST, False),  # Too few to go by.
    (was("recommendation_rejected", days=91), FIRST, False),  # Too long ago.
    (was("recommendation_rejected", org=OTHER), FIRST, False),
])
async def test_past_results_change_the_order_only_when_they_say_something(rows, expected, used):
    assert await order(rows) == (expected, used)
    assert await order(rows, yes=False) == (FIRST, False)  # Nobody said these may be used.


class _Withdrawn:
    """Allowed when first asked, withdrawn while the results are read."""

    def __init__(self, asked=1):
        self.left = asked

    def __call__(self, _service, _org):
        self.left -= 1
        return "2027-01-01" if self.left >= 0 else None


def withdrawn(asked=1):
    answer = _Withdrawn(asked)
    return patch(OPTED_IN, new=lambda self, org: answer(self, org))


@pytest.mark.asyncio
async def test_withdrawn_while_results_are_read_they_dont_count():
    engine = RecommendationQualityEngine(SimpleNamespace(outcome_learning_handler_enabled=False))
    engine._outcomes = service(was("recommendation_rejected"))
    with withdrawn():
        assert await _ranked(engine) == (FIRST, False)
    people = [{"persona_key": "a", "score": 0.6}, {"persona_key": "b", "score": 0.55}]
    engine._outcomes = SimpleNamespace(calculate_outcome_score=AsyncMock(side_effect=lambda _o, _t, key, since_days: {"status": "ok", "score": float(key == "b")}))
    for given, first in ((allowed(True), "b"), (withdrawn(), "a"), (allowed(False), "a")):
        with given:
            assert (await engine.rank_specialist_candidates(ORG, people))[0]["persona_key"] == first


@pytest.mark.asyncio
async def test_signals_kept_for_a_moment_dont_outlive_the_permission():
    from app.services import business_signals_engine as signals

    engine = signals.BusinessSignalsEngine(SimpleNamespace())
    engine._quality = RecommendationQualityEngine(SimpleNamespace(outcome_learning_handler_enabled=False))
    engine._quality._outcomes = service(was("recommendation_rejected"))

    async def first(answer):
        async def rank(_found, **_kw):
            return await RecommendationQualityEngine.rank_recommendations(engine._quality, [dict(c) for c in CARDS], org_id=ORG)

        with answer, patch.object(engine._quality, "rank_recommendations", AsyncMock(side_effect=rank)) as ranked:
            return (await engine.collect_signals(ORG, client=MagicMock(), include_predictive=False))["signals"][0]["id"], ranked.await_count

    signals._SIGNALS_CACHE.clear()
    assert await first(allowed(True)) == ("overdue", 1)
    assert await first(allowed(True)) == ("overdue", 0)  # Kept.
    assert await first(allowed(False)) == ("renewals", 1)
    signals._SIGNALS_CACHE.clear()
    assert (await first(withdrawn(3)))[0] == "overdue"  # Withdrawn after ranking: nothing is kept under the old permission.
    assert not signals._SIGNALS_CACHE


@pytest.mark.asyncio
async def test_the_map_isnt_shown_from_memory_after_the_permission_changed():
    from app.services import intelligence_projection_service as projection

    made = projection.IntelligenceProjectionService(SimpleNamespace())
    kept = object()
    made._cache[f"{ORG}:production:24"] = projection._CacheEntry(kept, None, projection.time.time() + 45, "2027-01-01")
    with patch.object(projection, "get_supabase_client", side_effect=LookupError("made again")):
        with allowed(True):
            assert await made.build_snapshot(ORG) is kept
        with allowed(False), pytest.raises(LookupError):
            await made.build_snapshot(ORG)


@pytest.mark.asyncio
async def test_usage_order_is_dropped_when_withdrawn_meanwhile():
    from app.services.cf_rank_service import soft_rank_heuristic_payload_async as rank

    at = "app.services.cf_rank_service."
    with (patch(at + "training_gate_status", return_value={"ready": True}), patch(at + "load_scored_interactions", return_value=[]),
          patch(at + "item_affinity_scores", return_value={"card:overdue": 1.0}), patch("app.ml.model_catalog.load_org_trained_catalog_model", AsyncMock(return_value=None))):
        for answer, first in ((allowed(True), "overdue"), (withdrawn(), "renewals")):
            with answer:
                shown = await rank(MagicMock(), ORG, {"recommendations": [dict(c) for c in CARDS]}, settings=SimpleNamespace())
            assert shown["recommendations"][0]["id"] == first


@pytest.mark.parametrize("yes", [True, False])
def test_the_builder_counts_who_accepted_what_only_where_allowed(yes):
    from app.routers.meson import meson_suggestions_route

    meson = MagicMock()
    meson.load_feedback_summary.return_value = {"dismissed_ids": {"x"}, "by_suggestion": {"y": {"accepted": 2}}}
    with allowed(yes), patch("app.routers.meson.shared_service_client"):
        meson_suggestions_route(MagicMock(), {}, ORG, SimpleNamespace(), meson)
    used = meson.get_workflow_suggestions.call_args.kwargs["feedback_summary"]
    assert used == {"dismissed_ids": {"x"}, "by_suggestion": {"y": {"accepted": 2}} if yes else {}}


@pytest.mark.asyncio
async def test_a_period_means_that_period():
    it = service(was("recommendation_approved", days=2, n=3) + was("recommendation_approved", days=20, n=6))
    assert (await it.load_admin_outcomes_summary(ORG, period_days=7))["summary"]["total_events"] == 3
    assert (await it.load_admin_outcomes_summary(ORG, period_days=30))["summary"]["total_events"] == 9


def test_runs_go_by_whether_they_finished_and_suggestions_dont():
    ran = [{"outcome_event": "workflow_executed"}] * 9 + [{"outcome_event": "workflow_failed"}]
    assert success_rate(ran, of_runs=True) == (0.9, 10) and success_rate(ran) == (0.0, 0)


@pytest.mark.asyncio
async def test_a_model_isnt_marked_down_for_predictions_nobody_has_checked():
    pending = was("prediction_generated", model_name="m", n=30)
    assert (await service(pending).get_model_outcome_score(ORG, "m"))["status"] == "insufficient_data"
    checked = pending + was("prediction_validated", model_name="m", n=4) + was("prediction_missed", model_name="m", n=1)
    assert (await service(checked).get_model_outcome_score(ORG, "m"))["score"] == 0.8


@pytest.mark.asyncio
@pytest.mark.parametrize("yes", [True, False])
@pytest.mark.parametrize(("rows", "used_by_people", "first", "used"), [
    ([], {}, "renewals", False),
    (was("recommendation_rejected"), {}, "overdue", True),
    ([], {"card:overdue": 1.0}, "overdue", False),  # Ordered by what people used. Sorting by fixed confidence afterwards used to undo it.
    (was("recommendation_rejected", "overdue"), {"card:overdue": 1.0}, "renewals", True),  # People said no: that counts for more.
    (was("recommendation_approved", "another", department="sales"), {"card:overdue": 1.0}, "overdue", False),  # The department's results are the same for both.
])
async def test_the_page_orders_by_what_was_learned_and_says_so(rows, used_by_people, first, used, yes):
    from app.routers.intelligence_engine import intelligence_heuristic_recommendations as page

    engine = RecommendationQualityEngine(SimpleNamespace(outcome_learning_handler_enabled=False))
    engine._outcomes = service(rows)
    at = "app.services.recommendation_heuristics_service."
    payload = {"recommendations": [dict(c) for c in CARDS], "executed": False}
    with (allowed(yes), patch(at + "load_heuristic_signals", return_value=dict.fromkeys(("connected_connectors", "usage_by_connector", "installed_packs"))),
          patch(at + "build_heuristic_recommendations", return_value=payload), patch(at + "assert_no_execute_surface"), patch(at + "load_dismissed_card_ids", return_value=set()),
          patch("app.services.cf_rank_service.training_gate_status", return_value={"ready": bool(used_by_people)}), patch("app.services.cf_rank_service.load_scored_interactions", return_value=[]),
          patch("app.services.cf_rank_service.item_affinity_scores", return_value=used_by_people), patch("app.ml.model_catalog.load_org_trained_catalog_model", AsyncMock(return_value=None)),
          patch("app.workflows.repository.get_supabase_client"), patch("app.services.recommendation_quality_engine.get_recommendation_quality_engine", return_value=engine)):
        shown = await page(ORG, ({"user_id": "u"}, ORG, "member"), SimpleNamespace())
    expected = (first, used, bool(used_by_people), 2) if yes else ("renewals", False, False, 2)
    assert (shown["recommendations"][0]["id"], shown["outcomeRanked"], shown["cfRanked"], len(shown["recommendations"])) == expected


PASSAGES = [{"id": name, "document_id": name, "content": f"about {name}", "score": score} for name, score in
            (("a", 0.50), ("b", 0.49), ("c", 0.48), ("d", 0.47), ("e", 0.46), ("f", 0.10))]
FEEDBACK = {"a": 0.9, "b": 0.9, "d": 0.1, "e": 1.0}


@pytest.mark.asyncio
@pytest.mark.parametrize("scored_by", ["cross_encoder", "lexical_overlap", "nothing relevant"])
@pytest.mark.parametrize(("opted_in", "feedback", "given"), [
    (True, FEEDBACK, ["a", "b", "e", "c"]),  # "e" was helpful before; cut first, it would never have reached the answer. "d" wasn't. Nobody rated "c".
    (False, FEEDBACK, ["a", "b", "c", "d"]),
    (True, {}, ["a", "b", "c", "d"]),
    (True, {"e": 1.0}, ["a", "b", "c", "d"]),  # Too few rated documents to go by.
    (True, RuntimeError("down"), ["a", "b", "c", "d"]),  # The search still answers.
])
async def test_what_was_helpful_before_reaches_chats_answer_only_with_consent(opted_in, feedback, given, scored_by):
    from app.services import rag_service
    from app.services.unified_turn_knowledge_context import _retrieve_org_rag

    cache = MagicMock(record_hit=AsyncMock(), record_miss=AsyncMock())
    cache.get_sync.side_effect = lambda kind, *_parts: {"vector": [0.1], "method": "fixture"} if kind == "embedding" else None
    settings = MagicMock(rag_query_source_liveness_check_enabled=False, rag_rerank_score_threshold=0.6 if scored_by.startswith("n") else 0.35)
    with patch.object(rag_service, "get_settings", return_value=settings), patch.object(rag_service, "get_model_router"):
        rag = rag_service.RAGService()
    fetch = AsyncMock(**({"side_effect": feedback} if isinstance(feedback, Exception) else {"return_value": feedback}))
    with (patch.object(rag_service, "get_cache_service", return_value=cache), patch.object(rag_service, "get_supabase_client"),
          patch("app.services.memory_source_liveness.epoch_parts", return_value=()), patch.object(rag_service, "search_chunks", return_value=[dict(p) for p in PASSAGES]),
          patch.object(rag_service, "fetch_bm25_corpus", return_value=([], "fixture")), patch.object(rag_service, "fetch_source_reliability_scores", fetch),
          patch.object(rag_service, "rrf_merge", side_effect=lambda rows, _words, top_k: rows[:top_k]),
          patch.object(rag_service, "rerank_rows", side_effect=lambda _q, rows, top_k, settings: (rows[:top_k], "cross_encoder" if scored_by.startswith("n") else scored_by)),
          patch.object(rag_service, "get_weight_for_org", AsyncMock(return_value=0.15)),
          patch("app.services.org_learning_profile_service.OrgLearningProfileService.private_outcome_opt_in", new=lambda _self, _org: "2027-01-01" if opted_in else None),
          patch("app.services.rag_service.get_rag_service", return_value=rag), patch("app.services.unified_turn_knowledge_context.liveness_check_enabled", return_value=False)):
        _text, _meta, rows = await _retrieve_org_rag(org_id=ORG, query="what do we promise on renewals", agent=None, settings=settings)
    # Without the model that scores relevance, feedback may order the chosen passages but not choose them.
    assert ([row["passage_id"] for row in rows] if scored_by == "cross_encoder" else sorted(row["passage_id"] for row in rows)) == (
        given if scored_by == "cross_encoder" else ["a", "b", "c", "d"])
    assert fetch.await_count == int(opted_in)


def test_a_liked_page_about_something_else_isnt_chosen_over_the_answer():
    from app.services import rag_service

    found = [{"id": f"c{n:02}", "document_id": f"c{n:02}", "content": "renewal terms", "score": 0.9 - n / 100} for n in range(19)]
    found.append({"id": "menu", "document_id": "menu", "content": "Canteen menu", "score": 0.1})
    cache = MagicMock(record_hit=AsyncMock(), record_miss=AsyncMock())
    kept = {}
    cache.get_sync.side_effect = lambda kind, *parts: {"vector": [0.1], "method": "fixture"} if kind == "embedding" else kept.get((kind, parts))
    cache.set_sync.side_effect = lambda kind, value, _seconds, *parts, **_k: kept.__setitem__((kind, parts), value)
    settings = MagicMock(rag_query_source_liveness_check_enabled=False, rag_cross_encoder_enabled=False)
    with patch.object(rag_service, "get_settings", return_value=settings), patch.object(rag_service, "get_model_router"):
        rag = rag_service.RAGService()
    with (allowed(True), patch.object(rag_service, "get_cache_service", return_value=cache), patch.object(rag_service, "get_supabase_client"),
          patch("app.services.memory_source_liveness.epoch_parts", return_value=()), patch.object(rag_service, "search_chunks", return_value=[dict(p) for p in found]),
          patch.object(rag_service, "fetch_bm25_corpus", return_value=([], "fixture")),
          patch.object(rag_service, "fetch_source_reliability_scores", AsyncMock(return_value={"menu": 1.0, "c05": 0.5, "c06": 0.5})),
          patch.object(rag_service, "get_weight_for_org", AsyncMock(return_value=0.35))):
        for top_k in (3, 8, 3):  # The second and third read what the first kept.
            rows, _metrics = asyncio.run(rag.retrieve_hybrid_rows(ORG, "what do we promise", top_k=top_k))
            assert [r["id"] for r in rows] == [f"c{n:02}" for n in range(top_k)]


@pytest.mark.asyncio
async def test_sources_are_scored_by_the_newest_feedback_and_off_the_loop():
    from app.ml.source_reliability import fetch_source_reliability_scores

    client = MagicMock()
    asked = client.table.return_value.select.return_value.eq.return_value.not_.is_.return_value.order
    asked.return_value.limit.return_value.execute.return_value = SimpleNamespace(data=[
        {"source_document_id": "d", "message_id": f"m{i}", "outcome_helpful": i > 2} for i in range(10)])
    with patch("app.ml.source_reliability.run_io", AsyncMock(side_effect=lambda call: call())) as off_the_loop:
        assert await fetch_source_reliability_scores(ORG, client) == {"d": 0.7}
    assert asked.call_args.args == ("recorded_at",) and asked.call_args.kwargs == {"desc": True} and off_the_loop.await_count == 1
