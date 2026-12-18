"""Matched synthetic request at the classification boundary used by IntelligenceRouter."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.ml.classifiers import IntentClassifier
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.services.task_classifier import TaskClassifier


@pytest.mark.asyncio
async def test_intent_classifier_consent_changes_downstream_route_flags():
    org = "synthetic-intent-org"
    request = "violet quartz"
    artifact = IntentClassifier(hyperparameters={"n_estimators": 8})
    await artifact.train_from_text(
        [f"{color} sample {i}" for color in ("violet quartz", "amber sun") for i in range(10)],
        ["analytics"] * 10 + ["general"] * 10,
    )
    model = SimpleNamespace(name=CATALOG_MODEL_NAMES["intent_classifier"], id="fixture", deployed_version=1)
    registry = AsyncMock()
    registry.list_models.return_value = [model]
    registry.load_model_artifact.return_value = artifact.save()
    caller = TaskClassifier()
    with patch("app.ml.registry.get_model_registry", return_value=registry), patch(
        "app.ml.training_consent.training_is_approved", new_callable=AsyncMock
    ) as consent:
        consent.return_value = True
        enabled = await caller.classify(org, request)
        consent.assert_awaited_once_with(org, "intent_classifier", caller.settings)
        registry.list_models.assert_awaited_once_with(org_id=org)
        registry.load_model_artifact.assert_awaited_once_with("fixture", 1)
        registry.reset_mock()
        consent.return_value = False
        disabled = await caller.classify(org, request)
        registry.list_models.assert_not_awaited()
        registry.load_model_artifact.assert_not_awaited()
    assert enabled["live_inference_path"] == "loaded_model_artifact"
    assert enabled["intent"] == "data_analysis"
    assert enabled["requires_prediction"] and enabled["requires_causal"]
    assert disabled["live_inference_path"] == "heuristic"
    assert not disabled["artifact_loaded"]
    assert not disabled["requires_prediction"] and not disabled["requires_causal"]
    assert not enabled["requires_action"] and not disabled["requires_action"]
