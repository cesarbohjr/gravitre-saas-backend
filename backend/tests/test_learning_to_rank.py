from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ml.learning_to_rank import RetrievalRanker
from app.ml.source_reliability import (
    RELIABILITY_WEIGHT,
    apply_reliability_adjustment,
    clip_reliability_weight,
)


def _training_examples(count: int, *, helpful: bool = True) -> list[dict]:
    rows = []
    for idx in range(count):
        rows.append(
            {
                "rerank_score": 0.5 + (idx % 5) * 0.05,
                "source_reliability_score": 0.4 + (idx % 3) * 0.1,
                "rank_position": float((idx % 8) + 1),
                "source_document_age_days": float(idx % 30),
                "outcome_helpful": helpful if idx % 4 else not helpful,
            }
        )
    return rows


@pytest.mark.asyncio
async def test_falls_back_to_fixed_weight_below_min_examples():
    with patch(
        "app.ml.learning_to_rank.get_model_registry",
        side_effect=RuntimeError("no registry"),
    ):
        from app.ml.learning_to_rank import get_weight_for_org

        weight = await get_weight_for_org("org-1", MagicMock(), MagicMock())
    assert weight == RELIABILITY_WEIGHT


@pytest.mark.asyncio
async def test_trains_on_real_outcome_features():
    ranker = RetrievalRanker()
    examples = _training_examples(120)
    metrics = await ranker.train(examples)
    assert metrics.training_samples == 96
    assert metrics.validation_samples == 24
    assert ranker.get_learned_weight() is not None


def test_learned_weight_is_bounded():
    assert clip_reliability_weight(0.001) == pytest.approx(0.05)
    assert clip_reliability_weight(9.9) == pytest.approx(0.35)
    assert clip_reliability_weight(0.2) == pytest.approx(0.2)


def test_learned_weight_uses_same_additive_mechanism_as_v5():
    rows = [
        {"id": "a", "document_id": "doc-1", "score": 0.8},
        {"id": "b", "document_id": "doc-2", "score": 0.7},
    ]
    reliability = {"doc-1": 1.0, "doc-2": 0.0, "doc-3": 0.5}
    learned_weight = 0.22
    adjusted = apply_reliability_adjustment(rows, reliability, learned_weight)
    by_id = {row["id"]: row for row in adjusted}
    assert by_id["a"]["final_score"] == pytest.approx(0.8 + learned_weight * 1.0)
    assert by_id["b"]["final_score"] == pytest.approx(0.7 + learned_weight * 0.0)


@pytest.mark.asyncio
async def test_predict_weight_adjustment_returns_bounded_learned_weight():
    ranker = RetrievalRanker()
    ranker.learned_reliability_weight = 0.29
    weight = await ranker.predict_weight_adjustment({})
    assert weight == pytest.approx(0.29)


@pytest.mark.asyncio
async def test_get_weight_for_org_uses_deployed_ranker():
    ranker = RetrievalRanker()
    ranker.learned_reliability_weight = 0.21
    artifact = ranker.save()
    deployed = MagicMock(id="model-1", deployed_version=2)
    deployed.name = "company-retrieval-ranker"

    registry = MagicMock()
    registry.list_models = AsyncMock(return_value=[deployed])
    registry.version_artifact_url = AsyncMock(return_value="legacy-url")
    registry._validate_artifact_url.return_value = None
    registry._download_artifact = AsyncMock(return_value=artifact)

    with patch("app.ml.learning_to_rank.get_model_registry", return_value=registry), patch(
        "app.ml.training_consent.training_is_approved", AsyncMock(return_value=True)
    ):
        from app.ml.learning_to_rank import get_weight_for_org

        weight = await get_weight_for_org("org-1", MagicMock(), MagicMock())
    assert weight == pytest.approx(0.21)


