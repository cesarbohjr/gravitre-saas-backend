"""Read the actual Nexus page projection from a disposable Core database."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.services import intelligence_projection_service as projection
from tests.db.test_core_durable_outcome_pg import MIGRATIONS, SCHEMA, SEED, SETUP, pg_cluster, requires_pg


ORG, ENV, EFFECT, REPLACEMENT = (str(UUID(int=n)) for n in (1, 2, 36, 55))


class ProjectionTable:
    """Select-only transport; all filtering, limits, and sorting happen in Postgres."""

    def __init__(self, connection, name, *, after_count=None):
        assert name in {"environments", "workflow_runs", "intelligence_outcome_events"}
        self.connection = connection
        self.name = name
        self.after_count = after_count
        self.predicates = []
        self.params = []
        self.orders = []
        self.maximum = None
        self.count = None

    def select(self, columns, count=None, head=False):
        self.columns = sql.SQL(",").join(sql.Identifier(c) for c in columns.split(","))
        self.count = count
        self.head = head
        return self

    def _where(self, column, predicate, *params):
        self.predicates.append(sql.SQL("{} ").format(sql.Identifier(column)) + sql.SQL(predicate))
        self.params.extend(params)
        return self

    def eq(self, column, value):
        return self._where(column, "= %s", value)

    def gte(self, column, value):
        return self._where(column, ">= %s", value)

    def lte(self, column, value):
        return self._where(column, "<= %s", value)

    def in_(self, column, values):
        return self._where(column, "IN (" + ",".join(["%s"] * len(values)) + ")", *values)

    def order(self, column, desc=False):
        self.orders.append(sql.Identifier(column) + sql.SQL(" DESC" if desc else " ASC"))
        return self

    def limit(self, limit):
        self.maximum = limit
        return self

    def execute(self):
        statement = sql.SQL("SELECT {} FROM {}").format(self.columns, sql.Identifier("public", self.name))
        params = list(self.params)
        if self.predicates:
            statement += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(self.predicates)
        if self.orders:
            statement += sql.SQL(" ORDER BY ") + sql.SQL(",").join(self.orders)
        if self.maximum is not None:
            statement += sql.SQL(" LIMIT %s")
            params.append(self.maximum)
        data = [{k: str(v) if isinstance(v, UUID) else v for k, v in r.items()}
                for r in self.connection.execute(statement, params).fetchall()]
        if self.head and self.after_count is not None:
            self.after_count()
        return SimpleNamespace(data=[] if self.head else data, count=len(data) if self.count == "exact" else None)


class ProjectionClient:
    def __init__(self, connection):
        self.connection = connection
        self.after_readback = None
        self.after_count = None

    def table(self, name):
        return ProjectionTable(self.connection, name, after_count=self.after_count)

    def rpc(self, name, params):
        assert name == "read_core_durable_outcome"

        def execute():
            row = self.connection.execute(
                "SELECT public.read_core_durable_outcome(%s,%s,%s,%s) AS data",
                tuple(params[k] for k in ("p_org_id", "p_environment_id", "p_environment", "p_run_id")),
            ).fetchone()
            if self.after_readback is not None:
                self.after_readback()
            return SimpleNamespace(data=row["data"])

        return SimpleNamespace(execute=execute)


@requires_pg
@pytest.mark.asyncio
async def test_page_outcomes_require_current_unambiguous_core_evidence(monkeypatch):
    ownership = (MIGRATIONS / "20261203015800_nexus_trusted_outcome_consent.sql").read_text()
    names = [
        "20260701170000_intelligence_outcome_events.sql",
        "20261203003051_core_governed_decision_link.sql",
        "20261203005517_nexus_durable_core_handoff.sql",
        "20261205003800_core_pin_exact_decision_read_to_run.sql",
    ]
    with pg_cluster(
        SCHEMA, *( (MIGRATIONS / name).read_text() for name in names ),
        ownership.split("CREATE FUNCTION", 1)[0], SEED, SETUP,
        (MIGRATIONS / "20261205005200_core_scoped_durable_outcome_read.sql").read_text(),
        "ALTER TABLE public.workflow_runs ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();",
    ) as pg, psycopg.connect(
        host=pg.host, port=pg.port, user="postgres", dbname="postgres",
        autocommit=True, row_factory=dict_row,
    ) as connection:
        connection.execute("SELECT set_config('request.jwt.claim.role','service_role',false)")
        client = ProjectionClient(connection)
        monkeypatch.setattr(projection, "get_supabase_client", lambda _: client)
        monkeypatch.setattr(projection, "load_canonical_agents", lambda *a, **kw: ([], []))
        monkeypatch.setattr(projection, "list_swarm_runs", lambda *a, **kw: [])
        monkeypatch.setattr(projection, "get_memory_promotion_service",
                            lambda _: SimpleNamespace(list_candidates=lambda *a, **kw: {}))
        for getter, name in [
            ("get_knowledge_graph_service", "get_admin_summary"),
            ("get_business_signals_engine", "collect_signals"),
            ("get_training_signal_service", "get_training_readiness"),
        ]:
            stub = SimpleNamespace(**{name: AsyncMock(return_value={})})
            monkeypatch.setattr(projection, getter, lambda *a, stub=stub: stub)

        async def inline_read(callback):
            return callback()

        monkeypatch.setattr(projection, "run_io", inline_read)
        service = projection.IntelligenceProjectionService()

        def insert_run(n, env, org, name, status, approval_status, run_type="execute"):
            connection.execute(
                """INSERT INTO public.workflow_runs
                   (id, org_id, environment, environment_id, workflow_id, workflow_version_id,
                    run_hash, status, run_type, approval_status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                tuple(str(v) if isinstance(v, UUID) else v for v in
                      (UUID(int=n),org,name,env,UUID(int=5),UUID(int=6),str(n),status,run_type,approval_status)),
            )

        insert_run(60, str(UUID(int=3)), ORG, "spare", "pending_approval", "pending_approval")
        insert_run(61, ENV, ORG, "qa", "pending_approval", "rejected")
        insert_run(62, ENV, ORG, "qa", "running", None, "preview")
        insert_run(63, ENV, str(UUID(int=99)), "qa", "running", None)

        async def workload(waiting, running):
            context, _ = await read()
            assert context.metrics.execution["scopedWorkflowApprovals"] == waiting
            assert context.metrics.execution["scopedRunningWorkflows"] == running
            return context

        async def read():
            context = await service.build_page_context(ORG, environment_name="qa", active_lens="improves")
            results = [s for path in context.outcomePaths for s in path.steps if s.kind == "outcome" and s.present]
            return context, results

        async def absent():
            context, results = await read()
            assert context.metrics.outcomes["measuredOutcomes"] == 0
            assert "NO_OUTCOME_ATTRIBUTION" in context.qualityFlags
            assert not results

        initial = await workload(0, 0)
        assert initial.metrics.execution["awaitingApproval"] == 1  # Legacy number unchanged.
        insert_run(64, ENV, ORG, "qa", "pending_approval", "pending_approval")
        insert_run(65, ENV, ORG, "qa", "running", None)
        await workload(1, 1)  # A warm cache must not hide a newly pending or running job.
        await absent()  # Dispatch and the legacy measurement do not count.
        connection.execute("SELECT public.fixture_effect(%s,'VERIFIED FAILURE',0)", (EFFECT,))
        connection.execute("SELECT public.fixture_effect(%s,'VERIFIED SUCCESS',3600)", (str(UUID(int=37)),))
        context, results = await read()
        assert context.metrics.outcomes["measuredOutcomes"] == 1
        assert [(s.sourceRecordId, s.label) for s in results] == [(EFFECT, "Business Metric Declined")]

        def add_ambiguous_environment():
            connection.execute(
                "INSERT INTO public.environments VALUES (%s,%s,'qa',true)", (REPLACEMENT, ORG),
            )

        client.after_readback = add_ambiguous_environment
        await absent()  # A same-name identity appeared after the RPC while the original stayed active.
        client.after_readback = None
        await workload(None, None)  # Ambiguity is unavailable, not an authoritative zero.
        await absent()  # An ambiguous registry never selects either candidate.
        connection.execute("UPDATE public.environments SET is_active=false WHERE id=%s", (ENV,))
        await workload(0, 0)  # No historical workflow counts follow the replaced identity.
        await absent()  # The replacement cannot inherit prior evidence, including via the page cache.

        def restore_original_during_count():
            connection.execute("UPDATE public.environments SET is_active=true WHERE id=%s", (ENV,))
            client.after_count = None

        client.after_count = restore_original_during_count
        await workload(None, None)  # Identity became ambiguous after the count was read.
