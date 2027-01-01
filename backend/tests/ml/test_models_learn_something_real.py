"""What each trainable model learns when there is nothing to learn, and when there is. Made-up data, no provider, nothing deployed."""
from __future__ import annotations

import pickle
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.ml.base import ModelMetrics
from app.ml.federated_adoption import ALGORITHM
from app.ml.feature_extraction import KNOWN_BEFORE_THE_RUN, extract_features_for_run, features_to_forecaster_train, features_to_success_train
from app.ml.forecasting import WorkflowForecaster, WorkflowSuccessPredictor
from app.ml.intelligence_training import champion_challenger_decision, train_v2_intent_classifier, train_v4_memory_promotion_scorer
from app.ml.learning_to_rank import RetrievalRanker, collect_training_examples
from app.ml.source_reliability import MAX_LEARNED_WEIGHT, MIN_LEARNED_WEIGHT, RELIABILITY_WEIGHT, earlier_reliability
from app.services.user_intelligence import classify_query

START = datetime(2026, 12, 1, tzinfo=timezone.utc)


class _Rows:
    def __init__(self, tables, name=""):
        self.tables, self.name = tables, name

    def table(self, name):
        return _Rows(self.tables, name)

    def __getattr__(self, name):
        if name == "not_":
            return self
        if name == "execute":
            return lambda: SimpleNamespace(data=self.tables.get(self.name, []))
        return lambda *_a, **_k: self


def ratings(seed, helpful):
    dice = random.Random(seed)
    return [{"rerank_score": dice.random(), "rank_position": dice.randint(1, 8), "source_document_id": f"d{d}", "message_id": f"m{d}-{n}",
             "outcome_helpful": dice.random() < helpful(d), "recorded_at": (START + timedelta(days=n, minutes=d)).isoformat()}
            for d in range(24) for n in range(25)]


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", range(3))
async def test_the_ranker_learns_from_ratings_only_when_they_say_something(seed):
    async def learned(helpful):
        ranker = RetrievalRanker()
        metrics = await ranker.train(await collect_training_examples("org", _Rows({"rag_chunk_outcomes": ratings(seed, helpful), "rag_documents": [{"id": f"d{d}"} for d in range(24)]})))
        return ranker.get_learned_weight(), metrics

    by_chance, metrics = await learned(lambda _d: 0.5)
    assert by_chance < RELIABILITY_WEIGHT  # It was the highest weight there is, every time.
    assert metrics.custom_metrics["feature_basis"]
    assert (await learned(lambda d: 0.9 if d % 2 else 0.1))[0] == MAX_LEARNED_WEIGHT


@pytest.mark.asyncio
async def test_a_rating_that_predicts_the_opposite_doesnt_count_for_more():
    dice = random.Random(1)
    rows = [{"rerank_score": 0.5, "rank_position": 1, "source_document_age_days": 0, "source_reliability_score": (r := dice.random()), "outcome_helpful": dice.random() > r}
            for _ in range(400)]
    ranker = RetrievalRanker()
    await ranker.train(rows)
    assert ranker.get_learned_weight() == MIN_LEARNED_WEIGHT


def test_only_ratings_from_before_count():
    rows = [{"source_document_id": "d", "message_id": f"m{n}", "outcome_helpful": True, "recorded_at": f"2026-12-{n + 1:02}"} for n in range(12)]
    rows.append({**rows[0], "outcome_helpful": False})  # The first answer was rated both ways, so it says nothing.
    before = earlier_reliability(rows)
    assert [before("d", "2026-12-01"), before("d", "2026-12-11"), before("d", "2026-12-12"), before("other", "2027")] == [0.5, 0.5, 1.0, 0.5]


