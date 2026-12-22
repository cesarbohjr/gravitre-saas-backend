"""NEXUS-LEARN-001. Probe the signed question router without any outcome cohort."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app.ml import bound_training_data, intelligence_training, model_catalog, registry, training_consent
from app.ml.classifiers import IntentClassifier
from app.services.clarification_engine import ClarificationEngine
from app.services.task_classifier import TaskClassifier
from app.services.user_intelligence import classify_query
from qualify_nexus_intent_capacity import (
    ADMIN, ASK, INTENT, ORG, ROOT, get_settings, headers, offline_router, policy, signed as signed,
)

WEAK = "How many support tickets are expected in June?"
STRONG = "How many support tickets are expected on Friday?"


def test_signed_intent_abstention(signed, monkeypatch):
    http, client = signed
    for module in (registry, model_catalog, training_consent, bound_training_data):
        monkeypatch.setattr(module, "get_supabase_client", lambda _: client)
    db = client.db
    db.execute("INSERT INTO organizations VALUES (%s,%s)", (ORG, policy(capacity="revoked")))
    assert asyncio.run(training_consent.training_is_approved(ORG, INTENT, get_settings()))
    # Repeated, conflicting synthetic labels for one utterance, unanimous labels
    # for the control. Only routing is tested, never accuracy or generalization.
    classifier = IntentClassifier(hyperparameters={"n_estimators": 8, "bootstrap": False, "max_features": None})
    asyncio.run(classifier.train_from_text(
        [WEAK] * 600 + [STRONG] * 400 + [WEAK] * 450 + ["Where is the office?"] * 550,
        ["analytics"] * 1000 + ["general"] * 1000,
    ))
    artifact = classifier.save()
    db.execute("INSERT INTO trained_models(id,org_id,name,model_type,base_model) VALUES (%s,%s,%s,%s,%s)",
               (INTENT, ORG, intelligence_training.CATALOG_MODEL_NAMES[INTENT], classifier.model_type.value, INTENT))
    db.execute("INSERT INTO model_versions VALUES (%s,1,%s)", (INTENT, "fixture/" + INTENT))
    router = offline_router(monkeypatch)
    deliveries = AsyncMock(return_value=artifact)
    monkeypatch.setattr(registry.get_model_registry(), "_download_artifact", deliveries)
    predictions = []
    original = IntentClassifier.predict_text

    async def observe(model, *args, **kwargs):
        labels, probs = await original(model, *args, **kwargs)
        predictions.append((labels[0], probs[0][labels[0]]))
        return labels, probs

    monkeypatch.setattr(IntentClassifier, "predict_text", observe)
    prediction = AsyncMock(wraps=router._get_predictions)
    monkeypatch.setattr(router, "_get_predictions", prediction)
    rows = {}
    for arm in ("missing", "strong", "weak", "revoked"):
        db.execute("UPDATE trained_models SET deployed_version=%s WHERE id=%s AND org_id=%s",
                   (None if arm == "missing" else 1, INTENT, ORG))
        db.execute("UPDATE organizations SET settings=%s WHERE id=%s",
                   (policy("revoked" if arm == "revoked" else "approved", "revoked"), ORG))
        allowed = asyncio.run(training_consent.training_is_approved(ORG, INTENT, get_settings()))
        assert allowed == (arm != "revoked")
        question = STRONG if arm == "strong" else WEAK
        assert classify_query(question) == "general"
        predictions.clear()
        deliveries.reset_mock()
        prediction.reset_mock()
        response = http.post(ASK, json={"question": question}, headers=headers())
        assert response.status_code == 200
        data = response.json()
        assert router._context_assembler.assemble.await_args.args[:3] == (ORG, ADMIN, question)
        assert data["advisory_only"] and not data["actions_taken"] and not data["actions_pending_approval"]
        c = data["classification"]
        loaded = arm in ("weak", "strong")
        assert c["artifact_loaded"] is loaded
        assert deliveries.await_count == len(predictions) == int(loaded)
        if loaded:
            deliveries.assert_awaited_once_with("fixture/" + INTENT, model_id=INTENT, version=1)
            [(label, score)] = predictions
            assert label == "analytics"
            assert (score >= ClarificationEngine.CLARIFICATION_THRESHOLD) == (arm == "strong")
        rows[arm] = dict(allowed=allowed, model=predictions[:], pack_calls=prediction.await_count,
                         **{k: c[k] for k in ("artifact_loaded", "query_category", "intent",
                            "classification_source", "confidence_is_estimate", "classification_confidence",
                            "live_inference_path", "requires_action", "requires_prediction", "requires_causal")})
    with (ROOT / "intent.json").open("x") as output:
        json.dump(rows, output, sort_keys=True, indent=2)
    for arm, row in rows.items():
        use_model = arm == "strong"
        assert row["intent"] == ("data_analysis" if use_model else "question_answering"), (
            arm, row["model"], row["classification_source"], row["pack_calls"]
        )
        assert row["query_category"] == ("analytics" if use_model else "general")
        assert row["classification_source"] == ("loaded_model_artifact" if use_model else "rule_based_classify_query")
        assert row["live_inference_path"] == ("loaded_model_artifact" if use_model else "heuristic")
        assert row["confidence_is_estimate"] is not use_model
        assert row["classification_confidence"] == (row["model"][0][1] if use_model else 0.55)
        assert row["requires_prediction"] is row["requires_causal"] is use_model
        assert row["pack_calls"] == int(use_model)
        assert not row["requires_action"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["below", "equal", "unscored", "foreign_label", "invalid"])
async def test_intent_score_boundary(monkeypatch, case):
    threshold = ClarificationEngine.CLARIFICATION_THRESHOLD
    probabilities = {
        "below": [{"analytics": threshold - 0.001}],
        "equal": [{"analytics": threshold}],
        "unscored": None,
        "foreign_label": [{"general": 1.0}],
        "invalid": [{"analytics": float("inf")}],
    }
    model = IntentClassifier()
    model.vectorizer = model.model = object()
    model.predict_text = AsyncMock(return_value=(["analytics"], probabilities[case]))
    monkeypatch.setattr(model_catalog, "load_org_trained_catalog_model", AsyncMock(return_value=model))
    c = await TaskClassifier().classify(ORG, WEAK)
    assert c["artifact_loaded"] and not c["requires_action"]
    assert c["requires_prediction"] == (case == "equal")
    assert c["confidence_is_estimate"] == (case != "equal")
