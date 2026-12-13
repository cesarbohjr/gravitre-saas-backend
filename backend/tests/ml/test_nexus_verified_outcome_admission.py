"""NEXUS-DG-001: bounded outcome models learn only from verified, receipt-bound outcomes.

Offline. The admission rule is pure; the training path is driven through the
real ``train_catalog_model`` chain with only the ledger read and model registry
scripted. ``nexus_verified_outcome_admission`` defaults to on (owner approval, #638);
false pauses outcome training (coordinator review 7666070847: a legacy fallback is
not a safe pause). Receipts are confirmed against Core's committed write ledger,
and unlike metric identities are never pooled.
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
          sor: bool = True, run: str | None = None, before=1000.0, after=1100.0, measured: str | None = None,
          metric: str = "won_revenue", currency: str | None = "USD", entity: str | None = "deal",
          record_type: str | None = "opportunity"):
    rid = receipt or f"rcpt-{i}"
    actioned = {"id": f"act-{i}", "org_id": org, "outcome_event": "play_business_result",
                "workflow_run_id": run or f"run-{i}",
                "metadata": {"verification_state": "ACTIONED",
                             "governed_receipt": {"receiptId": rid, "action": action}}}
    verified = {"id": f"ver-{i}", "org_id": org, "outcome_event": "play_business_result",
                "workflow_run_id": run or f"run-{i}", "before_value": before, "after_value": after,
                "measured_at": measured or (START + timedelta(days=i)).isoformat(), "entity_type": entity,
                "metadata": {"verification_state": state, "source_of_record_verified": sor,
                             "verification_method": "crm_source_of_record", "unit": unit,
                             "metric_key": metric, "currency": currency,
                             "source_records": [{"system": "crm", "record_type": record_type, "record_id": f"o-{i}"}]
                             if record_type else [],
                             "verified_from_actioned_outcome_id": f"act-{i}", "claim_key": f"claim-{i}",
                             "governed_receipt": {"receiptId": verified_receipt or rid, "action": action}}}
    return verified, actioned


def _committed(run_id, action, receipt_id):
    """Core's write ledger for the fixture: run-i committed exactly rcpt-i."""
    return receipt_id == "rcpt-" + run_id.removeprefix("run-")


IDENTITY = {"metric_key": "won_revenue", "unit": "currency", "currency": "USD",
            "entity_type": "deal", "record_type": "opportunity"}


def _admit(*pairs, committed=_committed):
    return voa.admit_verified_decision_outcomes(ORG, [p[0] for p in pairs], [p[1] for p in pairs],
                                                receipt_committed=committed)


def test_receipt_bound_verified_outcome_is_admitted():
    (row,) = _admit(_pair(1))
    assert row == {"action_type": "follow_up", "before": 1000.0, "after": 1100.0,
                   "measured": START + timedelta(days=1), "verified_success": True,
                   "receipt_id": "rcpt-1", "actioned_outcome_id": "act-1", "metric_identity": IDENTITY}


def test_receipt_must_be_the_runs_committed_receipt_in_core_ledger():
    """Matching receipts on the outcome ledger are not enough: Core's write ledger decides."""
    assert _admit(_pair(1), committed=lambda *_a: False) == []
    # Both outcome rows agree on a receipt that Core never committed for that run.
    assert _admit(_pair(1, receipt="rcpt-other")) == []

    def unreadable(*_a):
        raise RuntimeError("write ledger unavailable")

    assert _admit(_pair(1), committed=unreadable) == []


@pytest.mark.parametrize("kwargs", [{"metric": ""}, {"currency": None}, {"currency": "dollars"},
                                    {"entity": None}, {"record_type": None}],
                         ids=["no_metric", "no_currency", "bad_currency", "no_entity", "no_record_type"])
def test_metric_identity_must_be_explicit(kwargs):
    assert _admit(_pair(1, **kwargs)) == []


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
    assert voa.admit_verified_decision_outcomes(ORG, [verified], [], receipt_committed=_committed) == []


def test_run_mismatch_is_refused():
    verified, actioned = _pair(1)
    actioned["workflow_run_id"] = "run-other"
    assert voa.admit_verified_decision_outcomes(ORG, [verified], [actioned], receipt_committed=_committed) == []


def test_other_org_rows_and_sources_are_refused():
    assert _admit(_pair(1, org=OTHER)) == []
    verified, actioned = _pair(2)
    actioned["org_id"] = OTHER
    assert voa.admit_verified_decision_outcomes(ORG, [verified], [actioned], receipt_committed=_committed) == []


def test_duplicates_are_deduped_and_output_is_chronological():
    late, early = _pair(5), _pair(2)
    rows = voa.admit_verified_decision_outcomes(ORG, [late[0], late[0], early[0]], [late[1], early[1]],
                                                receipt_committed=_committed)
    assert [r["actioned_outcome_id"] for r in rows] == ["act-2", "act-5"]


def test_unlike_identities_are_never_pooled():
    usd = _admit(*[_pair(i) for i in range(10)])
    eur = _admit(*[_pair(i, currency="EUR") for i in range(10, 16)])
    pipe = _admit(*[_pair(i, metric="qualified_pipeline_value") for i in range(16, 30)])
    cohort, identity = voa.single_identity_cohort(usd + eur + pipe)
    assert identity == {**IDENTITY, "metric_key": "qualified_pipeline_value"} and len(cohort) == 14
    assert {voa.identity_key(r["metric_identity"]) for r in cohort} == {voa.identity_key(identity)}
    assert voa.single_identity_cohort([]) == ([], None)


