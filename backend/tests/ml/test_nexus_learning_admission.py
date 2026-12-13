"""NEXUS-DG-001: offline learning admission through the existing gate (#638, 7646902332).

Test-only and offline. Drives the real ``train_catalog_model`` ->
``train_agentic_planning`` -> ``AgentPlanningModel.train`` ->
``register_trained_artifact_detailed`` -> ``champion_challenger_decision`` chain
for the outcome-trained decision ranker. Only the data sources (the verified
ledger read and the legacy ``_measured_revenue`` read) and the model registry are
scripted, on a synthetic cohort. No customer data, approval, provider or
production learning.

The owner enabled verified-only admission (#638). Unbound measured outcomes are
never read, and disabling admission pauses outcome training instead of falling
back to them (coordinator review 7666070847).
Promotion follows the owner's decision: consent governs, no separate approval. Synthetic input proves nothing about lift.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace


from app.config import Settings
from app.ml import advanced_training, intelligence_training, verified_outcome_admission

ORG = "00000000-0000-4000-8000-0000000000d1"


IDENTITY = {"metric_key": "won_revenue", "unit": "currency", "currency": "USD",
            "entity_type": "deal", "record_type": "opportunity"}


def _cohort(n: int = 120) -> list[dict]:
    """Chronological synthetic outcomes with both classes on each side of the split and a real signal."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(n):
        good = i % 3 != 0
        action = "follow_up" if good else "discount"
        before = 1000.0
        after = before + (50.0 if (good if i % 10 else not good) else -50.0)
        rows.append({"action_type": action, "before": before, "after": after,
                     "measured": start + timedelta(days=i), "verified_success": after > before,
                     "receipt_id": f"rcpt-{i}", "actioned_outcome_id": f"act-{i}", "metric_identity": IDENTITY,
                     "metric_value_before": before, "metric_value_after": after,
                     "measured_at": (start + timedelta(days=i)).isoformat()})
    return rows


class _Registry:
    def __init__(self):
        self.added, self.deployed = [], []

    async def list_models(self, **_k):
        return []

    async def create_model(self, **k):
        return SimpleNamespace(id="m-1", **{key: v for key, v in k.items() if key != "id"})

    async def add_version(self, *, model_id, artifact_data, metrics):
        self.added.append(metrics)
        return SimpleNamespace(version=1)

    async def get_version_metrics(self, *_a):
        return None

    async def deploy_version(self, model_id, version):
        self.deployed.append((model_id, version))
        return True


def _run(monkeypatch, *, consent: bool, rows: list[dict], verified: list[dict] | None = None,
         flag: bool = True):
    """``rows`` are unbound measured outcomes (legacy source); ``verified`` are admitted ones."""
    reads, registry = [], _Registry()
    settings = Settings(nexus_verified_outcome_admission=flag)

    async def approved(org_id, model_name, settings):
        return consent

    def measured(org_id, settings):
        reads.append(org_id)
        return rows

    monkeypatch.setattr("app.ml.training_consent.training_is_approved", approved)
    monkeypatch.setattr(advanced_training, "_measured_revenue", measured)
    monkeypatch.setattr(advanced_training, "get_settings", lambda: settings)
    monkeypatch.setattr(intelligence_training, "get_settings", lambda: settings)
    monkeypatch.setattr(verified_outcome_admission, "read_verified_decision_outcomes",
                        lambda *_a: list(verified or []))
    monkeypatch.setattr(intelligence_training, "get_model_registry", lambda: registry)
    result = asyncio.run(intelligence_training.train_catalog_model(ORG, "agentic_planning"))
    return result, reads, registry


def test_missing_consent_is_refused_before_any_data_is_read(monkeypatch):
    result, reads, registry = _run(monkeypatch, consent=False, rows=_cohort())
    assert result["trained"] is False and result["reason"] == "training_consent_required"
    assert reads == [] and registry.added == [] and registry.deployed == []


def test_too_few_verified_outcomes_are_refused(monkeypatch):
    result, _, registry = _run(monkeypatch, consent=True, rows=[], verified=_cohort(60))
    assert result["trained"] is False and result["reason"] == "insufficient_verified_decision_outcomes"
    assert registry.added == []


def test_a_single_outcome_class_in_the_temporal_holdout_is_refused(monkeypatch):
    rows = _cohort()
    for row in rows[96:]:
        row["verified_success"] = True
    result, _, registry = _run(monkeypatch, consent=True, rows=[], verified=rows)
    assert result["trained"] is False and result["reason"] == "validation_gate"
    assert "temporal holdout" in result["detail"] and registry.added == []


def test_verified_outcomes_train_and_the_first_version_deploys(monkeypatch):
    """A first passing version goes live.

    Automatic deployment after consent and a held-out pass is the owner-approved
    promotion rule (#638): the org's consent is the governance control, with no
    separate promotion approval.
    """
    result, reads, registry = _run(monkeypatch, consent=True, rows=_cohort(), verified=_cohort())
    assert len(registry.added) == 1 and reads == []
    assert registry.deployed == [("m-1", 1)] and result["deployed"] is True


def test_disabling_admission_pauses_instead_of_falling_back(monkeypatch):
    result, reads, registry = _run(monkeypatch, consent=True, rows=_cohort(), verified=_cohort(), flag=False)
    assert result["trained"] is False and result["reason"] == "verified_outcome_admission_paused"
    assert reads == [] and registry.added == [] and registry.deployed == []


def test_outcomes_not_bound_to_a_verified_receipt_are_refused(monkeypatch):
    """Default configuration: plentiful unbound measured rows are never read or admitted."""
    result, reads, registry = _run(monkeypatch, consent=True, rows=_cohort())
    assert result["trained"] is False and result["reason"] == "insufficient_verified_decision_outcomes"
    assert reads == [] and registry.added == [] and registry.deployed == []
