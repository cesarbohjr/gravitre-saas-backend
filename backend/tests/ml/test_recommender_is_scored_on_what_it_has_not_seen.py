"""The card recommender, scored on answers hidden from it, and what a model's results are counted from. Synthetic people; nothing is saved."""
from __future__ import annotations

import random
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from app.ml.cf_interaction_ingest import item_affinity_scores
from app.ml.cf_matrix_factorization import CfMatrixFactorizer, clearly_better
from app.ml.cf_soft_rank import soft_rank_cards
from app.ml.intelligence_training import champion_challenger_decision, train_cf_matrix_factorizer

PEOPLE, ITEMS = 12, 15


def _rows(kind: str, seed: int, n: int = 150) -> list[dict]:
    """Chance: anybody, anything. Popular: the first items are liked by all. Taste: three groups, each with its own five items."""
    draw = random.Random(f"{kind}{seed}")
    rows = []
    for _ in range(n):
        person = draw.randrange(PEOPLE)
        item = draw.randrange(ITEMS)
        if kind == "popular":
            item = min(ITEMS - 1, int(draw.expovariate(0.35)))
        elif kind == "taste" and draw.random() < 0.9:
            item = draw.randrange(5) * 3 + person % 3
        rows.append({"actor_id": f"u{person}", "item_key": f"card:{item}", "weight": draw.choice([1.0, 2.0])})
    return rows


async def _trained(rows: list[dict]) -> tuple[dict, AsyncMock]:
    saved = AsyncMock(return_value={})
    with (
        patch("app.ml.cf_interaction_ingest.matrix_factorization_gate_status", return_value={"ready": True}),
        patch("app.ml.cf_interaction_ingest.load_scored_interactions", return_value=rows),
        patch("app.ml.intelligence_training.register_trained_artifact_detailed", saved),
        patch("app.ml.intelligence_training.registration_summary", return_value={"trained": True}),
    ):
        return await train_cf_matrix_factorizer("synthetic-org", client=MagicMock(), settings=MagicMock()), saved


def _decision(saved: AsyncMock) -> tuple[bool, str]:
    """A version is stored either way, which is what makes the next try wait two weeks. This is whether it would be used."""
    assert saved.await_count == 1
    return champion_challenger_decision(saved.await_args.kwargs["metrics"], None, has_champion=False)[:2]


@pytest.mark.asyncio
async def test_what_people_like_is_learned_and_beats_what_is_popular():
    for seed in range(5):
        result, saved = await _trained(_rows("taste", seed, 250))
        assert _decision(saved)[0], result
        assert result["metrics"]["auc_roc"] > 0.65 > 0.6 > result["metrics"]["popularity_auc"], result


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["chance", "popular"])
async def test_a_year_of_tries_keeps_nothing_when_there_is_no_more_to_learn_than_what_is_popular(kind):
    used = []
    for fortnight in range(26):
        _, saved = await _trained(_rows(kind, fortnight))
        use, why = _decision(saved)
        used.append(use)
        assert use or why == "not_deployed_not_better_than_what_is_popular"
    assert sum(used) <= 1  # By luck, as with any test of chance.


@pytest.mark.asyncio
async def test_the_cards_people_are_shown_follow_what_they_like_however_big_the_workspace_is():
    """Popularity is a sum over everybody: added as it was, it decided the order alone in a busy workspace."""
    rows = _rows("taste", 4, 600)
    model = CfMatrixFactorizer()
    await model.train(interactions=rows)
    affinity = item_affinity_scores(rows)
    right = []
    for person in range(PEOPLE):
        cards = [{"id": str(item)} for item in range(ITEMS)]
        ranked = soft_rank_cards(cards, affinity, mf_scores=model.score_items(actor_id=f"u{person}"))
        right.append(sum(int(card["id"]) % 3 == person % 3 for card in ranked[:5]) / 5)
        assert sorted(int(card["id"]) for card in ranked) == list(range(ITEMS))
    assert sum(right) / len(right) > 0.8, right


def test_a_card_nobody_knows_is_neither_liked_nor_disliked():
    ranked = soft_rank_cards([{"id": "disliked"}, {"id": "new"}, {"id": "liked"}], {}, mf_scores={"card:liked": 9.0, "card:disliked": 4.0})
    assert [card["id"] for card in ranked] == ["liked", "new", "disliked"]


@pytest.mark.asyncio
async def test_it_ranks_what_a_person_has_not_seen_by_what_people_like_them_chose():
    rows = [row for row in _rows("taste", 1) if not (row["actor_id"] == "u0" and row["item_key"] == "card:3")]
    model = CfMatrixFactorizer()
    await model.train(interactions=rows)
    scores = model.score_items(actor_id="u0")
    assert scores["card:3"] > max(scores["card:4"], scores["card:5"])  # Its group's item, never shown to this person, over the other groups'.


@pytest.mark.asyncio
async def test_its_score_replaces_one_made_on_the_training_data_and_the_reverse_does_not():
    metrics = await CfMatrixFactorizer().train(interactions=_rows("taste", 2, 250))
    assert metrics.mae is None and metrics.mse is None  # They would be compared as if they came from hidden answers.
    old = {"mae": 0.0001, "mse": 0.0001, "custom_metrics": {"method": "truncated_svd"}}
    assert champion_challenger_decision(metrics, old, has_champion=True)[0]
    assert not champion_challenger_decision(old, metrics, has_champion=True)[0]


