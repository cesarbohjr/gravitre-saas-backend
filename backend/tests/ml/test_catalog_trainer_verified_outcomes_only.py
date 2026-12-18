"""Catalog trainer admission (NEXUS-DG-001 evaluation custody §2 item 2, CH-30): verified outcomes only.

``advanced_training._measured_revenue`` feeds both bounded outcome models (``agentic_planning`` and
``world_model``). It admits an ``agent_action_outcomes`` row only when the row's run and record trace
to a VERIFIED, receipt-bound Play decision, using the Play-learning path's own rule (no new
definition): a ``play_business_result`` decision that is source-of-record verified and is a counted
VERIFIED SUCCESS or a decisive VERIFIED FAILURE (``deliver_verified_play_learning``), passes
``source_verified_action_receipt`` against its ACTIONED owner, and whose receipt is still the one
committed receipt of that run (``committed_run_receipt``). Anything else, and any verification ledger
it cannot read, trains nothing. Consent stays the first gate.

Real: ``intelligence_training.train_catalog_model`` (the consent-gated dispatcher),
``training_consent.training_is_approved`` / ``load_training_consents`` / ``consent_is_approved``,
``advanced_training.train_bounded_outcome_model`` / ``_measured_revenue`` / ``_verified_receipt_records``,
``objective_outcome_receipts.committed_run_receipt`` / ``source_verified_action_receipt`` and the real
model ``train`` methods (spied, not replaced). Stubbed: the Supabase client (an in-memory table store
that applies the filters the code sends and records every read) and
``register_trained_artifact_detailed`` (artifact storage/registry). No provider, model API or network.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from app.ml import advanced_training, intelligence_training, training_consent
from app.ml.model_catalog import get_model_instance
from app.ml.planning_models import AgentPlanningModel
from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
from app.services.objective_outcome_receipts import RECEIPT_LEDGER, committed_run_receipt

ORG, OTHER_ORG = str(UUID(int=1)), str(UUID(int=2))
MODEL = "agentic_planning"
START = datetime(2026, 1, 1, tzinfo=timezone.utc)
OUTCOMES, DECISIONS = "agent_action_outcomes", "intelligence_outcome_events"
ACTION, CONNECTOR, OBJECTIVE = "hubspot.deals.update", str(UUID(int=900)), str(UUID(int=901))


def _path(row: dict, column: str):
    head, *rest = column.replace("->>", "->").split("->")
    value = row.get(head)
    for part in rest:
        value = value.get(part) if isinstance(value, dict) else None
    if "->>" in column and isinstance(value, bool):
        return str(value).lower()
    return value


class _Query:
    def __init__(self, store: "_Store", table: str) -> None:
        self.store, self.table, self.filters, self.cap, self.ordering = store, table, [], None, None
        self.not_ = self

    def select(self, *_columns, **_kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, "eq", value))
        return self

    def in_(self, column, values):
        self.filters.append((column, "in", tuple(values)))
        return self

    def gt(self, column, value):
        self.filters.append((column, "gt", value))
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

    def _keep(self, row: dict) -> bool:
        for column, op, value in self.filters:
            found = _path(row, column)
            if not {"eq": lambda: str(found) == str(value) and found is not None,
                    "in": lambda: str(found) in {str(v) for v in value},
                    "gt": lambda: found is not None and str(found) > str(value),
                    "not_null": lambda: found is not None}[op]():
                return False
        return True

    def execute(self):
        self.store.reads.append((self.table, tuple(self.filters)))
        if self.table in self.store.unreadable:
            raise RuntimeError(f"{self.table} unavailable")
        rows = [row for row in self.store.tables.get(self.table, []) if self._keep(row)]
        if self.ordering:
            rows.sort(key=lambda row: str(row[self.ordering]))
        return SimpleNamespace(data=[dict(row) for row in rows[:self.cap]])


class _Store:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {DECISIONS: [], RECEIPT_LEDGER: [], OUTCOMES: []}
        self.reads: list[tuple[str, tuple]] = []
        self.unreadable: set[str] = set()

    def table(self, name):
        return _Query(self, name)

    def read_tables(self) -> list[str]:
        return list(dict.fromkeys(table for table, _ in self.reads))

    # -- fixtures -----------------------------------------------------------------------------------
    def outcome(self, i: int, *, org: str = ORG, measured: bool = True, days: float | None = None) -> dict:
        """A measured v8 attribution row for deal ``9000+i`` written by run ``i``. Not verified by itself."""
        action = "email_followup" if i % 2 else "discount_offer"
        improved = (i % 2 == 1) if i % 10 else (i % 2 == 0)      # mostly, not perfectly, action-dependent
        at = START + (timedelta(days=days) if days is not None else timedelta(hours=i))
        row = {"id": f"{org}-{i}", "org_id": org, "metric_name": "deal_amount", "action_type": action,
               "workflow_run_id": _run(i), "target_entity_type": "deal", "target_entity_id": str(9000 + i),
               "metric_value_before": 1000.0 + i, "metric_value_after": 1500.0 + i if improved else 900.0 + i,
               "measured_at": at.isoformat() if measured else None,
               "confidence_note": "correlational only; other factors may have contributed to this metric change"}
        self.tables[OUTCOMES].append(row)
        return row

    def verify(self, i: int, *, org: str = ORG, state: str = "VERIFIED SUCCESS", record: int | None = None) -> dict:
        """The committed receipt, ACTIONED row and independently verified decision of run ``i``'s write."""
        run, deal = _run(i), str(9000 + (i if record is None else record))
        source = {"connector_id": CONNECTOR, "environment": "production", "account": "acct", "record_id": deal}
        self.tables[RECEIPT_LEDGER].append({
            "id": str(UUID(int=30000 + i)), "org_id": org, "authority_run_id": run, "invoke_action": ACTION,
            "status": "completed", "claim_generation": 1, "dispatch_claim_generation": 1,
            "dispatch_committed_at": (START - timedelta(minutes=1)).isoformat(), "connector_id": CONNECTOR,
            "original_args": {"connector_id": CONNECTOR, "deal_id": deal, RECEIPT_SOURCE_ARG: source}})
        receipt = committed_run_receipt(self, org, run, ACTION)
        assert receipt["source"] == source
        actioned = {"id": str(UUID(int=40000 + i)), "org_id": org, "outcome_event": "play_business_result",
                    "workflow_run_id": run, "metadata": {
                        "verification_state": "ACTIONED", "objective_id": OBJECTIVE, "play_key": "a",
                        "governed_receipt": receipt}}
        decision = {"id": str(UUID(int=50000 + i)), "org_id": org, "outcome_event": "play_business_result",
                    "workflow_run_id": run, "metadata": {
                        "verification_state": state, "source_of_record_verified": True, "counted_in_total": True,
                        "verified_from_actioned_outcome_id": actioned["id"], "objective_id": OBJECTIVE,
                        "play_key": "a", "metric_key": "won_revenue", "governed_receipt": receipt,
                        "measurement_source": source}}
        self.tables[DECISIONS] += [actioned, decision]
        self.reads.clear()
        return decision


