"""NEXUS-DG-001: bounded outcome models learn only from verified, receipt-bound outcomes.

Offline. The admission rule is pure; the training path is driven through the
real ``train_catalog_model`` chain with only the ledger read and model registry
scripted. ``nexus_verified_outcome_admission`` defaults to off, so the existing
behaviour (and its strict xfail in test_nexus_learning_admission) is unchanged.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.ml import advanced_training, intelligence_training, verified_outcome_admission as voa

ORG = "00000000-0000-4000-8000-0000000000d1"
OTHER = "00000000-0000-4000-8000-0000000000d2"
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _pair(i: int, *, org: str = ORG, state: str = "VERIFIED SUCCESS", receipt: str | None = None,
          verified_receipt: str | None = None, action: str = "follow_up", unit: str = "currency",
          sor: bool = True, run: str | None = None, before=1000.0, after=1100.0, measured: str | None = None):
    rid = receipt or f"rcpt-{i}"
    actioned = {"id": f"act-{i}", "org_id": org, "outcome_event": "play_business_result",
                "workflow_run_id": run or f"run-{i}",
                "metadata": {"verification_state": "ACTIONED",
                             "governed_receipt": {"receiptId": rid, "action": action}}}
    verified = {"id": f"ver-{i}", "org_id": org, "outcome_event": "play_business_result",
                "workflow_run_id": run or f"run-{i}", "before_value": before, "after_value": after,
                "measured_at": measured or (START + timedelta(days=i)).isoformat(),
                "metadata": {"verification_state": state, "source_of_record_verified": sor,
                             "verification_method": "crm_source_of_record", "unit": unit,
                             "verified_from_actioned_outcome_id": f"act-{i}", "claim_key": f"claim-{i}",
                             "governed_receipt": {"receiptId": verified_receipt or rid, "action": action}}}
    return verified, actioned


def _admit(*pairs):
    return voa.admit_verified_decision_outcomes(ORG, [p[0] for p in pairs], [p[1] for p in pairs])


def test_receipt_bound_verified_outcome_is_admitted():
    (row,) = _admit(_pair(1))
    assert row == {"action_type": "follow_up", "before": 1000.0, "after": 1100.0,
                   "measured": START + timedelta(days=1), "verified_success": True,
                   "receipt_id": "rcpt-1", "actioned_outcome_id": "act-1"}


def test_verified_failure_is_admitted_as_negative_label():
    (row,) = _admit(_pair(1, state="VERIFIED FAILURE", after=900.0))
    assert row["verified_success"] is False


@pytest.mark.parametrize("kwargs", [
    {"state": "INCONCLUSIVE"}, {"state": "ACTIONED"}, {"sor": False}, {"unit": "count"},
    {"verified_receipt": "forged"}, {"before": "nan"}, {"after": None},
    {"measured": "2026-01-01T00:00:00"},  # naive timestamp
], ids=["inconclusive", "actioned", "not_source_of_record", "non_monetary", "receipt_mismatch",
        "nan_before", "missing_after", "naive_time"])
def test_unqualified_outcomes_are_refused(kwargs):
    assert _admit(_pair(1, **kwargs)) == []


def test_unbound_verified_row_without_actioned_source_is_refused():
    verified, _ = _pair(1)
    assert voa.admit_verified_decision_outcomes(ORG, [verified], []) == []


def test_run_mismatch_is_refused():
    verified, actioned = _pair(1)
    actioned["workflow_run_id"] = "run-other"
    assert voa.admit_verified_decision_outcomes(ORG, [verified], [actioned]) == []


def test_other_org_rows_and_sources_are_refused():
    assert _admit(_pair(1, org=OTHER)) == []
    verified, actioned = _pair(2)
    actioned["org_id"] = OTHER
    assert voa.admit_verified_decision_outcomes(ORG, [verified], [actioned]) == []


def test_duplicates_are_deduped_and_output_is_chronological():
    late, early = _pair(5), _pair(2)
    rows = voa.admit_verified_decision_outcomes(ORG, [late[0], late[0], early[0]], [late[1], early[1]])
    assert [r["actioned_outcome_id"] for r in rows] == ["act-2", "act-5"]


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


def _train(monkeypatch, *, flag: bool, ledger: list[dict], legacy: list[dict]):
    reads, registry = {"verified": 0, "legacy": 0}, _Registry()

    async def approved(org_id, model_name, settings):
        return True

    def verified(org_id, settings):
        reads["verified"] += 1
        return ledger

    def legacy_read(org_id, settings):
        reads["legacy"] += 1
        return legacy

    settings = Settings(nexus_verified_outcome_admission=flag)
    monkeypatch.setattr(intelligence_training, "get_settings", lambda: settings, raising=False)
    monkeypatch.setattr(advanced_training, "get_settings", lambda: settings)
    monkeypatch.setattr("app.ml.training_consent.training_is_approved", approved)
    monkeypatch.setattr(voa, "read_verified_decision_outcomes", verified)
    monkeypatch.setattr(advanced_training, "_measured_revenue", legacy_read)
    monkeypatch.setattr(intelligence_training, "get_model_registry", lambda: registry)
    result = asyncio.run(advanced_training.train_bounded_outcome_model(ORG, "agentic_planning", settings=settings))
    return result, reads, registry


def _unbound(n=150):
    return [{"action_type": "discount", "before": 1000.0, "after": 1100.0,
             "measured": START + timedelta(days=i)} for i in range(n)]


def test_setting_defaults_off():
    assert Settings().nexus_verified_outcome_admission is False


def test_flag_on_refuses_unbound_rows_even_when_plentiful(monkeypatch):
    result, reads, registry = _train(monkeypatch, flag=True, ledger=[], legacy=_unbound())
    assert result == {"trained": False, "reason": "insufficient_verified_decision_outcomes",
                      "current": 0, "required": 100}
    assert reads == {"verified": 1, "legacy": 0}
    assert registry.added == [] and registry.deployed == []


def test_flag_on_trains_on_admitted_outcomes_only(monkeypatch):
    pairs = [_pair(i, action="follow_up" if i % 3 else "discount",
                   state="VERIFIED SUCCESS" if (i % 3 != 0) == bool(i % 10) else "VERIFIED FAILURE")
             for i in range(120)]
    ledger = _admit(*pairs)
    assert len(ledger) == 120
    result, reads, registry = _train(monkeypatch, flag=True, ledger=ledger, legacy=[])
    assert reads == {"verified": 1, "legacy": 0}
    assert result["trained"] is True and result["learning_source"] == "verified_decision_outcomes"
    assert result["training_samples"] + registry.added[0].validation_samples == 120


def test_flag_off_keeps_existing_source(monkeypatch):
    _, reads, _ = _train(monkeypatch, flag=False, ledger=[], legacy=[])
    assert reads == {"verified": 0, "legacy": 1}
