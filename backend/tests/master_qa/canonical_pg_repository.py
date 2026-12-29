"""Disposable canonical workflow persistence harness.

The SQL backend is actual local PostgreSQL; only the Supabase PostgREST
transport is replaced with a narrow psycopg table client. Production repository
functions remain unpatched. This is an offline test harness, never a provider.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster
from tests.db.test_domain_event_outbox_pg import (
    BOOTSTRAP_SQL, MIGRATION, CLAIM_TYPES_MIGRATION, ORG, USER,
)

# Contract projection tables shared by disposable canonical lifecycle fixtures.
CANONICAL_PROJECTION_SCHEMA = """
CREATE TABLE public.workflows (
 id uuid PRIMARY KEY, org_id uuid NOT NULL, name text
);
CREATE TABLE public.workflow_defs (
 id uuid PRIMARY KEY, org_id uuid NOT NULL, name text
);
CREATE TABLE public.runs (
 id uuid PRIMARY KEY, org_id uuid NOT NULL, workflow_id uuid,
 workflow_name text, status text, trigger text, approval_status text,
 started_at timestamptz, completed_at timestamptz, duration_ms integer,
 error_message text, metadata jsonb, updated_at timestamptz
);
CREATE TABLE public.run_steps (
 id uuid PRIMARY KEY, org_id uuid NOT NULL, run_id uuid NOT NULL,
 name text, status text, order_index integer, started_at timestamptz,
 completed_at timestamptz, duration_ms integer, logs text[],
 metadata jsonb, updated_at timestamptz
);
"""

# Add legacy columns required by production create_execute_run, plus the
# canonical run / step mirrors written by schema_sync. No production migrations
# are applied or changed here. The real outbox migrations run unchanged.
CANONICAL_SCHEMA = """
ALTER TABLE public.workflow_runs
 ADD COLUMN run_type text,
 ADD COLUMN triggered_by text,
 ADD COLUMN definition_snapshot jsonb,
 ADD COLUMN run_hash text,
 ADD COLUMN required_approvals integer,
 ADD COLUMN approver_roles jsonb,
 ADD COLUMN environment text DEFAULT 'synthetic',
 ADD COLUMN trigger_type text,
 ADD COLUMN approval_status text,
 ADD COLUMN workflow_version_id uuid,
 ADD COLUMN started_at timestamptz,
 ADD COLUMN duration_ms integer,
 ADD COLUMN error_message text;