def _run(i: int) -> str:
    return str(UUID(int=20000 + i))


def _consent(model: str = MODEL, state: str = "approved", *, digest: str | None = None) -> dict:
    disclosure = training_consent.training_disclosure(model)
    return {training_consent.SETTINGS_KEY: {model: {
        "state": state, "scope_digest": digest or disclosure["scope_digest"],
        "sharing_scope": disclosure["sharing_scope"]}}}


@pytest.fixture()
def store(monkeypatch):
    db = _Store()
    monkeypatch.setattr(advanced_training, "get_supabase_client", lambda *_a, **_k: db)
    monkeypatch.setattr(training_consent, "get_supabase_client", lambda *_a, **_k: db)
    db.register = AsyncMock(return_value={"model_id": "model-1", "version": 1, "deployed": False,
                                          "reason": "fixture_registry", "evaluation": {}})
    monkeypatch.setattr(intelligence_training, "register_trained_artifact_detailed", db.register)
    db.trained_on = []
    for model in (AgentPlanningModel, type(get_model_instance("world_model"))):
        def spy(self, X, y=None, _real=model.train, **kwargs):
            db.trained_on.append((list(X), list(y)))
            return _real(self, X, y, **kwargs)
        monkeypatch.setattr(model, "train", spy)
    db.tables["organizations"] = [{"id": ORG, "settings": _consent()}]
    return db


def _not_trained(store, result, *, required: int = 100) -> None:
    assert result == {"model_name": result["model_name"], "org_id": ORG, "trained": False,
                      "reason": "insufficient_measured_revenue_outcomes", "current": 0, "required": required}
    assert store.trained_on == [] and store.register.await_count == 0


# How a measured outcome row can fail to trace to a VERIFIED, receipt-bound decision. Each is applied
# to every one of the 120 rows of a consenting organization.
def _no_run(store, i):
    store.tables[OUTCOMES][i]["workflow_run_id"] = None


def _no_record(store, i):
    store.tables[OUTCOMES][i]["target_entity_id"] = ""


def _decision_meta(store, i, **changes):
    decision = store.verify(i)
    row = next(r for r in store.tables[DECISIONS] if r["id"] == decision["id"])
    row["metadata"] = {**row["metadata"], **changes}


