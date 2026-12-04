"""NEXUS-LEARN-001: join verified ingestion to the next routing decision.

Synthetic source-of-record evidence and holdout scores; real PostgreSQL
learning state and application strategy selection. No provider or customer I/O.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.services.learning_signal_aggregator import LearningSignalAggregator
from app.services.strategy_performance_ledger import StrategyPerformanceLedger
from tests.db.pg_harness import requires_pg
from tests.db.test_nexus_versioned_strategy_learning_pg import ORG, OTHER, pg, rollback, state
from tests.services.test_nexus_outcome_provenance import Ledger, derived, source

pytestmark = requires_pg
DEFAULT, LEARNED = "route-baseline", "route-a"
SEGMENT = "sales"
# Predeclared later synthetic cases. Never used to seed the training ledger.
LATER_REWARDS = (
    {DEFAULT: 1, LEARNED: 1},
    {DEFAULT: 0, LEARNED: 1},
    {DEFAULT: 0, LEARNED: 1},
    {DEFAULT: 0, LEARNED: 0},
)


class ReadQuery:
    """Translate the small sync query surface to parameterized PostgreSQL reads."""

    def __init__(self, client, table):
        self.client = client
        self.table = table
        self.filters = []
        self.orders = []
        self.limit_value = None

    def select(self, columns):
        self.columns = [column.strip() for column in columns.split(",")]
        return self

    def eq(self, column, value):
        self.filters.append((column, sql.SQL("="), value))
        return self

    def gte(self, column, value):
        self.filters.append((column, sql.SQL(">="), value))
        return self

    def lte(self, column, value):
        self.filters.append((column, sql.SQL("<="), value))
        return self

    def order(self, column, *, desc=False):
        self.orders.append((column, desc))
        return self

    def limit(self, value):
        self.limit_value = value
        return self

    def execute(self):
        query = sql.SQL("SELECT {} FROM public.{} WHERE {}").format(
            sql.SQL(", ").join(map(sql.Identifier, self.columns)),
            sql.Identifier(self.table),
            sql.SQL(" AND ").join(
                sql.SQL("{} {} %s").format(sql.Identifier(column), operator)
                for column, operator, _ in self.filters
            ),
        )
        params = [value for _, _, value in self.filters]
        if self.orders:
            query += sql.SQL(" ORDER BY ") + sql.SQL(", ").join(
                sql.SQL("{} {}").format(sql.Identifier(column), sql.SQL("DESC" if desc else "ASC"))
                for column, desc in self.orders
            )
        if self.limit_value is not None:
            query += sql.SQL(" LIMIT %s")
            params.append(self.limit_value)
        with self.client.connect() as conn:
            return SimpleNamespace(data=conn.execute(query, params).fetchall())


class LocalLearningGateway:
    def __init__(self, database, sources):
        self.database = database
        self.sources = Ledger(sources)
        self.receipts = []

    def connect(self):
        return psycopg.connect(host=self.database.host, port=self.database.port, user="postgres",
                               dbname="postgres", row_factory=dict_row)

    def table(self, name):
        if name == "intelligence_outcome_events":
            return self.sources.table(name)
        assert name in {"strategy_performance_records", "nexus_strategy_learning_state", "organizations"}
        return ReadQuery(self, name)

    def rpc(self, name, params):
        assert name == "nexus_apply_verified_strategy"

        def execute():
            with self.connect() as conn:
                conn.execute("SET LOCAL ROLE service_role")
                row = conn.execute(
                    "SELECT public.nexus_apply_verified_strategy(%(p_org)s::uuid, %(p_segment)s, "
                    "%(p_strategy)s, %(p_source)s, %(p_polarity)s) AS receipt", params,
                ).fetchone()
                self.receipts.append(row["receipt"])
                return SimpleNamespace(data=row["receipt"])

        return SimpleNamespace(execute=execute)


@pytest.mark.asyncio
async def test_verified_learning_improves_later_fixture_and_rollback_restores_choice(pg, monkeypatch):
    successful = source(org=ORG, source_id="verified-training-win")
    negative = source(org=ORG, source_id="verified-training-loss", success=False)
    acceptance_only = source(org=ORG, source_id="provider-accepted-only")
    acceptance_only["metadata"]["source_of_record_verified"] = False
    sources = [successful, negative, acceptance_only]
    gateway = LocalLearningGateway(pg, sources)
    with gateway.connect() as conn:
        # Equal decided evidence isolates the effect of the verified learning update.
        for strategy in (DEFAULT, LEARNED):
            conn.execute(
                "INSERT INTO public.strategy_performance_records "
                "(org_id, strategy_key, segment_key, outcome_polarity) "
                "SELECT %s, %s, %s, 'win' FROM generate_series(1, 5)",
                (ORG, strategy, SEGMENT),
            )
    settings = SimpleNamespace()
    aggregator = LearningSignalAggregator(settings)
    monkeypatch.setattr(aggregator, "_client", lambda: gateway)
    profile = SimpleNamespace(load_profile=AsyncMock(return_value={"segments": {
        SEGMENT: {"strategy_weights": {LEARNED: 0.95}},
    }}))
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service", lambda _: profile)

    async def decide(org=ORG, segment=SEGMENT):
        # Use a fresh ledger and SQL connection for each later decision.
        ledger = StrategyPerformanceLedger(settings)
        monkeypatch.setattr(ledger, "_client", lambda: LocalLearningGateway(pg, sources))
        return await ledger.choose_preferred_strategy(org, DEFAULT, [DEFAULT, LEARNED], segment_key=segment)

    def score(selection):
        return sum(case[selection["selected_key"]] for case in LATER_REWARDS)

    baseline = await decide()
    assert baseline["selected_key"] == DEFAULT
    await aggregator.ingest_outcome_event(derived(acceptance_only))
    await aggregator.ingest_outcome_event({**derived(successful), "org_id": OTHER})
    assert gateway.receipts == []

    verified = derived(successful)
    await aggregator.ingest_outcome_event(verified)
    await aggregator.ingest_outcome_event(verified)
    assert [r["status"] for r in gateway.receipts] == ["applied", "duplicate"]
    assert state(pg) == {"version": 1, "weight": 1.05}
    later = await decide()
    assert later["selected_key"] == LEARNED
    assert later["reason"] == "ledger_ucb_v2"
    assert later["stats"]["weighted_ucb_score"] == round(later["stats"]["ucb_score"] * 1.05, 4)
    assert (score(baseline), score(later)) == (1, 3)
    assert (await decide(org=OTHER))["selected_key"] == DEFAULT
    assert (await decide(segment="operations"))["selected_key"] == DEFAULT

    assert rollback(pg, gateway.receipts[0]["history_id"], 1)["status"] == "rolled_back"
    assert state(pg) == {"version": 2, "weight": 1.0}
    assert (await decide())["selected_key"] == DEFAULT
    await aggregator.ingest_outcome_event(derived(negative))
    assert gateway.receipts[-1]["status"] == "applied"
    assert state(pg) == {"version": 3, "weight": 0.95}
    assert (await decide())["selected_key"] == DEFAULT


@pytest.mark.asyncio
async def test_ranking_ignores_future_and_stale_strategy_records(pg, monkeypatch):
    """Real PostgreSQL time-window reads, not a stubbed ranking or quality claim."""
    gateway = LocalLearningGateway(pg, [])
    with gateway.connect() as conn:
        conn.execute(
            "INSERT INTO public.strategy_performance_records "
            "(org_id, strategy_key, segment_key, outcome_polarity, created_at) "
            "SELECT %s, %s, %s, 'win', now() + interval '1 day' "
            "FROM generate_series(1, 24)",
            (ORG, LEARNED, SEGMENT),
        )
        conn.execute(
            "INSERT INTO public.strategy_performance_records "
            "(org_id, strategy_key, segment_key, outcome_polarity, created_at) VALUES "
            "(%s, %s, %s, 'win', now() - interval '31 days'), "
            "(%s, %s, %s, 'loss', now() - interval '1 day'), "
            "(%s, %s, %s, 'win', now() - interval '1 day')",
            (ORG, LEARNED, SEGMENT, ORG, LEARNED, SEGMENT, ORG, DEFAULT, SEGMENT),
        )
    ledger = StrategyPerformanceLedger(SimpleNamespace())
    monkeypatch.setattr(ledger, "_client", lambda: gateway)
    ranked = await ledger.rank_strategies(ORG, [LEARNED, DEFAULT], segment_key=SEGMENT)
    assert [entry["strategy_key"] for entry in ranked] == [DEFAULT, LEARNED]
    assert (ranked[0]["wins"], ranked[0]["losses"]) == (1, 0)
    assert (ranked[1]["wins"], ranked[1]["losses"], ranked[1]["sample_size"]) == (0, 1, 1)


@pytest.mark.asyncio
async def test_ranking_rejects_invalid_persisted_strategy_weights(pg, monkeypatch):
    """Read real legacy JSONB and evidence rows through the active selector."""
    from app.services.org_learning_profile_service import OrgLearningProfileService

    gateway = LocalLearningGateway(pg, [])
    with gateway.connect() as conn:
        conn.execute("ALTER TABLE public.organizations ADD COLUMN settings jsonb NOT NULL DEFAULT '{}'::jsonb")
        for strategy in (DEFAULT, LEARNED):
            conn.execute(
                "INSERT INTO public.strategy_performance_records "
                "(org_id, strategy_key, segment_key, outcome_polarity) "
                "SELECT %s, %s, %s, 'win' FROM generate_series(1, 5)",
                (ORG, strategy, SEGMENT),
            )
    settings = SimpleNamespace()
    profile = OrgLearningProfileService(settings)
    monkeypatch.setattr(profile, "_client", lambda: gateway)
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service", lambda _: profile)
    ledger = StrategyPerformanceLedger(settings)
    monkeypatch.setattr(ledger, "_client", lambda: gateway)

    async def decide(weights):
        with gateway.connect() as conn:
            conn.execute(
                "UPDATE public.organizations SET settings = %s WHERE id = %s",
                (Jsonb({"learning_profile": {"segments": {SEGMENT: {"strategy_weights": weights}}}}), ORG),
            )
        return await ledger.choose_preferred_strategy(ORG, DEFAULT, [DEFAULT, LEARNED], segment_key=SEGMENT)

    for invalid in (float("inf"), float("nan"), 100, 0, False, None, "bad"):
        # JSONB uses strings for nonfinite values; numeric PostgreSQL input
        # cannot represent these as normal versioned weights.
        encoded = str(invalid) if isinstance(invalid, float) else invalid
        assert (await decide({LEARNED: encoded}))["selected_key"] == DEFAULT
    blocked_default = await decide({DEFAULT: False, LEARNED: 1.05})
    assert blocked_default["selected_key"] == DEFAULT
    assert blocked_default["reason"] == "default_invalid_strategy_profile"
    blocked_profile = await decide(["malformed"])
    assert blocked_profile["selected_key"] == DEFAULT
    assert blocked_profile["reason"] == "default_invalid_strategy_profile"
    assert (await decide({LEARNED: 1.05}))["selected_key"] == LEARNED


@pytest.mark.asyncio
async def test_ranking_caps_to_latest_rows_with_stable_time_ties(pg, monkeypatch):
    """The real PostgreSQL query keeps the newest capped window, not heap order."""
    class HeapScanGateway(LocalLearningGateway):
        def connect(self):
            conn = super().connect()
            try:
                # The predecessor must not pass accidentally via an index plan.
                conn.execute("SET enable_indexscan TO off")
                conn.execute("SET enable_indexonlyscan TO off")
                conn.execute("SET enable_bitmapscan TO off")
            except BaseException:
                conn.close()
                raise
            return conn

    gateway = HeapScanGateway(pg, [])
    with gateway.connect() as conn:
        conn.execute(
            "INSERT INTO public.strategy_performance_records "
            "(org_id, strategy_key, segment_key, outcome_polarity, created_at) "
            "SELECT %s, %s, %s, 'win', now() - interval '5 days' FROM generate_series(1, 5000)",
            (ORG, LEARNED, SEGMENT),
        )
        conn.execute(
            "INSERT INTO public.strategy_performance_records "
            "(id, org_id, strategy_key, segment_key, outcome_polarity, created_at) VALUES "
            "('00000000-0000-0000-0000-000000000001', %s, %s, %s, 'win', now() - interval '1 day')",
            (ORG, LEARNED, SEGMENT),
        )
        conn.execute(
            "INSERT INTO public.strategy_performance_records "
            "(id, org_id, strategy_key, segment_key, outcome_polarity, created_at) "
            "SELECT ('00000000-0000-0000-0000-' || lpad(to_hex(n + 1), 12, '0'))::uuid, "
            "%s, %s, %s, 'loss', now() - interval '1 day' "
            "FROM generate_series(1, 5000) AS g(n)",
            (ORG, LEARNED, SEGMENT),
        )
        conn.execute(
            "INSERT INTO public.strategy_performance_records "
            "(org_id, strategy_key, segment_key, outcome_polarity, created_at) "
            "VALUES (%s, %s, %s, 'win', now() - interval '1 day')",
            (ORG, DEFAULT, SEGMENT),
        )
    ledger = StrategyPerformanceLedger(SimpleNamespace())
    monkeypatch.setattr(ledger, "_client", lambda: gateway)
    ranked = await ledger.rank_strategies(ORG, [LEARNED, DEFAULT], segment_key=SEGMENT)
    assert [entry["strategy_key"] for entry in ranked] == [DEFAULT, LEARNED]
    assert (ranked[1]["sample_size"], ranked[1]["wins"], ranked[1]["losses"]) == (5000, 0, 5000)


@pytest.mark.asyncio
async def test_ranking_falls_back_when_cluster_default_has_no_measured_comparator(pg, monkeypatch):
    """One measured challenger must not bypass a measured base policy."""
    from app.services.org_learning_profile_service import OrgLearningProfileService

    cluster = f"cluster:fixture:{SEGMENT}"
    gateway = LocalLearningGateway(pg, [])
    with gateway.connect() as conn:
        conn.execute("ALTER TABLE public.organizations ADD COLUMN settings jsonb NOT NULL DEFAULT '{}'::jsonb")
        for strategy, segment, polarity, samples in (
            (DEFAULT, SEGMENT, "win", 5),
            (LEARNED, SEGMENT, "loss", 5),
            (LEARNED, cluster, "win", 5),
            (DEFAULT, cluster, "neutral", 5),
        ):
            conn.execute(
                "INSERT INTO public.strategy_performance_records "
                "(org_id, strategy_key, segment_key, outcome_polarity) "
                "SELECT %s, %s, %s, %s FROM generate_series(1, %s)",
                (ORG, strategy, segment, polarity, samples),
            )
    settings = SimpleNamespace()
    profile = OrgLearningProfileService(settings)
    monkeypatch.setattr(profile, "_client", lambda: gateway)
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service", lambda _: profile)
    ledger = StrategyPerformanceLedger(settings)
    monkeypatch.setattr(ledger, "_client", lambda: gateway)

    async def decide():
        return await ledger.choose_preferred_strategy(ORG, DEFAULT, [DEFAULT, LEARNED], segment_key=cluster)

    fallback = await decide()
    assert fallback["selected_key"] == DEFAULT
    assert fallback["segment_key"] == SEGMENT
    assert fallback["fallback_from_segment"] == cluster
    with gateway.connect() as conn:
        conn.execute(
            "INSERT INTO public.strategy_performance_records "
            "(org_id, strategy_key, segment_key, outcome_polarity) "
            "SELECT %s, %s, %s, 'loss' FROM generate_series(1, 5)",
            (ORG, DEFAULT, cluster),
        )
    measured = await decide()
    assert measured["selected_key"] == LEARNED
    assert measured["reason"] == "ledger_ucb_v3"
    assert measured["segment_key_used"] == cluster