CREATE TABLE public.workflow_steps (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 org_id uuid NOT NULL,
 run_id uuid NOT NULL REFERENCES public.workflow_runs(id) ON DELETE CASCADE,
 step_id text NOT NULL,
 step_index integer NOT NULL,
 step_name text,
 step_type text,
 status text NOT NULL,
 output_snapshot jsonb,
 input_snapshot jsonb,
 logs text,
 error_code text,
 error_message text,
 is_retryable boolean DEFAULT false,
 started_at timestamptz,
 completed_at timestamptz
);
CREATE TABLE public.run_approvals (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 org_id uuid NOT NULL,
 run_id uuid NOT NULL REFERENCES public.workflow_runs(id) ON DELETE CASCADE,
 approver_id text NOT NULL,
 status text NOT NULL,
 comment text,
 UNIQUE(run_id,approver_id)
);
CREATE TABLE public.play_runs (
 id uuid PRIMARY KEY, org_id uuid NOT NULL,
 installation_id text, play_key text, play_version text,
 operating_mode text, trigger_type text, status text,
 workflow_run_ids jsonb, created_by text,
 started_at timestamptz, metadata jsonb
);
""" + CANONICAL_PROJECTION_SCHEMA

def _serializable(value):
    if isinstance(value, (UUID, datetime, date)):
        return str(value)
    if isinstance(value, dict):
        return {k: _serializable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_serializable(v) for v in value]
    return value


def _bind(value):
    return Jsonb(value) if isinstance(value, (dict, list)) else value


@dataclass
class Response:
    data: list[dict]


class PgTable:
    def __init__(self, pg, name):
        assert name in {
            "workflow_runs", "workflow_steps", "run_approvals", "play_runs",
            "workflows", "workflow_defs", "runs", "run_steps",
            "play_installations", "agent_action_outcomes", "audit_logs", "audit_events",
            "notifications", "intelligence_outcome_events", "agent_execution_interrupts", "agent_jobs",
            # Read by the run dispatch authority before an approved write is sent (CH-73).
            "approval_policies",
        }, name
        self.pg = pg
        self.name = name
        self.verb = "select"
        self.columns = "*"
        self.filters = []
        self.null_filters = []
        self.any_filters = []
        self.payload = None
        self.limit_n = None
        self.order_col = None
        self.order_desc = False
        self.conflict = "id"
        self.ignore_duplicates = False

    def select(self, columns="*"):
        self.verb, self.columns = "select", columns
        return self

    def insert(self, payload):
        self.verb, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.verb, self.payload = "update", payload
        return self

    def upsert(self, payload, on_conflict="id", ignore_duplicates=False):
        self.verb, self.payload, self.conflict = "upsert", payload, on_conflict
        self.ignore_duplicates = ignore_duplicates
        return self

    def eq(self, name, value):
        self.filters.append((name, value))
        return self

    def in_(self, name, values):
        self.any_filters.append((name, list(values)))
        return self

    def is_(self, name, value):
        # Only ``IS NULL`` is used (an org-wide default policy row).
        assert value is None or str(value).lower() == "null", value
        self.null_filters.append(name)
        return self

    def limit(self, n):
        self.limit_n = n
        return self

    def order(self, column, desc=False):
        self.order_col, self.order_desc = column, desc
        return self

    def execute(self):
        table = sql.Identifier("public", self.name)
        args = []
        if self.verb == "select":
            # Supabase .select accepts comma separated names, not raw SQL.
            cols = sql.SQL("*") if self.columns == "*" else sql.SQL(",").join(
                sql.Identifier(x.strip()) for x in self.columns.split(","))
            stmt = sql.SQL("SELECT {} FROM {}").format(cols, table)
        elif self.verb in {"insert", "upsert"}:
            records = self.payload if isinstance(self.payload, list) else [self.payload]
            if not records:
                return Response([])
            cols = list(records[0])
            placeholders = sql.SQL(",").join(
                sql.SQL("(") + sql.SQL(",").join(sql.Placeholder() for _ in cols) + sql.SQL(")")
                for _ in records)
            stmt = sql.SQL("INSERT INTO {} ({}) VALUES {}").format(
                table, sql.SQL(",").join(map(sql.Identifier, cols)), placeholders)
            args = [_bind(record.get(k)) for record in records for k in cols]
            if self.verb == "upsert":
                updates = sql.SQL(",").join(
                    sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(k), sql.Identifier(k))
                    for k in cols if k != self.conflict)
                if self.ignore_duplicates:
                    stmt += sql.SQL(" ON CONFLICT ({}) DO NOTHING").format(sql.Identifier(self.conflict))
                else:
                    stmt += sql.SQL(" ON CONFLICT ({}) DO UPDATE SET {}").format(
                        sql.Identifier(self.conflict), updates)
            stmt += sql.SQL(" RETURNING *")
        elif self.verb == "update":
            stmt = sql.SQL("UPDATE {} SET {}").format(
                table, sql.SQL(",").join(
                    sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder())
                    for k in self.payload))
            args = [_bind(v) for v in self.payload.values()]
        else:
            raise AssertionError(self.verb)
        if self.filters:
            stmt += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(
                sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder())
                for k, _ in self.filters)
            args.extend(_bind(v) for _, v in self.filters)
        if self.null_filters:
            stmt += sql.SQL(" AND " if self.filters else " WHERE ") + sql.SQL(" AND ").join(
                sql.SQL("{} IS NULL").format(sql.Identifier(k)) for k in self.null_filters)
        for name, values in self.any_filters:
            stmt += sql.SQL(" AND " if args and (self.filters or self.null_filters) else " WHERE ") + sql.SQL("{} = ANY({})").format(
                sql.Identifier(name), sql.Placeholder())
            args.append(values)
        if self.order_col and self.verb == "select":
            stmt += sql.SQL(" ORDER BY {} {}").format(
                sql.Identifier(self.order_col),
                sql.SQL("DESC" if self.order_desc else "ASC"))
        if self.limit_n and self.verb == "select":
            stmt += sql.SQL(" LIMIT {}").format(sql.Placeholder())
            args.append(self.limit_n)
        if self.verb == "update":
            stmt += sql.SQL(" RETURNING *")
        with psycopg.connect(
            host=self.pg.host, port=self.pg.port, dbname="postgres", user="postgres",
            row_factory=dict_row,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(stmt, args)
                result = [_serializable(row) for row in cur.fetchall()]
        return Response(result)


class PgRepositoryClient:
    def __init__(self, pg):
        self.pg = pg

    def table(self, name):
        return PgTable(self.pg, name)

    def rpc(self, name, params):
        # Only recovery SQL functions used by offline acceptance are exposed.
        commands = {
            "create_assignment_tracking_job": (
                "SELECT public.create_assignment_tracking_job(%s)", ("p_job",), False),
            "refresh_workflow_run_projection": (
                "SELECT public.refresh_workflow_run_projection(%s)", ("p_run_id",), False),
            "persist_workflow_run_outcome": (
                "SELECT public.persist_workflow_run_outcome(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_run_id", "p_org_id", "p_status", "p_patch", "p_completed_at",
                 "p_error_message", "p_approval_status", "p_completion_proven", "p_actor_id"), False),
            "checkpoint_workflow_run_outcome": (
                "SELECT public.checkpoint_workflow_run_outcome(%s,%s,%s,%s,%s,%s)",
                ("p_run_id", "p_org_id", "p_status", "p_receipt", "p_finalize", "p_actor_required"), False),
            "merge_workflow_run_parameters": (
                "SELECT public.merge_workflow_run_parameters(%s,%s)",
                ("p_run_id", "p_patch"), False),
            "journal_graph_dispatch": (
                "SELECT public.journal_graph_dispatch(%s,%s,%s,%s,%s,%s)",
                ("p_run_id", "p_org_id", "p_step_uuid", "p_input_snapshot",
                 "p_checkpoint", "p_recovery_token"), False),
            "claim_stale_graph_recovery": (
                "SELECT coalesce(json_agg(q),'[]'::json) "
                "FROM public.claim_stale_graph_recovery(%s,%s,%s) q",
                ("p_owner", "p_stale_seconds", "p_lease_seconds"), True),
            "assert_graph_recovery_lease": (
                "SELECT public.assert_graph_recovery_lease(%s,%s)",
                ("p_run_id", "p_token"), False),
            "graph_recovery_lease_active": (
                "SELECT public.graph_recovery_lease_active(%s)",
                ("p_run_id",), False),
            "renew_graph_recovery_lease": (
                "SELECT public.renew_graph_recovery_lease(%s,%s,%s)",
                ("p_run_id", "p_token", "p_seconds"), False),
            "release_graph_recovery_lease": (
                "SELECT public.release_graph_recovery_lease(%s,%s)",
                ("p_run_id", "p_token"), False),
        }
        query, keys, is_collection = commands[name]
        pg = self.pg

        class Call:
            def execute(self):
                with psycopg.connect(
                    host=pg.host, port=pg.port, dbname="postgres",
                    user="postgres", row_factory=dict_row,
                ) as conn:
                    with conn.cursor() as cur:
                        cur.execute(query, tuple(_bind(params[k]) for k in keys))
                        record = cur.fetchone()
                value = next(iter(record.values()))
                return Response(value if is_collection else value)

        return Call()


from contextlib import contextmanager
import subprocess


@contextmanager
def canonical_pg_cluster():
    try:
        with pg_cluster(
            BOOTSTRAP_SQL,
            CANONICAL_SCHEMA,
            MIGRATION.read_text(),
            CLAIM_TYPES_MIGRATION.read_text(),
            (MIGRATIONS / "20261107235500_p27_graph_recovery_leases.sql").read_text(),
            (MIGRATIONS / "20261116160849_atomic_workflow_run_parameters.sql").read_text(),
            (MIGRATIONS / "20261116161807_atomic_outcome_and_monotonic_receipts.sql").read_text(),
            (MIGRATIONS / "20261116164627_atomic_run_projection_refresh.sql").read_text(),
            # The graph lease scope must be checked against the real receipt table.
            "CREATE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE AS "
            "$$ SELECT nullif(current_setting('request.jwt.claim.role',true),'') $$;",
            (MIGRATIONS / "20261016032018_write_invoke_idempotency.sql").read_text(),
            (MIGRATIONS / "20261016032029_write_invoke_idempotency_grants.sql").read_text(),
            (MIGRATIONS / "20261102095000_autonomous_atomic_write_claim.sql").read_text(),
            (MIGRATIONS / "20261118030000_write_recovery_context.sql").read_text(),
            (MIGRATIONS / "20261128150000_run_write_dispatch_commit.sql").read_text(),
            # The dispatch commit as it ships: the N4 authority fence replaces the function above.
            (MIGRATIONS / "20261218090000_run_write_dispatch_authority_fence.sql").read_text(),
            (MIGRATIONS / "20261215200000_graph_recovery_owner_fence.sql").read_text(),
        ) as server:
            yield server
    except subprocess.CalledProcessError as exc:
        # The base PG harness captures stderr; surface PostgreSQL's precise
        # migration error instead of an opaque exit status 3 in CI.
        raise AssertionError(
            f"Disposable PostgreSQL SQL error: {exc.stderr or exc.output}"
        ) from exc