def _receipt_row(store, i, **changes):
    store.verify(i)
    store.tables[RECEIPT_LEDGER][-1].update(changes)


def _drop(table, pick):
    def apply(store, i):
        store.verify(i)
        victim = pick(store, i)
        store.tables[table][:] = [row for row in store.tables[table] if row is not victim]
    return apply


UNVERIFIED = {
    "nothing_in_either_ledger": lambda store, i: None,
    "outcome_row_names_no_run": _no_run,
    "outcome_row_names_no_record": _no_record,
    "actioned_only_dispatch_is_not_an_outcome": _drop(DECISIONS, lambda s, i: s.tables[DECISIONS][-1]),
    "inconclusive_decision": lambda s, i: _decision_meta(s, i, verification_state="INCONCLUSIVE"),
    "not_source_of_record_verified": lambda s, i: _decision_meta(s, i, source_of_record_verified=False),
    "source_of_record_flag_is_not_a_boolean": lambda s, i: _decision_meta(s, i, source_of_record_verified="true"),
    "assisted_success_is_not_counted": lambda s, i: _decision_meta(s, i, counted_in_total=False),
    "decision_names_no_actioned_owner": lambda s, i: _decision_meta(s, i, verified_from_actioned_outcome_id=None),
    "actioned_owner_missing": _drop(DECISIONS, lambda s, i: s.tables[DECISIONS][-2]),
    "decision_carries_no_receipt": lambda s, i: _decision_meta(s, i, governed_receipt=None),
    "measured_from_another_source": lambda s, i: _decision_meta(s, i, measurement_source={
        "connector_id": CONNECTOR, "environment": "production", "account": "another", "record_id": str(9000 + i)}),
    "receipt_never_committed": _drop(RECEIPT_LEDGER, lambda s, i: s.tables[RECEIPT_LEDGER][-1]),
    "receipt_superseded_by_a_later_claim": lambda s, i: _receipt_row(s, i, claim_generation=2),
    "receipt_not_completed": lambda s, i: _receipt_row(s, i, status="claimed"),
    "verified_for_a_different_record": lambda s, i: s.verify(i, record=i + 5000),
    "verified_in_another_organization": lambda s, i: s.verify(i, org=OTHER_ORG),
    "verified_on_another_run": lambda s, i: s.verify(i + 5000, record=i),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("why", sorted(UNVERIFIED))
async def test_unverified_outcomes_never_reach_the_model(store, why):
    """(a) With current consent, outcome rows that do not trace to a VERIFIED receipt train nothing.

    All 120 rows are measured, in the consenting organization, and labelled; previously every one of
    them became a training example. Each parameter removes exactly one link of the custody §2 chain
    (decision verified -> ACTIONED owner -> committed receipt -> same run and record).
    """
    for i in range(120):
        store.outcome(i)
        UNVERIFIED[why](store, i)
    store.reads.clear()

    result = await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())

    _not_trained(store, result)
    # Consent first, then the raw outcomes scoped by org, metric and "has been measured".
    assert store.read_tables()[:2] == ["organizations", OUTCOMES]
    assert store.reads[1][1] == (("org_id", "eq", ORG), ("metric_name", "eq", "deal_amount"),
                                 ("measured_at", "not_null", None))
    if why not in {"outcome_row_names_no_run", "outcome_row_names_no_record"}:
        # The verification ledger is consulted, always scoped to this organization.
        assert DECISIONS in store.read_tables()
    assert all(("org_id", "eq", ORG) in filters for table, filters in store.reads if table != "organizations")


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["VERIFIED SUCCESS", "VERIFIED FAILURE"])
async def test_verified_receipt_bound_outcomes_train_the_model(store, state):
    """(b) Rows whose run and record hold a verified, receipt-bound decision are the training set.

    A decisive VERIFIED FAILURE verifies the outcome just as a counted VERIFIED SUCCESS does (the
    Play-learning rule): the label still comes from the measured before/after values.
    """
    rows = [store.outcome(i) for i in range(120)]
    for i in range(120):
        store.verify(i, state=state)
    store.outcome(900, org=OTHER_ORG)
    store.outcome(901, measured=False)
    store.verify(901)

    result = await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())

    (inputs, labels), = store.trained_on
    assert [row["deal_amount_before"] for row in inputs] == [row["metric_value_before"] for row in rows]
    assert labels == [int(row["metric_value_after"] > row["metric_value_before"]) for row in rows]
    assert set(labels) == {0, 1}
    assert result["trained"] is True and result["model_id"] == "model-1"
    assert result["training_samples"] == int(120 * .8) and result["causal_proof"] is False
    store.register.assert_awaited_once()
    assert store.read_tables() == ["organizations", OUTCOMES, DECISIONS, RECEIPT_LEDGER]
    assert all(("org_id", "eq", ORG) in filters for table, filters in store.reads if table != "organizations")


