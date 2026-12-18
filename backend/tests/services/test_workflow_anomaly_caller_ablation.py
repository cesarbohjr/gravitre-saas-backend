"""Paired synthetic workflow at the production prediction and alert boundaries."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.ml.anomaly import AnomalyDetector
from app.ml.feature_extraction import features_to_anomaly_input
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.services.predictive_operations_engine import PredictiveOperationsEngine


@pytest.mark.asyncio
async def test_same_workflow_with_detector_consent_enabled_and_disabled():
    org = "synthetic-anomaly-org"
    model = "workflow_anomaly_detector"
    engine = PredictiveOperationsEngine()
    corpus = [{"duration_ms": 100 + i, "step_count": 3, "retry_count": 0, "error_count": 0}
              for i in range(40)]
    workflow = dict(corpus[0], duration_ms=90000, run_id="synthetic-run",
                    graph_features_from_snapshot=True)
    artifact = AnomalyDetector()
    await artifact.train(features_to_anomaly_input(corpus))
    registry = AsyncMock()
    registry.list_models.return_value = [
        SimpleNamespace(name=CATALOG_MODEL_NAMES[model], id="fixture", deployed_version=1)
    ]
    registry.load_model_artifact.return_value = artifact.save()
    assert model in engine.DOMAIN_PREDICTION_PACKS["operations"]
    # Isolate this pack member so siblings cannot supply an alert in either arm.
    with (
        patch.dict(engine.DOMAIN_PREDICTION_PACKS, operations=[model]),
        patch("app.ml.training_consent.training_is_approved", new_callable=AsyncMock) as consent,
        patch("app.ml.feature_extraction.collect_workflow_run_features", return_value=[workflow]) as collect,
        patch("app.ml.registry.get_model_registry", return_value=registry),
        patch("app.ml.inference_evidence.record_execution", new_callable=AsyncMock) as record,
    ):
        for enabled in (True, False):
            consent.return_value = enabled
            result = await engine.run_domain_predictions(org, "operations")
            card = result["predictions"][model]
            assert card["advisory_only"] is True
            if enabled:
                collect.assert_called_once_with(engine.settings, org)
                registry.list_models.assert_awaited_once_with(org_id=org)
                registry.load_model_artifact.assert_awaited_once_with("fixture", 1)
                record.assert_awaited_once()
                assert card["status"] == "ok" and card["used_fallback"] is False
                assert card["run_ids"] == [workflow["run_id"]]
                assert card["predictions"] == [True]
                assert "risk_score" not in card
            else:
                collect.assert_not_called()
                registry.list_models.assert_not_awaited()
                registry.load_model_artifact.assert_not_awaited()
                record.assert_not_awaited()
                assert card["status"] == "dormant"
                assert card["reason"] == "training_permission_inactive"
                assert "predictions" not in card
            alerts = await engine.generate_early_warning_alerts(
                org, domains=["operations"], precomputed={"operations": result}, persist_suggestions=False
            )
            assert alerts == []
            collect.reset_mock()
            registry.reset_mock()
            record.reset_mock()


@pytest.mark.asyncio
async def test_held_out_terminal_labels_are_independent_of_anomaly_flags():
    # Fixed synthetic terminal records. Each feature profile has both outcomes:
    # an unusual duration can finish successfully and an ordinary run can fail.
    held_out = [
        ("ordinary-completed", 120, "completed"),
        ("ordinary-failed", 120, "failed"),
        ("slow-completed", 90000, "completed"),
        ("slow-failed", 90000, "failed"),
    ]
    training = [{"duration_ms": 100 + i, "step_count": 3} for i in range(40)]
    detector = AnomalyDetector()
    await detector.train(features_to_anomaly_input(training))
    rows = [{"run_id": run, "duration_ms": duration, "step_count": 3, "status": status}
            for run, duration, status in held_out]
    features = features_to_anomaly_input(rows)
    assert all(set(row) == {"duration_ms", "error_count", "retry_count", "step_count"} for row in features)
    flags, scores = await detector.predict(features, return_probabilities=True)
    assert list(map(bool, flags)) == [False, False, True, True]
    assert len(scores) == len(rows)
    labels = [row["status"] == "failed" for row in rows]
    assert list(zip(labels, map(bool, flags))) == [
        (False, False), (True, False), (False, True), (True, True)
    ]


@pytest.mark.asyncio
async def test_alert_boundary_requires_explicit_risk_even_for_a_flagged_run():
    engine = PredictiveOperationsEngine()
    advisory = {"status": "ok", "predictions": [True], "probabilities": [{"anomaly_score": 1.0}]}
    async def alerts(card):
        pack = {"predictions": {"workflow_anomaly_detector": card}}
        return await engine.generate_early_warning_alerts(
            "synthetic-anomaly-org", domains=["operations"],
            precomputed={"operations": pack}, persist_suggestions=False,
        )

    assert await alerts(advisory) == []
    assert await alerts(dict(advisory, risk_score=0.64)) == []
    # Consumer positive control only. No product adapter supplies this field.
    at_threshold = await alerts(dict(advisory, risk_score=0.65))
    assert len(at_threshold) == 1
    assert at_threshold[0]["route"] == "optimization_suggestions"
    assert at_threshold[0]["advisory_only"] is True
