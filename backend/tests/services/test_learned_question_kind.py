"""What a workspace taught the question classifier, followed to what Chat is given to answer with.

Each question is asked twice, with the learned model and without it, and the two are compared by whether the workspace's ranked
signals were looked up for the questions that are about figures, and left out for the others. The model is made here from synthetic
questions. No language model is called, and nothing here turns learning on."""
from __future__ import annotations

import random
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ml.classifiers import IntentClassifier
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.services.task_classifier import TaskClassifier
from app.services.unified_turn_knowledge_context import build_unified_turn_knowledge_context

ORG = "synthetic-kinds-org"
SETTINGS = SimpleNamespace(internet_research_enabled=False, evidence_sufficiency_loop_enabled=False, evidence_contradiction_check_enabled=False,
                           tavily_api_key="", gemini_api_key="", web_research_provider="tavily", google_genai_use_vertexai=False, google_cloud_project="")
PLACES = [f"bay{n}" for n in range(60)]
# This workspace calls its weekly figures "the tally". The word rule knows neither word, and files both kinds as general.
FIGURES, OTHER = "give me the friday tally for {}", "give me the evening rota for {}"


def _asked(places: list[str]) -> list[tuple[str, str]]:
    return [(FIGURES.format(p), "analytics") for p in places] + [(OTHER.format(p), "general") for p in places]


async def _model(pairs: list[tuple[str, str]]) -> bytes:
    model = IntentClassifier(hyperparameters={"n_estimators": 30})
    await model.train_from_text([text for text, _ in pairs], [label for _, label in pairs])
    return model.save()


async def _looked_up(question: str, model: bytes | None, *, approved: bool = True) -> tuple[bool, dict]:
    """Whether the ranked signals were read for this question, and how it was classified."""
    registry = AsyncMock()
    registry.list_models.return_value = [SimpleNamespace(name=CATALOG_MODEL_NAMES["intent_classifier"], id="fixture", deployed_version=1)] if model else []
    registry.load_model_artifact.return_value = model
    scorer = MagicMock()
    scorer.score_all_departments.return_value = {}
    scorer.render_priority_context.return_value = "Ranked signals"
    rag = MagicMock()
    rag.retrieve_context = AsyncMock(return_value={"results": [], "chunks": []})
    with (
        patch("app.ml.registry.get_model_registry", return_value=registry),
        patch("app.ml.training_consent.training_is_approved", AsyncMock(return_value=approved)),
        patch("app.services.department_signal_scoring_service.get_department_signal_scoring_service", return_value=scorer),
        patch("app.services.rag_service.get_rag_service", return_value=rag),
    ):
        kind = await TaskClassifier(SETTINGS).classify(ORG, question)
        await build_unified_turn_knowledge_context(org_id=ORG, query=question, client=MagicMock(), settings=SETTINGS, classification=kind)
    return scorer.score_all_departments.called or scorer.score_department.called, kind


async def _right(pairs: list[tuple[str, str]], model: bytes | None, **how) -> float:
    return sum([(await _looked_up(text, model, **how))[0] == (label == "analytics") for text, label in pairs]) / len(pairs)


@pytest.mark.asyncio
async def test_what_was_learned_changes_what_is_looked_up_for_questions_it_has_not_seen():
    learned, unseen = await _model(_asked(PLACES[:40])), _asked(PLACES[40:])
    without, having = await _right(unseen, None), await _right(unseen, learned)
    assert without == 0.5  # The rule never looks them up: right only for the half that isn't about figures.
    assert having == 1.0
    assert await _right(unseen, learned, approved=False) == without  # Permission withdrawn: as if nothing had been learned.


@pytest.mark.asyncio
async def test_learned_from_chance_it_is_no_better_than_the_rule():
    """Over many draws: unseen questions of one kind look alike to the model, so a single draw can be all right or all wrong."""
    texts, unseen, right = [text for text, _ in _asked(PLACES[:40])], _asked(PLACES[40:41]), []
    for draw in range(20):
        chance = random.Random(draw)
        right.append(await _right(unseen, await _model([(text, chance.choice(["analytics", "general"])) for text in texts])))
    assert 0.3 <= sum(right) / len(right) <= 0.7, right


@pytest.mark.asyncio
async def test_a_question_unlike_any_it_learned_from_is_left_to_the_rule():
    learned = await _model(_asked(PLACES[:40]))
    looked, kind = await _looked_up("where do visitors sign in on weekends", learned)
    assert not looked and kind["classification_source"] == "rule_based_classify_query"


@pytest.mark.asyncio
async def test_it_cannot_turn_an_action_into_something_that_needs_no_approval():
    asked = "run the workflow for the friday tally"
    learned = await _model([(asked, "general")] * 20 + _asked(PLACES[:20]))
    _, kind = await _looked_up(asked, learned)
    assert kind["classification_source"] != "rule_based_classify_query"  # The model was sure, and said "general".
    assert kind["requires_action"] and kind["requires_approval"] and kind["intent"] == "workflow_execution"