def runs(seed, succeeds):
    dice, found = random.Random(seed), []
    for n in range(300):
        size = dice.randint(3, 12)
        ok, at = dice.random() < succeeds(size), START + timedelta(minutes=37 * n)
        steps, now = [], at
        for step in range(size if ok else dice.randint(1, size)):
            end = now + timedelta(milliseconds=dice.randint(900, 1100))
            steps.append({"status": "completed", "started_at": now.isoformat(), "completed_at": end.isoformat(), "step_index": step})
            now = end
        if not ok:
            steps[-1]["status"] = "failed"
        run = {"id": str(n), "status": "completed" if ok else "failed", "created_at": at.isoformat(), "completed_at": now.isoformat()}
        made = extract_features_for_run(run, steps, {"steps": [{"id": str(i), "type": "connector"} for i in range(size)]})
        found.append({**made.to_ml_dict(include_targets=True), "duration_ms": made.duration_ms, "status": made.status, "is_approximated": made.is_approximated})
    return found


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", range(3))
async def test_success_is_predicted_from_what_is_known_before_the_run(seed):
    async def auc(succeeds):
        x, y = features_to_success_train(runs(seed, succeeds))
        assert len(x) == 300 and set(x[0]) == set(KNOWN_BEFORE_THE_RUN)
        metrics = await WorkflowSuccessPredictor().train(x, y)
        assert metrics.custom_metrics["feature_basis"]
        return metrics.auc_roc

    assert await auc(lambda _size: 0.6) < 0.7  # It was 1.0: the failed step was among the features.
    assert await auc(lambda size: 0.95 if size < 7 else 0.05) > 0.85


@pytest.mark.asyncio
async def test_duration_is_forecast_from_what_is_known_before_the_run():
    x, y = features_to_forecaster_train(runs(1, lambda _size: 1))
    metrics = await WorkflowForecaster(target="duration_ms", algorithm="gradient_boosting").train(x, y)
    assert metrics.r2_score > 0.9 and metrics.custom_metrics["feature_basis"]  # Longer workflows take longer.


def test_a_size_guessed_from_the_steps_taken_isnt_learned_from():
    row = runs(1, lambda _size: 1)[0]
    for made in (features_to_success_train, features_to_forecaster_train):
        assert made([row])[0][0]["node_count"] > 0 == made([{**row, "is_approximated": True}])[0][0]["node_count"]


@pytest.mark.parametrize(("challenger", "champion", "deployed"), [
    ({"auc_roc": 0.7}, {"auc_roc": 1.0}, True),  # The perfect score was the answer being given away.
    ({"auc_roc": 0.5}, {"auc_roc": 1.0}, False),
    ({"mae": 900.0, "r2_score": 0.4}, {"mae": 10.0, "r2_score": 0.99}, True),
    ({"mae": 900.0, "r2_score": -0.1}, {"mae": 10.0, "r2_score": 0.99}, False),
    ({"auc_roc": 0.7}, {"auc_roc": 0.8, "custom_metrics": {"feature_basis": "b"}}, False),  # Made the same way: the better one stays.
    ({"auc_roc": 0.51}, {"auc_roc": 0.85, "custom_metrics": {"algorithm": ALGORITHM}}, False),  # Federated ones are scored on separate answers.
    ({"auc_roc": 0.9}, {"auc_roc": 0.85, "custom_metrics": {"algorithm": ALGORITHM}}, True),
    ({"f1_score": 0.84, "accuracy": 0.73}, {"auc_roc": 0.9}, False),  # Every test answer was alike, so it showed nothing.
])
def test_an_honest_score_isnt_held_against_one_that_wasnt(challenger, champion, deployed):
    made = ModelMetrics(**challenger, custom_metrics={"feature_basis": "b"})
    assert champion_challenger_decision(made, champion, has_champion=True)[0] is deployed


def test_a_model_that_was_given_the_answer_cant_come_back():
    made = ModelMetrics(auc_roc=1.0)
    honest = {"auc_roc": 0.7, "custom_metrics": {"feature_basis": "b"}}
    assert champion_challenger_decision(made, honest, has_champion=True)[:2] == (False, "not_deployed_scored_on_features_that_hold_the_answer")
    assert champion_challenger_decision(made, {"auc_roc": 0.7}, has_champion=True)[0]  # Models without this question compare as before.


def test_a_saved_ranker_that_was_given_the_answer_isnt_used():
    ranker, again = RetrievalRanker(), RetrievalRanker()
    ranker.learned_reliability_weight = 0.35
    again.load(ranker.save())
    assert again.get_learned_weight() == 0.35
    old = pickle.loads(ranker.save())
    del old["feature_basis"]
    again.load(pickle.dumps(old))
    assert again.get_learned_weight() is None


