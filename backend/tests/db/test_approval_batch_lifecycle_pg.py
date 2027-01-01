"""Batch approval lifecycle on PostgreSQL (Nexus 7683816345, condition 4).

Against the real ``approval_batches`` migration and the real status filter of
``get_active_batch_for_run``:
* the decide route that decides the last pending item resumes the batch it resolved, where it
  used to answer 400 "Approval batch not found for run";
* ``/resume approved`` after a resolved batch with a rejected item does not seal a shown write.

Synthetic and local: no provider, no customer data. Run serially with GRAVITRE_REQUIRE_PG=1.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

import app.routers.workflows as wf
import app.workflows.execution_engine_runtime as rt
from app.workflows import approval_batch_service as abs_mod
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.workflows.test_gov_q1_hold_round2 import _gate_run

pytestmark = requires_pg
ORG, RUN, REVIEWER = str(uuid4()), str(uuid4()), str(uuid4())

SCHEMA = (
    """CREATE SCHEMA IF NOT EXISTS auth;
    CREATE TABLE auth.users(id uuid PRIMARY KEY);
    CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
    CREATE TABLE public.organizations(id uuid PRIMARY KEY, settings jsonb);
    CREATE TABLE public.approval_policies(id uuid, org_id uuid, workflow_id uuid, run_types text[], required_approvals int, approver_roles text[]);
    CREATE TABLE public.organization_members(org_id uuid, user_id uuid, role text);
    CREATE TABLE public.workflow_runs(id uuid PRIMARY KEY);
    CREATE FUNCTION public.set_updated_at() RETURNS trigger LANGUAGE plpgsql AS
      'BEGIN NEW.updated_at = now(); RETURN NEW; END';""",
    (MIGRATIONS / "20260709140000_approval_batches.sql").read_text(),
)


class PgClient:
    """PostgREST-shaped select/update with eq, in_, order and limit, over psycopg."""

    def __init__(self, db) -> None:
        self.db = db

    def table(self, name):
        return _PgQuery(self.db, name)


class _PgQuery:
    def __init__(self, db, table) -> None:
        self.db, self.table, self.filters, self.patch, self.ordering, self.cap = db, table, [], None, None, None

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters.append((sql.SQL("{}::text = %s").format(sql.Identifier(col)), str(val)))
        return self

    def in_(self, col, vals):
        self.filters.append((sql.SQL("{}::text = ANY(%s)").format(sql.Identifier(col)), [str(v) for v in vals]))
        return self

    def is_(self, col, val):
        assert val in (None, "null")
        self.filters.append((sql.SQL("({} IS NULL) = %s").format(sql.Identifier(col)), True))
        return self

    def order(self, col, desc=False):
        self.ordering = (col, desc)
        return self

    def limit(self, n):
        self.cap = int(n)
        return self

    def update(self, patch):
        self.patch = dict(patch)
        return self

    def _where(self):
        if not self.filters:
            return sql.SQL(""), []
        return sql.SQL(" WHERE ") + sql.SQL(" AND ").join(f for f, _ in self.filters), [v for _, v in self.filters]

    def execute(self):
        table = sql.Identifier(self.table)
        where, params = self._where()
        if self.patch is not None:
            sets = sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k in self.patch)
            values = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in self.patch.values()]
            stmt = sql.SQL("UPDATE {} SET {}").format(table, sets) + where + sql.SQL(" RETURNING to_jsonb({}.*)").format(table)
            return SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, values + params).fetchall()])
        stmt = sql.SQL("SELECT to_jsonb(t.*) FROM {} t").format(table) + where
        if self.ordering:
            stmt += sql.SQL(" ORDER BY {} {}").format(sql.Identifier(self.ordering[0]),
                                                      sql.SQL("DESC" if self.ordering[1] else "ASC"))
        if self.cap:
            stmt += sql.SQL(" LIMIT {}").format(sql.Literal(self.cap))
        return SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, params).fetchall()])


@pytest.fixture(scope="module")
def db():
    with pg_cluster(*SCHEMA) as pg, psycopg.connect(host=pg.host, port=pg.port, dbname="postgres",
                                                   user="postgres", autocommit=True) as conn:
        conn.execute("INSERT INTO organizations VALUES (%s)", (ORG,))
        conn.execute("INSERT INTO workflow_runs VALUES (%s)", (RUN,))
        conn.execute("INSERT INTO auth.users VALUES (%s)", (REVIEWER,))
        yield conn


def _seed(db, statuses, batch_status) -> str:
    db.execute("DELETE FROM approval_batches")
    batch = db.execute("INSERT INTO approval_batches(org_id, run_id, node_id, status) VALUES (%s,%s,'gate',%s) "
                       "RETURNING id::text", (ORG, RUN, batch_status)).fetchone()[0]
    for n, (key, state) in enumerate(zip(("a", "b"), statuses, strict=True)):
        db.execute("INSERT INTO approval_batch_items(batch_id, org_id, item_key, label, status, route_to_node_id, "
                   "created_at) VALUES (%s,%s,%s,%s,%s,'read', now() + %s * interval '1 second')",
                   (batch, ORG, key, key, state, n))
    return batch


def _run() -> dict:
    run = _gate_run(approval_context={"proposed_writes": [{"action": "write_action"}]})
    run["id"] = RUN
    return run


def test_the_decide_route_that_resolves_the_batch_resumes_it_instead_of_a_400(db):
    batch = _seed(db, ("approved", "pending"), "partial")
    client = PgClient(db)
    body = wf.ApprovalBatchDecideRequest(decisions=[{"itemKey": "b", "decision": "approved"}])
    with patch.object(wf, "get_supabase_client", return_value=client), \
         patch.object(wf, "_require_graph_approval_admin", return_value="admin"), \
         patch.object(wf, "_refuse_unless_run_approver"), patch.object(wf, "_refuse_if_unpaid"), \
         patch.object(wf, "get_run_with_steps", return_value={**_run(), "status": "awaiting_approval"}), \
         patch.object(rt, "resume_workflow_graph", return_value=("completed", [], [], False)) as resume:
        wf.decide_run_approval_batch(UUID(RUN), body, {"user_id": REVIEWER}, ORG, "production",
                                     SimpleNamespace(disable_execute=False, disable_connectors=False))
    assert db.execute("SELECT status FROM approval_batches WHERE id = %s", (batch,)).fetchone()[0] == "resolved"
    assert abs_mod.get_active_batch_for_run(client, ORG, RUN) is None  # the real status filter excludes it
    resume.assert_called_once()
    assert resume.call_args.kwargs["decision"] == "approved"


def test_a_resolved_batch_is_not_resumed_by_id_outside_the_request_that_resolved_it(db):
    batch = _seed(db, ("approved", "approved"), "resolved")
    with patch.object(rt, "resume_workflow_graph") as resume, pytest.raises(rt.GraphValidationError):
        rt.resolve_approval_batch_and_resume(None, ORG, REVIEWER, RUN, batch_id=batch, client=PgClient(db))
    resume.assert_not_called()


@pytest.mark.parametrize(("statuses", "sealed_with_rejection"), [
    (("approved", "rejected"), True),
    (("approved", "approved"), False),
])
def test_resume_approved_after_a_resolved_batch_judges_its_rejected_item(db, statuses, sealed_with_rejection):
    _seed(db, statuses, "resolved")
    seen: dict = {}

    def fake_seal(ctx, gate, approval_context, stored_context, *, rejected_item=False):
        seen["rejected_item"] = rejected_item
        return approval_context

    with patch.object(rt, "get_run_with_steps", return_value=_run()), \
         patch.object(rt, "try_resume_run", return_value=True), \
         patch.object(rt, "merge_run_parameters"), patch.object(rt, "update_run"), \
         patch.object(rt, "_record_gate_decision"), \
         patch.object(rt, "_seal_approved_gate_writes", side_effect=fake_seal), \
         patch.object(rt, "_run_graph_batches", return_value=("completed", [], False)), \
         patch.object(rt, "_finalize_run", return_value=("completed", [], [], False)):
        rt.resume_workflow_graph(None, ORG, REVIEWER, RUN, decision="approved", client=PgClient(db))
    assert seen["rejected_item"] is sealed_with_rejection
