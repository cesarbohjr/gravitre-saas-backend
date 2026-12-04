"""Test-only joined proof. No production record adapter or provider readback."""
from dataclasses import asdict, replace
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.services.intelligence_router import IntelligenceRouter
from app.services.model_selector import ModelSelector
from app.services.nexus_governed_decision_binding import (
    Actioned, Boundary, Decision, Eligibility, Receipt, Scope, SourceRecord,
    Step, VerifiedResult, resolve_attribution,
)
from app.services.strategy_performance_ledger import StrategyPerformanceLedger
from tests.db.pg_harness import requires_pg
from tests.db.test_nexus_environment_scope_pg import apply, database, read, rollback, sql_value
from tests.db.test_nexus_versioned_strategy_learning_pg import ORG, OTHER

pytestmark = requires_pg
TASK = {"department": "sales", "intent": "objective_review", "risk_level": "low"}
SEGMENT = "sales:objective_review"
KEYS = frozenset({"llm:standard", "llm:fast"})


class ScopedPlannerRead:
    """Test only: map the canonical ledger's state read to the exact-scope RPC."""

    def __init__(self, pg, scope, completed, strategies=("llm:standard", "llm:fast")):
        self.pg, self.scope, self.filters, self.completed = pg, scope, {}, completed
        self.strategies = strategies

    def table(self, name):
        assert name == "nexus_strategy_learning_state"
        return self

    def select(self, columns):
        assert columns == "strategy_key,weight"
        return self

    def eq(self, key, value):
        assert key not in self.filters
        self.filters[key] = value
        return self

    def execute(self):
        s = self.scope
        assert self.filters == {"org_id": s.boundary.tenant_id, "segment_key": s.segment_key}
        result = []
        for strategy in self.strategies:
            state = read(self.pg, s.boundary.environment, org=s.boundary.tenant_id,
                         segment=s.segment_key, strategy=strategy, consumer=s.consumer, policy=s.policy_version)
            if state:
                result.append({"strategy_key": strategy, "weight": state["weight"]})
        self.completed.append((s, tuple(r["strategy_key"] for r in result)))
        return SimpleNamespace(data=result)


def _store_inputs(pg, result, actions, receipts, decisions):
    # Synthetic server-written receipt and verifier snapshots persisted in
    # PostgreSQL. These are not the production governed record tables.
    pg.psql("CREATE TABLE scope_proof.input_snapshot (id integer PRIMARY KEY, payload jsonb NOT NULL)")
    records = dict(result=asdict(result), actions=[asdict(x) for x in actions],
                   receipts=[asdict(x) for x in receipts],
                   decisions=[asdict(x) | {"eligible_keys": sorted(x.eligible_keys)} for x in decisions])
    pg.psql("INSERT INTO scope_proof.input_snapshot VALUES (1," + sql_value(json.dumps(records)) + "::jsonb)")


def _load_inputs(pg):
    row = json.loads(pg.value("SELECT payload FROM scope_proof.input_snapshot WHERE id=1"))
    result = row["result"]
    result = VerifiedResult(**(result | {"boundary": Boundary(**result["boundary"]),
                                       "source": SourceRecord(**result["source"])}))
    def write(typ, record):
        return typ(**(record | {"boundary": Boundary(**record["boundary"]),
                               "source": SourceRecord(**record["source"]),
                               "authority": Step(**record["authority"])}))
    decisions = []
    for d in row["decisions"]:
        raw = d["scope"]
        scope = Scope(**(raw | {"boundary": Boundary(**raw["boundary"])}))
        decisions.append(Decision(scope, d["decision_id"], Step(**d["authority"]), d["selected_key"],
                                  frozenset(d["eligible_keys"])))
    return result, [write(Actioned, x) for x in row["actions"]], [write(Receipt, x) for x in row["receipts"]], decisions