@pytest.mark.asyncio
async def test_an_answer_isnt_both_learned_from_and_tested_on():
    rows = [{**row, "message_id": f"m{n // 5}", "source_reliability_score": 0.5} for n, row in enumerate(ratings(1, lambda _d: 0.5))]
    metrics = await RetrievalRanker().train(rows)
    assert metrics.validation_samples % 5 == 0 == metrics.training_samples % 5
    with patch("app.ml.learning_to_rank.train_test_split", side_effect=AssertionError("split by passage")):
        await RetrievalRanker().train(rows)


@pytest.mark.asyncio
async def test_a_ranker_that_cant_be_tested_isnt_made():
    """Three unhelpful answers out of 25, by chance. With none of them in the test part, guessing "helpful" looked like skill."""
    refused = 0
    for seed in range(20):
        dice = random.Random(seed)
        unhelpful = dice.sample(range(25), 3)
        rows = [{"rerank_score": dice.random(), "rank_position": dice.randint(1, 8), "source_document_age_days": dice.random() * 90,
                 "source_reliability_score": dice.random(), "message_id": f"m{m}", "outcome_helpful": m not in unhelpful} for m in range(25) for _ in range(5)]
        try:
            assert (await RetrievalRanker().train(rows)).auc_roc is not None
        except ValueError:
            refused += 1
    assert 0 < refused < 20


QUESTIONS = [f"{words} {n}" for n in range(20) for words in ("show workflow run status", "revenue report for", "is hubspot connected", "how do I invite someone", "hello there")]


@pytest.mark.asyncio
async def test_the_intent_model_isnt_trained_to_copy_the_word_rule():
    async def train(labelled):
        kept = AsyncMock(return_value={"model_id": "m", "deployed": False, "reason": "kept"})
        with (patch("app.ml.intelligence_training.collect_query_corpus", AsyncMock(return_value=[{"query_text": q, "query_category": c} for q, c in labelled])),
              patch("app.ml.intelligence_training.register_trained_artifact_detailed", kept)):
            result = await train_v2_intent_classifier("org", settings=SimpleNamespace(), client=object())
        return result["trained"], result.get("reason"), kept.await_count

    assert len({classify_query(q) for q in QUESTIONS}) > 2
    assert await train([(q, classify_query(q)) for q in QUESTIONS]) == (False, "labels_only_repeat_the_rule", 0)
    long = "x" * 2000  # Kept short, filed by its full text.
    assert await train([(q, classify_query(q)) for q in QUESTIONS] + [(long, "analytics")] * 30) == (False, "labels_only_repeat_the_rule", 0)
    assert await train([(q, "analytics" if q.startswith("hello") else classify_query(q)) for q in QUESTIONS]) == (True, None, 1)


@pytest.mark.asyncio
async def test_what_fixed_limits_promoted_isnt_someones_opinion():
    """A term the limits promoted ends as "written", like one a person approved. Only the record says who decided."""
    def rows(prefix, status, n):
        return [{"id": f"{prefix}{i}", "status": status, "candidate_type": "glossary", "memory_category": "fact", "frequency": 25, "department_count": 3} for i in range(n)]

    tables = {"memory_promotion_candidates": rows("person", "written", 10) + rows("limits", "written", 30) + rows("no", "rejected", 10),
              "agent_memory_promotion_audit": [{"candidate_id": f"person{i}"} for i in range(10)]}
    kept = AsyncMock(return_value={"model_id": "m", "deployed": False, "reason": "kept"})
    with patch("app.ml.intelligence_training.register_trained_artifact_detailed", kept):
        made = await train_v4_memory_promotion_scorer("org", settings=SimpleNamespace(), client=_Rows(tables))
        assert made["resolved_candidates"] == 20
        tables["agent_memory_promotion_audit"] = []
        assert await train_v4_memory_promotion_scorer("org", settings=SimpleNamespace(), client=_Rows(tables)) == {
            "trained": False, "reason": "insufficient_data", "resolved_candidates": 10, "required": 15}
