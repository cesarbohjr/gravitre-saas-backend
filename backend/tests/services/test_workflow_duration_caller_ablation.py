"""Consent ablation at the operations prediction consumer, using synthetic runs."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.ml.feature_extraction import features_to_forecaster_train, features_to_success_train
from app.ml.forecasting import WorkflowForecaster, WorkflowSuccessPredictor
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.services.intelligence_router import IntelligenceRouter
from app.services.predictive_operations_engine import PredictiveOperationsEngine


@pytest.mark.parametrize("name", ["workflow_duration_forecaster", "workflow_success_predictor"])
@pytest.mark.asyncio
async def test_consent_changes_router_evidence_for_observed_runs(name):
    org = "synthetic-duration-org"
    engine = PredictiveOperationsEngine()
    training = [{"step_count": n, "duration_ms": n * 100} for n in range(1, 41)]
    if name == "workflow_success_predictor":
        for row in training:
            row["status"] = "completed" if row["step_count"] <= 20 else "failed"
        features, targets = features_to_success_train(training)
        artifact = WorkflowSuccessPredictor()
    else:
        features, targets = features_to_forecaster_train(training)
        artifact = WorkflowForecaster(target="duration_ms", algorithm="gradient_boosting")
    await artifact.train(features, targets)
    registry = AsyncMock()
    registry.list_models.return_value = [
        SimpleNamespace(name=CATALOG_MODEL_NAMES[name], id="fixture", deployed_version=1)
    ]
    registry.load_model_artifact.return_value = artifact.save()
    runs = [
        {"run_id": key, "duration_ms": duration, "step_count": steps, "graph_features_from_snapshot": True}
        for key, duration, steps in [("short", 1050, 10), ("long", 3050, 30), ("unmeasured", None, 20)]
    ]
    assert name in engine.DOMAIN_PREDICTION_PACKS["operations"]
    with (
        patch.dict(engine.DOMAIN_PREDICTION_PACKS, operations=[name]),
        patch("app.services.predictive_operations_engine.get_predictive_operations_engine", return_value=engine),
        patch("app.ml.training_consent.training_is_approved", new_callable=AsyncMock) as consent,
        patch("app.ml.feature_extraction.collect_workflow_run_features", return_value=runs) as collect,
        patch("app.ml.registry.get_model_registry", return_value=registry),
        patch("app.ml.inference_evidence.record_execution", new_callable=AsyncMock) as record,
    ):
        # Exercise the real prediction method without initializing unrelated network clients.
        router = object.__new__(IntelligenceRouter)
        router.settings = engine.settings
        classification = {"department": "operations"}
        consent.return_value = True
        enabled = await router._get_predictions(org, classification)
        assert enabled["status"] == "available"
        card = enabled["predictions"][name]
        assert card["advisory_only"] and not card["used_fallback"]
        assert card["run_ids"] == ["short", "long"]
        if name == "workflow_success_predictor":
            assert card["predictions"] == ["success", "failure"]
            for label, scores in zip(card["predictions"], card["probabilities"], strict=True):
                assert scores[label] > 0.5
                assert scores["success"] + scores["failure"] == pytest.approx(1)
        else:
            short, long = card["predictions"]
            assert 0 < short < long
        collect.assert_called_once_with(engine.settings, org)
        registry.list_models.assert_awaited_once_with(org_id=org)
        registry.load_model_artifact.assert_awaited_once_with("fixture", 1)
        record.assert_awaited_once()
        collect.reset_mock()
        registry.reset_mock()
        record.reset_mock()

        consent.return_value = False
        disabled = await router._get_predictions(org, classification)
        assert disabled["status"] == "insufficient_data"
        assert disabled["predictions"][name] == {"status": "dormant", "advisory_only": True}
        collect.assert_not_called()
        registry.list_models.assert_not_awaited()
        registry.load_model_artifact.assert_not_awaited()
        record.assert_not_awaited()
