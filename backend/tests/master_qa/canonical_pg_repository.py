"""Disposable canonical workflow persistence harness.

The SQL backend is actual local PostgreSQL; only the Supabase PostgREST
transport is replaced with a narrow psycopg table client. Production repository
functions remain unpatched. This is an offline test harness, never a provider.
"""
from __future__ import annotations

from contextlib import nullcontext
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
CREATE TABLE public.play_runs (
 id uuid PRIMARY KEY, org_id uuid NOT NULL,
 installation_id text, play_key text, play_version text,
 operating_mode text, trigger_type text, status text,
 workflow_run_ids jsonb, created_by text,
 started_at timestamptz, metadata jsonb
);
CREATE TABLE public.run_steps (
 id uuid PRIMARY KEY, org_id uuid NOT NULL, run_id uuid NOT NULL,
 name text, status text, order_index integer, started_at timestamptz,
 completed_at timestamptz, duration_ms integer, logs text[],
 metadata jsonb, updated_at timestamptz
);
"""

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
    def __init__(self, pg, name, *, connection=None):
        assert name in {
            "workflow_runs", "workflow_steps", "run_approvals", "play_runs",
            "workflows", "workflow_defs", "runs", "run_steps",
            "play_installations", "agent_action_outcomes", "audit_logs", "audit_events",
            "notifications", "intelligence_outcome_events", "write_invoke_idempotency", "agent_execution_interrupts", "agent_jobs", "environments", "goals", "org_metric_definitions", "model_calls",
        }, name
        self.pg = pg
        self.connection = connection
        self.name = name
        self.verb = "select"
        self.columns = "*"
        self.filters = []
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
            def filter_column(key):
                if key == "parameters->play->>run_id":
                    return sql.SQL("parameters -> 'play' ->> 'run_id'")
                if key.startswith("metadata->>"):
                    _, field = key.split("->>", 1)
                    return sql.SQL("{} ->> {}").format(sql.Identifier("metadata"), sql.Literal(field))
                return sql.Identifier(key)
            stmt += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(
                sql.SQL("{} = {}").format(filter_column(k), sql.Placeholder())
                for k, _ in self.filters)
            args.extend(_bind(v) for _, v in self.filters)
        if self.order_col and self.verb == "select":
            stmt += sql.SQL(" ORDER BY {} {}").format(
                sql.Identifier(self.order_col),
                sql.SQL("DESC" if self.order_desc else "ASC"))
        if self.limit_n and self.verb == "select":
            stmt += sql.SQL(" LIMIT {}").format(sql.Placeholder())
            args.append(self.limit_n)
        if self.verb == "update":
            stmt += sql.SQL(" RETURNING *")
        transaction = nullcontext(self.connection) if self.connection is not None else psycopg.connect(
            host=self.pg.host, port=self.pg.port, dbname="postgres", user="postgres",
            row_factory=dict_row,
        )
        with transaction as conn:
            with conn.cursor(row_factory=dict_row) as cur:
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
            "append_core_partial_play_outcome": (
                "SELECT public.append_core_partial_play_outcome(%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment_id", "p_run_id", "p_step_id", "p_outcome_id",
                 "p_action", "p_entity_type", "p_entity_id"), False),
            "record_nexus_trusted_play_action": (
                "SELECT public.record_nexus_trusted_play_action(%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment_id", "p_environment", "p_receipt_id",
                 "p_action", "p_candidates"), False),
            "admit_nexus_verified_receipt_evidence": (
                "SELECT public.admit_nexus_verified_receipt_evidence(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment_id", "p_environment", "p_consumer", "p_policy_version",
                 "p_segment_key", "p_selected_key", "p_receipt_id", "p_measured_id"), False),
            "attest_nexus_moderated_model_call": (
                "SELECT public.attest_nexus_moderated_model_call(%s,%s,%s,%s,%s,%s)",
                ("p_model_call_id", "p_org_id", "p_environment_id", "p_decision_id", "p_model", "p_provider"), False),
            "register_nexus_observed_handoff": (
                "SELECT public.register_nexus_observed_handoff(" + ",".join(["%s"] * 15) + ")",
                ("p_org_id", "p_environment_id", "p_environment", "p_run_id", "p_step_row_id",
                 "p_action_key", "p_decision_id", "p_consumer", "p_policy_version", "p_segment_key",
                 "p_selected_key", "p_model_call_id", "p_model", "p_provider", "p_recommendation_id"), False),
            "register_nexus_consented_handoff": (
                "SELECT public.register_nexus_consented_handoff(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment_id", "p_environment", "p_run_id", "p_step_row_id",
                 "p_action_key", "p_decision_id", "p_consumer", "p_policy_version", "p_segment_key",
                 "p_selected_key"), False),
            "register_core_planner_handoff": (
                "SELECT public.register_core_planner_handoff(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment_id", "p_environment", "p_run_id", "p_step_row_id",
                 "p_action_key", "p_decision_id", "p_consumer", "p_policy_version", "p_segment_key",
                 "p_selected_key"), False),
            "stage_durable_core_handoff": (
                "SELECT public.stage_durable_core_handoff(%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment", "p_run_id", "p_step_key", "p_action_key", "p_write_key"), False),
            "read_core_governed_decision_exact": (
                "SELECT public.read_core_governed_decision_exact(%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment_id", "p_environment", "p_consumer", "p_policy_version",
                 "p_segment_key", "p_selected_key", "p_receipt_id"), False),
            "stage_core_governed_decision": (
                "SELECT public.stage_core_governed_decision(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment", "p_run_id", "p_step_row_id", "p_write_key", "p_action_key",
                 "p_decision_id", "p_consumer", "p_policy_version", "p_segment_key", "p_selected_key"), False),
            "read_core_governed_decision": (
                "SELECT public.read_core_governed_decision(%s,%s,%s,%s,%s,%s,%s)",
                ("p_org_id", "p_environment", "p_consumer", "p_policy_version", "p_segment_key",
                 "p_selected_key", "p_receipt_id"), False),
            "create_assignment_tracking_job": (
                "SELECT public.create_assignment_tracking_job(%s)", ("p_job",), False),
            "refresh_workflow_run_projection": (
                "SELECT public.refresh_workflow_run_projection(%s)", ("p_run_id",), False),
            "persist_workflow_run_outcome": (
                "SELECT public.persist_workflow_run_outcome(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_run_id", "p_org_id", "p_status", "p_patch", "p_completed_at",
                 "p_error_message", "p_approval_status", "p_completion_proven", "p_actor_id"), False),
            "persist_owned_write_verification": (
                "SELECT public.persist_owned_write_verification(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                ("p_run_id", "p_org_id", "p_status", "p_patch", "p_completed_at",
                 "p_error_message", "p_approval_status", "p_completion_proven", "p_actor_id"), False),
            "checkpoint_workflow_run_outcome": (
                "SELECT public.checkpoint_workflow_run_outcome(%s,%s,%s,%s,%s,%s)",
                ("p_run_id", "p_org_id", "p_status", "p_receipt", "p_finalize", "p_actor_required"), False),
            "merge_workflow_run_parameters": (
                "SELECT public.merge_workflow_run_parameters(%s,%s)",
                ("p_run_id", "p_patch"), False),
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
                        if name in {"append_core_partial_play_outcome", "stage_core_governed_decision", "read_core_governed_decision",
                                    "register_core_planner_handoff", "stage_durable_core_handoff",
                                    "read_core_governed_decision_exact", "admit_nexus_verified_receipt_evidence",
                                    "record_nexus_trusted_play_action", "register_nexus_consented_handoff",
                                    "attest_nexus_moderated_model_call", "register_nexus_observed_handoff",
                                    "persist_owned_write_verification"}:
                            cur.execute("SET LOCAL ROLE service_role")
                            cur.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
                        cur.execute(query, tuple(_bind(params[k]) for k in keys))
                        record = cur.fetchone()
                value = next(iter(record.values()))
                return Response(_serializable(value))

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
        ) as server:
            yield server
    except subprocess.CalledProcessError as exc:
        # The base PG harness captures stderr; surface PostgreSQL's precise
        # migration error instead of an opaque exit status 3 in CI.
        raise AssertionError(
            f"Disposable PostgreSQL SQL error: {exc.stderr or exc.output}"
        ) from exc