@pytest.mark.asyncio
async def test_exact_receipt_learning_reaches_only_its_later_planner_namespace(database, monkeypatch):
    boundary = Boundary(ORG, "sandbox")
    scope = Scope(boundary, "model-selector", "v2", SEGMENT)
    source = SourceRecord("crm-fixture", "deal", "same-record")
    first = Step("run", "plan", 2, "first")
    second = replace(first, step_id="second")
    a = [Actioned(boundary, "a1", "r1", first, "w1", "update", source),
         Actioned(boundary, "a2", "r2", second, "w2", "update", source)]
    receipts = [Receipt(boundary, "r1", first, "w1", "update", source, "d1", 1, 1, "finalized", True),
                Receipt(boundary, "r2", second, "w2", "update", source, "d2", 2, 2, "finalized", True)]
    decisions = [Decision(scope, "d1", first, "llm:standard", KEYS),
                 Decision(scope, "d2", second, "llm:fast", KEYS)]
    observed = VerifiedResult(boundary, "measured:1", "a2", "run", source, True, "success")
    _store_inputs(database, observed, a, receipts, decisions)
    observed, a, receipts, decisions = _load_inputs(database)
    eligibility = Eligibility(scope, KEYS, True, True)

    def resolve(result=observed, eligible=eligibility):
        return resolve_attribution(result, actioned=a, receipts=receipts, decisions=decisions, eligibility=eligible)

    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        domain_adaptive_learning_enabled=False)
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                        lambda _: SimpleNamespace(load_profile=AsyncMock(return_value={})))
    monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service",
                        lambda _: SimpleNamespace(is_enabled=lambda: False))
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: {})

    async def later(read_scope, classification=TASK):
        # Equal synthetic historical samples reveal only the scoped persisted
        # preference change. The actual router and model selector make the choice.
        completed = []

        def ledger_factory(_):
            g = StrategyPerformanceLedger(settings)
            monkeypatch.setattr(g, "_client", lambda: ScopedPlannerRead(database, read_scope, completed))

            async def equal_rank(org, keys, *, segment_key):
                assert (org, segment_key) == (read_scope.boundary.tenant_id, read_scope.segment_key)
                return [dict(strategy_key=k, decided_samples=5, win_rate=1.0, ucb_score=1.8) for k in keys]

            monkeypatch.setattr(g, "rank_strategies", equal_rank)
            return g

        monkeypatch.setattr("app.services.model_selector.get_strategy_performance_ledger", ledger_factory)
        router = IntelligenceRouter.__new__(IntelligenceRouter)
        router.settings, router._model_selector = settings, ModelSelector(settings)
        selection, _ = await router._select_model_and_overview(read_scope.boundary.tenant_id, classification)
        # The legacy ledger intentionally catches integration errors. Absence
        # must come from a successful scoped read, not a swallowed DB failure.
        assert len(completed) == 2 and all(s == read_scope for s, _ in completed)
        return selection["llm_tier"]

    assert await later(scope) == "standard"
    assert resolve(replace(observed, independently_verified=False)) is None
    assert resolve(eligible=replace(eligibility, consent=False)) is None
    chosen = resolve()
    assert chosen is not None and (chosen.decision_id, chosen.receipt_id) == ("d2", "r2")
    s = chosen.scope
    kwargs = dict(org=s.boundary.tenant_id, consumer=s.consumer, policy=s.policy_version,
                  segment=s.segment_key, strategy=chosen.selected_key)
    applied = apply(database, s.boundary.environment, evidence=chosen.evidence_id, **kwargs)
    assert applied["status"] == "applied"
    assert apply(database, s.boundary.environment, evidence=chosen.evidence_id, **kwargs)["status"] == "duplicate"
    assert read(database, "sandbox", strategy="llm:standard") is None
    assert await later(scope) == "fast"
    assert await later(replace(scope, boundary=Boundary(ORG, "pilot"))) == "standard"
    assert await later(replace(scope, boundary=Boundary(OTHER, "sandbox"))) == "standard"
    assert await later(replace(scope, policy_version="v3")) == "standard"
    assert await later(replace(scope, consumer="route-selector")) == "standard"
    assert await later(replace(scope, segment_key="sales:other_review"), {**TASK, "intent": "other_review"}) == "standard"
    assert rollback(database, "pilot", applied["history_id"], **kwargs) == "not_found"
    assert rollback(database, "sandbox", applied["history_id"], **kwargs) == "rolled_back"
    assert await later(scope) == "standard"
    assert apply(database, "sandbox", evidence=chosen.evidence_id, **kwargs)["status"] == "duplicate"
