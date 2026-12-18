"""RECORDED GAP (NEXUS-DG-001, evaluation custody §2/§6): the catalog trainer admits unverified outcomes.

``docs/delivery/nexus-dg-001-evaluation-custody.md`` §2 requires training outcomes to be
"independently VERIFIED and receipt-bound" and excludes "``agent_action_outcomes``-only rows"; §6
states that this admission rule "is still not enforced by the trainer". This module pins that CURRENT
behaviour so it cannot change silently. It is a record of a gap, NOT an endorsement, and deliberately
not an xfail/skip: the gap stays visible as an explicit assertion.

A founder decision on learning admission is pending. When the fail-closed verified-receipt filter is
implemented, ``test_recorded_gap_trainer_trains_on_outcomes_that_have_no_verified_receipt`` MUST be
inverted (see its docstring); the consent test below stays as it is.

Real: ``intelligence_training.train_catalog_model`` (the consent-gated dispatcher),
``training_consent.training_is_approved`` / ``load_training_consents`` / ``consent_is_approved``,
``advanced_training.train_bounded_outcome_model`` / ``_measured_revenue`` and the real
``AgentPlanningModel.train`` (spied, not replaced). Stubbed: the Supabase client (an in-memory table
store that applies the filters the code sends and records every read) and
``register_trained_artifact_detailed`` (artifact storage/registry). No provider, model API or network.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.ml import advanced_training, intelligence_training, training_consent
from app.ml.planning_models import AgentPlanningModel

ORG, OTHER_ORG = "org-consenting", "org-other"
MODEL = "agentic_planning"
START = datetime(2026, 6, 1, tzinfo=timezone.utc)
# What a verified-receipt admission filter would have to consult. Present in the store, and empty.
VERIFICATION_TABLES = ("intelligence_outcome_events", "write_invoke_idempotency")


class _Query:
    def __init__(self, store: "_Store", table: str) -> None:
        self.store, self.table, self.filters, self.cap = store, table, [], None
        self.not_ = self

    def select(self, *_columns, **_kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, "eq", value))
        return self

    def is_(self, column, value):          # reached only through ``.not_.is_(column, "null")``
        assert value == "null"
        self.filters.append((column, "not_null", None))
        return self

    def order(self, column, **_kwargs):
        self.ordering = column
        return self

    def limit(self, cap):
        self.cap = cap
        return self

    def execute(self):
        self.store.reads.append((self.table, tuple(self.filters)))
        rows = [row for row in self.store.tables.get(self.table, []) if all(
            (row.get(column) == value) if op == "eq" else (row.get(column) is not None)
            for column, op, value in self.filters)]
        if getattr(self, "ordering", None):
            rows.sort(key=lambda row: row[self.ordering])
        return SimpleNamespace(data=[dict(row) for row in rows[:self.cap]])


class _Store:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {name: [] for name in VERIFICATION_TABLES}
        self.reads: list[tuple[str, tuple]] = []

    def table(self, name):
        return _Query(self, name)


def _outcome(i: int, *, org: str = ORG, measured: bool = True) -> dict:
    """A v8 attribution row exactly as the table can express it: there is no verification or receipt column."""
    action = "email_followup" if i % 2 else "discount_offer"
    improved = (i % 2 == 1) if i % 10 else (i % 2 == 0)      # mostly, not perfectly, action-dependent
    return {"id": f"{org}-{i}", "org_id": org, "metric_name": "deal_amount", "action_type": action,
            "metric_value_before": 1000.0, "metric_value_after": 1500.0 if improved else 900.0,
            "measured_at": (START + timedelta(hours=i)).isoformat() if measured else None,
            "confidence_note": "correlational only; other factors may have contributed to this metric change"}


def _consent(state: str = "approved", *, digest: str | None = None) -> dict:
    disclosure = training_consent.training_disclosure(MODEL)
    return {training_consent.SETTINGS_KEY: {MODEL: {
        "state": state, "scope_digest": digest or disclosure["scope_digest"],
        "sharing_scope": disclosure["sharing_scope"]}}}


@pytest.fixture()
def store(monkeypatch):
    db = _Store()
    db.tables["agent_action_outcomes"] = [
        *(_outcome(i) for i in range(120)),                   # this org, measured, NONE verified
        *(_outcome(i, org=OTHER_ORG) for i in range(7)),      # another tenant
        *(_outcome(500 + i, measured=False) for i in range(5)),   # this org, not yet measured
    ]
    monkeypatch.setattr(advanced_training, "get_supabase_client", lambda *_a, **_k: db)
    monkeypatch.setattr(training_consent, "get_supabase_client", lambda *_a, **_k: db)
    db.register = AsyncMock(return_value={"model_id": "model-1", "version": 1, "deployed": False,
                                          "reason": "fixture_registry", "evaluation": {}})
    monkeypatch.setattr(intelligence_training, "register_trained_artifact_detailed", db.register)
    db.trained_on = []
    real_train = AgentPlanningModel.train

    async def spy(self, X, y=None, **kwargs):
        db.trained_on.append((list(X), list(y)))
        return await real_train(self, X, y, **kwargs)
    monkeypatch.setattr(AgentPlanningModel, "train", spy)
    return db


@pytest.mark.asyncio
async def test_recorded_gap_trainer_trains_on_outcomes_that_have_no_verified_receipt(store):
    """RECORDED GAP: with current consent, ``agent_action_outcomes`` rows train the model unverified.

    None of the 120 outcome rows has a VERIFIED, receipt-bound result: the outcome ledger
    (``intelligence_outcome_events``) and the receipt ledger (``write_invoke_idempotency``) are empty,
    and ``agent_action_outcomes`` has no verification column at all. ``_measured_revenue``
    (app/ml/advanced_training.py) filters only on org, metric and ``measured_at IS NOT NULL`` and joins
    nothing, so every one of those rows becomes a training example and an artifact is registered.

    INVERT WHEN FIXED: once the trainer enforces custody §2 item 2 (fail closed without a verified,
    receipt-bound outcome), this fixture must yield ``trained is False`` with no call to
    ``AgentPlanningModel.train`` or the registry, and the read assertions must show the verification
    source being consulted. Until the founder decision lands, do not "fix" this test by weakening it.
    """
    store.tables["organizations"] = [{"id": ORG, "settings": _consent()}]

    result = await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())

    # Nothing in the store verifies any of these outcomes ...
    assert all(store.tables[name] == [] for name in VERIFICATION_TABLES)
    # ... and the trainer never looks: after the consent read, the only table read is the raw outcomes,
    # scoped by org, metric and "has been measured" - no verification predicate, no join.
    assert [table for table, _ in store.reads] == ["organizations", "agent_action_outcomes"]
    assert store.reads[1][1] == (("org_id", "eq", ORG), ("metric_name", "eq", "deal_amount"),
                                 ("measured_at", "not_null", None))
    # CURRENT BEHAVIOUR (the gap): all 120 unverified rows are admitted as labelled training examples ...
    # (Another tenant's rows and unmeasured rows are in the store and are not among them: the org and
    # measured-at filters that do exist hold.)
    admitted = [row for row in store.tables["agent_action_outcomes"]
                if row["org_id"] == ORG and row["measured_at"] is not None]
    (inputs, labels), = store.trained_on
    assert len(inputs) == len(labels) == len(admitted) == 120 < len(store.tables["agent_action_outcomes"])
    assert {row["action"] for row in inputs} == {"email_followup", "discount_offer"} and set(labels) == {0, 1}
    # ... the model trains on them and its artifact is handed to the registry.
    assert result["trained"] is True and result["model_id"] == "model-1"
    assert result["training_samples"] == int(len(admitted) * .8) and result["causal_proof"] is False
    store.register.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("consent", ["never_given", "revoked", "paused", "stale_disclosure", "org_missing"])
async def test_trainer_reads_no_outcomes_without_current_consent(store, consent):
    """Safety proof (consent): without the org's current approval the outcome table is never read."""
    settings = {"never_given": {}, "revoked": _consent("revoked"), "paused": _consent("paused"),
                "stale_disclosure": _consent(digest="0" * 64)}.get(consent)
    if consent != "org_missing":
        store.tables["organizations"] = [{"id": ORG, "settings": settings}]

    result = await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())

    assert result == {"model_name": MODEL, "org_id": ORG, "trained": False, "reason": "training_consent_required"}
    assert [table for table, _ in store.reads] == ["organizations"]
    assert store.trained_on == [] and store.register.await_count == 0