@pytest.mark.asyncio
async def test_training_features_distinguish_observed_zero_from_missing_reliability():
    from app.ml.learning_to_rank import collect_training_examples
    from types import SimpleNamespace

    db = MagicMock()
    outcomes, documents = MagicMock(), MagicMock()
    db.table.side_effect = [outcomes, documents]  # The ratings are read once: what each answer is judged by comes from the earlier ones.
    outcome_rows = [
        {"source_document_id": doc, "rerank_score": 0.7, "rank_position": 1,
         "outcome_helpful": True, "recorded_at": "2026-10-01T00:00:00+00:00"}
        for doc in ("known-zero", "unknown", "known-positive")
    ]
    documents.select.return_value.eq.return_value.eq.return_value.is_.return_value.in_.return_value.execute.return_value = (
        SimpleNamespace(data=[{"id": doc, "updated_at": None} for doc in ("known-zero", "unknown", "known-positive")])
    )
    feedback_rows = [
        {"source_document_id": doc, "message_id": f"{doc}-{i}", "outcome_helpful": helpful,
         "recorded_at": "2026-09-01T00:00:00+00:00"}
        for doc, helpful in (("known-zero", False), ("known-positive", True)) for i in range(10)
    ]
    outcomes.select.return_value.eq.return_value.not_.is_.return_value.order.return_value.limit.return_value.execute.return_value = (
        SimpleNamespace(data=outcome_rows + feedback_rows)
    )

    rows = await collect_training_examples("org-1", db)
    assert [row["source_reliability_score"] for row in rows[:3]] == [0.0, 0.5, 1.0]
    outcomes.select.return_value.eq.assert_called_once_with("org_id", "org-1")
    documents.select.return_value.eq.assert_called_once_with("org_id", "org-1")


@pytest.mark.asyncio
async def test_local_weight_identity_replacement_rollback_and_federated_permission(monkeypatch):
    import hashlib
    from types import SimpleNamespace
    from uuid import uuid4

    from app.ml.learning_to_rank import RETRIEVAL_RANKER_MODEL_NAME, get_weight_for_org
    from app.ml.registry import ModelRegistry

    org = str(uuid4())
    registry = ModelRegistry()
    registry._settings = SimpleNamespace(blob_read_write_token="vercel_blob_rw_fixture_test")
    deployed = SimpleNamespace(id="local", name=RETRIEVAL_RANKER_MODEL_NAME, deployed_version=1)
    registry.list_models = AsyncMock(return_value=[deployed])
    monkeypatch.setattr("app.ml.learning_to_rank.get_model_registry", lambda: registry)
    consent = AsyncMock(return_value=True)
    monkeypatch.setattr("app.ml.training_consent.training_is_approved", consent)
    permission = AsyncMock(return_value=True)
    monkeypatch.setattr("app.ml.federated_adoption.artifact_permission", permission)

    def artifact(weight, federation=None):
        ranker = RetrievalRanker()
        ranker.learned_reliability_weight = weight
        ranker.federation = federation
        data = ranker.save()
        digest = hashlib.sha256(data).hexdigest()
        return f"https://fixture.private.blob.vercel-storage.com/models/local/v1/{digest}.pkl", data

    first, updated, federated = artifact(0.2), artifact(0.3), artifact(0.25, {"round": "fixture"})
    registry.version_artifact_url = AsyncMock(return_value=first[0])
    registry._download_artifact = AsyncMock(side_effect=lambda url, **kw: dict([first, updated, federated])[url])

    async def weight(tenant=org):
        return await get_weight_for_org(tenant, registry.settings, None)

    assert await weight() == 0.2
    registry.version_artifact_url.return_value = updated[0]
    assert await weight() == 0.3
    registry.version_artifact_url.return_value = first[0]
    assert await weight() == 0.2
    assert registry._download_artifact.await_count == 2
    assert await weight(str(uuid4())) == 0.2
    assert registry._download_artifact.await_count == 3
    registry.version_artifact_url.return_value = federated[0]
    assert await weight() == 0.25
    permission.return_value = False
    assert await weight() == RELIABILITY_WEIGHT
    assert registry._download_artifact.await_count == 5
    registry.list_models.return_value = []
    assert await weight() == RELIABILITY_WEIGHT
    assert consent.await_count == registry.list_models.await_count == 7
