"""Disposable PostgreSQL concurrency probe for the existing daily quota ledger."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import psycopg
from psycopg import sql
import pytest

from app.services.autonomous_budget_service import reserve_autonomous_usage, AutonomousBudgetExceededError, _utc_today
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
ORG = "00000000-0000-4000-8000-000000000001"
OP = "00000000-0000-4000-8000-000000000002"
BOOT = f"""
CREATE SCHEMA auth;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS $$ SELECT NULL::uuid $$;
CREATE TABLE public.organizations(id uuid PRIMARY KEY, settings jsonb);
CREATE TABLE public.organization_members(org_id uuid, user_id uuid);
CREATE TABLE public.operators(id uuid PRIMARY KEY, org_id uuid REFERENCES organizations(id),
  status text, execution_mode text);
INSERT INTO organizations VALUES ('{ORG}', '{{}}');
INSERT INTO operators VALUES ('{OP}', '{ORG}', 'active', 'auto_trusted_scopes');
"""
MIGRATION = MIGRATIONS / "20260608100000_operator_autonomous_budgets.sql"


class Query:
    def __init__(self, db, name, barrier):
        self.db, self.name, self.barrier = db, name, barrier
        self.filters = []
        self.op, self.payload, self.cap = "select", None, 0

    def select(self, *_): return self
    def insert(self, payload): self.op, self.payload = "insert", payload; return self
    def update(self, payload): self.op, self.payload = "update", payload; return self
    def eq(self, key, value): self.filters.append((key, value)); return self
    def limit(self, cap): self.cap = cap; return self

    def execute(self):
        table = sql.Identifier(self.name)
        where = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(
            sql.SQL("{} = {}").format(sql.Identifier(key), sql.Literal(value)) for key, value in self.filters
        ) if self.filters else sql.SQL("")
        if self.op == "insert":
            stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING to_jsonb({}.*)").format(
                table, sql.SQL(",").join(map(sql.Identifier, self.payload)),
                sql.SQL(",").join(sql.Literal(v) for v in self.payload.values()), table)
        elif self.op == "update":
            stmt = sql.SQL("UPDATE {} SET {}").format(table, sql.SQL(",").join(
                sql.SQL("{} = {}").format(sql.Identifier(k), sql.Literal(v)) for k, v in self.payload.items()
            )) + where + sql.SQL(" RETURNING to_jsonb({}.*)").format(table)
        else:
            stmt = sql.SQL("SELECT to_jsonb(t.*) FROM {} t").format(table) + where
            if self.cap:
                stmt += sql.SQL(" LIMIT {}").format(sql.Literal(self.cap))
        result = SimpleNamespace(data=[row[0] for row in self.db.execute(stmt).fetchall()])
        if self.barrier and self.op == "select" and self.name == "operator_autonomous_usage_daily":
            self.barrier()
        return result


@pytest.mark.parametrize("seeded", [False, True])
def test_two_independent_transactions_compete_for_last_quota_slot(seeded):
    with pg_cluster(BOOT, MIGRATION.read_text()) as pg:
        pg.psql(f"UPDATE operators SET auto_run_max_actions_per_day=1 WHERE id='{OP}';")
        if seeded:
            pg.psql(f"INSERT INTO operator_autonomous_usage_daily(org_id,operator_id,usage_date) VALUES ('{ORG}','{OP}','{_utc_today()}');")
        barrier = Barrier(2)
        def run(_):
            with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
                first = True
                def synchronize_once():
                    nonlocal first
                    if first:
                        first = False
                        barrier.wait(timeout=10)
                client = SimpleNamespace(table=lambda name: Query(db, name, synchronize_once))
                try:
                    reserve_autonomous_usage(client, ORG, OP, actions=1)
                    return "admitted"
                except AutonomousBudgetExceededError:
                    return "blocked"
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(run, range(2))) == ["admitted", "blocked"]
        assert pg.value("SELECT action_count FROM operator_autonomous_usage_daily;") == "1"