class _Ledger:
    """Scripted Supabase client for the org-scoped reads; records which tables were read."""

    def __init__(self, tables):
        self.tables, self.reads = tables, []

    def table(self, name):
        ledger, rows, filters = self, list(self.tables.get(name, [])), []

        class _Q:
            def select(self, *_a):
                return self

            def eq(self, col, val):
                filters.append(lambda r, c=col, v=val: str(r.get(c) if "->>" not in c else "") == str(v)
                               if "->>" not in c else True)
                return self

            def in_(self, col, vals):
                if "->>" not in col:
                    filters.append(lambda r, c=col, v=tuple(vals): r.get(c) in v)
                return self

            def order(self, *_a, **_k):
                return self

            def limit(self, *_a):
                return self

            def execute(self):
                ledger.reads.append(name)
                return SimpleNamespace(data=[r for r in rows if all(f(r) for f in filters)])

        return _Q()


def test_ledger_read_confirms_receipts_with_cores_committed_receipt(monkeypatch):
    good, forged = _pair(1), _pair(2)
    receipts = [
        {"id": "rcpt-1", "org_id": ORG, "invoke_action": "follow_up", "status": "completed",
         "claim_generation": 3, "dispatch_claim_generation": 3, "dispatch_committed_at": "2026-01-01T00:00:00Z",
         "authority_run_id": "run-1"},
        # run-2's receipt was claimed but never committed under the completing generation.
        {"id": "rcpt-2", "org_id": ORG, "invoke_action": "follow_up", "status": "completed",
         "claim_generation": 4, "dispatch_claim_generation": 3, "dispatch_committed_at": "2026-01-01T00:00:00Z",
         "authority_run_id": "run-2"},
    ]
    db = _Ledger({"intelligence_outcome_events": [good[0], good[1], forged[0], forged[1]],
                  "write_invoke_idempotency": receipts})
    monkeypatch.setattr("app.workflows.repository.get_supabase_client", lambda _s: db)
    rows = voa.read_verified_decision_outcomes(ORG, Settings())
    assert [r["actioned_outcome_id"] for r in rows] == ["act-1"]
    assert "write_invoke_idempotency" in db.reads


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


def test_setting_defaults_on_after_owner_approval():
    assert Settings().nexus_verified_outcome_admission is True


def test_flag_on_refuses_unbound_rows_even_when_plentiful(monkeypatch):
    result, reads, registry = _train(monkeypatch, flag=True, ledger=[], legacy=_unbound())
    assert result == {"trained": False, "reason": "insufficient_verified_decision_outcomes",
                      "current": 0, "required": 100, "metric_identity": None}
    assert reads == {"verified": 1, "legacy": 0}
    assert registry.added == [] and registry.deployed == []


def test_flag_on_trains_on_one_identity_and_reports_it(monkeypatch):
    usd = _admit(*[_pair(i) for i in range(110)])
    eur = _admit(*[_pair(i, currency="EUR", state="VERIFIED FAILURE" if i % 2 else "VERIFIED SUCCESS")
                   for i in range(200, 260)])
    result, _, registry = _train(monkeypatch, flag=True, ledger=usd + eur, legacy=[])
    assert result["trained"] is False and result["reason"] == "validation_gate"  # one class only in USD
    split = _admit(*[_pair(i) for i in range(60)]) + _admit(*[_pair(i, currency="EUR") for i in range(60, 120)])
    result, _, registry = _train(monkeypatch, flag=True, ledger=split, legacy=[])
    # 120 outcomes in total, but no single identity reaches 100: not pooled, not trained.
    assert result == {"trained": False, "reason": "insufficient_verified_decision_outcomes", "current": 60,
                      "required": 100, "metric_identity": {**IDENTITY, "currency": "EUR"}}
    assert registry.added == []


def test_flag_on_trains_on_admitted_outcomes_only(monkeypatch):
    pairs = [_pair(i, action="follow_up" if i % 3 else "discount",
                   state="VERIFIED SUCCESS" if (i % 3 != 0) == bool(i % 10) else "VERIFIED FAILURE")
             for i in range(120)]
    ledger = _admit(*pairs)
    assert len(ledger) == 120
    result, reads, registry = _train(monkeypatch, flag=True, ledger=ledger, legacy=[])
    assert reads == {"verified": 1, "legacy": 0}
    assert result["trained"] is True and result["learning_source"] == "verified_decision_outcomes"
    assert result["metric_name"] == "won_revenue" and result["metric_identity"] == IDENTITY
    assert result["training_samples"] + registry.added[0].validation_samples == 120


def test_flag_off_pauses_and_never_falls_back(monkeypatch):
    result, reads, registry = _train(monkeypatch, flag=False, ledger=[], legacy=_unbound())
    assert result == {"trained": False, "reason": "verified_outcome_admission_paused"}
    assert reads == {"verified": 0, "legacy": 0} and registry.added == [] and registry.deployed == []