@pytest.mark.asyncio
async def test_too_little_to_say_is_not_a_score():
    everyone_the_same = [{"actor_id": f"u{p}", "item_key": f"card:{i}", "weight": 1.0} for p in range(4) for i in range(5)] * 3
    result, saved = await _trained(everyone_the_same)
    assert result["metrics"]["auc_roc"] is None and _decision(saved) == (False, "not_deployed_not_better_than_what_is_popular")


@pytest.mark.asyncio
async def test_what_is_waiting_does_not_count_against_a_model():
    from app.services.intelligence_evaluation_service import IntelligenceEvaluationService

    def events(model: str, **how_many: int) -> list[dict]:
        return [{"model_name": model, "task_type": "t", "department": "sales", "outcome_event": event} for event, n in how_many.items() for _ in range(n)]

    service = IntelligenceEvaluationService()
    service._outcomes = MagicMock()
    service._outcomes._fetch_events = AsyncMock(return_value=[
        *events("busy", user_feedback_positive=5, recommendation_approved=1, recommendation_created=30),  # Well liked, and much of it waiting.
        *events("poor", user_feedback_positive=3, user_feedback_negative=3), *events("new", user_feedback_positive=1, recommendation_created=9)])
    compared = (await service.compare_models_for_task("org", "t"))["models"]
    assert compared == {"busy": {"status": "ok", "score": 1.0, "evaluations": 6}, "poor": {"status": "ok", "score": 0.5, "evaluations": 6},
                        "new": {"status": "insufficient_data", "evaluations": 1}}
    assert (await service.recommend_best_model_for_task("org", "t"))["recommended_model"] == "busy"
    assert (await service.get_model_performance_by_department("org", "busy"))["by_department"] == {"sales": {"status": "ok", "score": 1.0, "count": 6}}
    assert (await service.get_model_performance_by_task_type("org", "new"))["by_task_type"] == {"t": {"status": "insufficient_data", "count": 1}}


def test_hidden_answers_stay_hidden():
    """Scores are asked for without the hidden cells, so a scorer that returns what it's given is no better than chance."""
    from app.ml.cf_matrix_factorization import held_out_order

    matrix = np.random.default_rng(3).integers(0, 3, size=(20, 20)).astype(float)
    assert held_out_order(matrix, lambda seen: seen)[0] == 0.5
    assert held_out_order(matrix, lambda seen: matrix)[0] == 1.0


def test_a_gain_for_one_person_is_not_a_gain_for_people():
    assert clearly_better(np.array([0.8, 0.7, 0.75, 0.9, 0.8, 0.7]), 0.5)
    assert not clearly_better(np.array([1.0, 0.5, 0.5, 0.5, 0.5, 0.5]), 0.5)
    assert not clearly_better(np.array([0.9, 0.9, 0.95, np.nan]), 0.5)  # Too few people.
    assert not clearly_better(np.full(6, 0.5), 0.5)


@pytest.mark.asyncio
async def test_a_refused_model_waits_two_weeks_before_the_next_try(monkeypatch):
    """Checked every eight hours, chance data would get a lucky model within weeks. The real registry and the real check, twice in a row."""
    from app.ml import automatic_training, registry
    from tests.services.fake_supabase_db import FakeSupabaseDB

    db, fitted = FakeSupabaseDB(), []
    fit = CfMatrixFactorizer._fit
    monkeypatch.setattr(CfMatrixFactorizer, "_fit", lambda self, *args: (fitted.append(1), fit(self, *args))[1])
    monkeypatch.setattr(automatic_training, "AUTOMATIC_MODELS", ("cf_matrix_factorizer",))
    monkeypatch.setattr(automatic_training, "get_sync_redis", lambda _: MagicMock())
    monkeypatch.setattr(registry, "get_supabase_client", lambda _: db)
    monkeypatch.setattr(registry, "_resolve_created_by", lambda *_: "somebody")  # The fake returns only columns that were written.
    monkeypatch.setattr(registry.ModelRegistry, "_upload_artifact", AsyncMock(return_value="synthetic"))
    monkeypatch.setattr("app.ml.intelligence_training.get_supabase_client", lambda _: db)
    monkeypatch.setattr("app.ml.cf_interaction_ingest.matrix_factorization_gate_status", lambda *_: {"ready": True})
    monkeypatch.setattr("app.ml.cf_interaction_ingest.load_scored_interactions", lambda *_: _rows("chance", 0))
    monkeypatch.setattr("app.ml.training_consent.load_training_consents", lambda *_: {})
    monkeypatch.setattr("app.ml.training_consent.consent_is_approved", lambda _, name: name == "cf_matrix_factorizer")
    monkeypatch.setattr("app.ml.training_consent.training_is_approved", AsyncMock(return_value=True))

    first = (await automatic_training.reconcile_automatic_models("synthetic-org", MagicMock()))["models"]["cf_matrix_factorizer"]
    assert first["deployed"] is False and first["deployment_reason"] == "not_deployed_not_better_than_what_is_popular", first
    second = (await automatic_training.reconcile_automatic_models("synthetic-org", MagicMock()))["models"]["cf_matrix_factorizer"]
    assert second == {"status": "cooldown"} and len(fitted) == 1