@pytest.mark.asyncio
async def test_a_mix_trains_only_on_the_verified_rows(store):
    """(c) Verified and unverified rows side by side: exactly the verified ones are admitted."""
    rows = [store.outcome(i) for i in range(160)]
    verified = [i for i in range(160) if i % 4]                 # 120 verified, 40 not
    for i in verified:
        store.verify(i)
    for i in range(0, 160, 8):                                  # some of the others verified elsewhere only
        store.verify(i, org=OTHER_ORG)

    result = await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())

    (inputs, labels), = store.trained_on
    assert [row["deal_amount_before"] for row in inputs] == [rows[i]["metric_value_before"] for i in verified]
    assert len(inputs) == len(labels) == 120 < len(rows)
    assert result["trained"] is True and result["training_samples"] == int(120 * .8)

    # A receipt that is no longer committed takes its row out of the next training set.
    store.trained_on.clear()
    dropped = verified[0]
    store.tables[RECEIPT_LEDGER][:] = [row for row in store.tables[RECEIPT_LEDGER]
                                       if row["authority_run_id"] != _run(dropped)]
    await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())
    (inputs, _labels), = store.trained_on
    assert [row["deal_amount_before"] for row in inputs] == [rows[i]["metric_value_before"] for i in verified[1:]]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["outcome_ledger_unreadable", "receipt_ledger_unreadable",
                                     "outcome_ledger_missing", "receipt_ledger_missing",
                                     "outcome_ledger_malformed_page"])
async def test_unreadable_or_missing_verification_ledger_trains_nothing(store, failure, monkeypatch):
    """(d) Fail closed: verification that cannot be established is not verification."""
    for i in range(120):
        store.outcome(i)
        store.verify(i)
    if failure == "outcome_ledger_unreadable":
        store.unreadable.add(DECISIONS)
    elif failure == "receipt_ledger_unreadable":
        store.unreadable.add(RECEIPT_LEDGER)
    elif failure == "outcome_ledger_missing":
        del store.tables[DECISIONS]
    elif failure == "receipt_ledger_missing":
        del store.tables[RECEIPT_LEDGER]
    else:
        real = _Query.execute

        def malformed(self):
            response = real(self)
            return SimpleNamespace(data={"rows": response.data}) if self.table == DECISIONS else response
        monkeypatch.setattr(_Query, "execute", malformed)

    result = await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())

    _not_trained(store, result)
    assert DECISIONS in store.read_tables()


@pytest.mark.asyncio
async def test_world_model_shares_the_verified_only_rule(store):
    """``world_model`` reads its history through the same ``_measured_revenue``: verified rows only."""
    store.tables["organizations"] = [{"id": ORG, "settings": _consent("world_model")}]
    rows = [store.outcome(i, days=i * .4) for i in range(520)]          # 208 days of measured history

    unverified = await intelligence_training.train_catalog_model(ORG, "world_model", settings=SimpleNamespace())
    _not_trained(store, unverified, required=500)

    for i in range(520):
        store.verify(i)
    for i in range(600, 640):
        store.outcome(i, days=10)                                       # unverified rows in the same window
    result = await intelligence_training.train_catalog_model(ORG, "world_model", settings=SimpleNamespace())
    (inputs, labels), = store.trained_on
    assert [row["deal_amount_before"] for row in inputs] == [row["metric_value_before"] for row in rows]
    assert labels == [row["metric_value_after"] - row["metric_value_before"] for row in rows]
    assert result["model_name"] == "world_model" and result.get("reason") != "insufficient_measured_revenue_outcomes"


@pytest.mark.asyncio
@pytest.mark.parametrize("consent", ["never_given", "revoked", "paused", "stale_disclosure", "org_missing"])
async def test_trainer_reads_no_outcomes_without_current_consent(store, consent):
    """Safety proof (consent): without the org's current approval no outcome or verification table is read."""
    for i in range(120):
        store.outcome(i)
        store.verify(i)
    settings = {"never_given": {}, "revoked": _consent(state="revoked"), "paused": _consent(state="paused"),
                "stale_disclosure": _consent(digest="0" * 64)}.get(consent)
    store.tables["organizations"] = [] if consent == "org_missing" else [{"id": ORG, "settings": settings}]

    result = await intelligence_training.train_catalog_model(ORG, MODEL, settings=SimpleNamespace())

    assert result == {"model_name": MODEL, "org_id": ORG, "trained": False, "reason": "training_consent_required"}
    assert store.read_tables() == ["organizations"]
    assert store.trained_on == [] and store.register.await_count == 0
