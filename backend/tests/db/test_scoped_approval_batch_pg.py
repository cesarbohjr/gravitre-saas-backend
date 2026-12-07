"""Real PostgreSQL: decisions and continuation share the original batch scope."""
import pytest
import json
import subprocess
import sys
from psycopg.errors import InsufficientPrivilege
from psycopg.types.json import Jsonb
from types import SimpleNamespace

from app.workflows.approval_batch_service import access_scoped_batch
from tests.db.pg_harness import MIGRATIONS, requires_pg
from tests.db.test_domain_event_outbox_pg import CLAIM_TYPES_MIGRATION, MIGRATION, _PsqlRpcClient
from tests.master_qa.canonical_pg_repository import PgRepositoryClient
from tests.db.test_run_environment_binding_pg import (
    ACTOR, ENV, LEASES, ORG, REPLACEMENT, RUN, connect, insert_run, isolated_runs,
)

pytestmark = requires_pg
BATCH = "60000000-0000-4000-8000-000000000001"
OLD = "60000000-0000-4000-8000-000000000002"
CHECKPOINT = {"paused_at_node": "review", "approval_context": {"batch_id": BATCH}}


@pytest.fixture
def pg():
    with isolated_runs(LEASES) as server:
        server.psql(f"""
          ALTER TABLE workflow_runs ADD COLUMN workflow_id uuid,
            ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN triggered_by uuid;
          CREATE TABLE public.workflow_steps(run_id uuid, status text, started_at timestamptz);
          CREATE TABLE public.connectors(id uuid PRIMARY KEY,org_id uuid,type text,deleted_at timestamptz);
          CREATE SCHEMA auth;
          CREATE TABLE auth.users(id uuid PRIMARY KEY);
          INSERT INTO auth.users VALUES ('{ACTOR}');
          CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS $$ SELECT NULL::uuid $$;
          CREATE TABLE public.organization_members(org_id uuid, user_id uuid);
          CREATE FUNCTION public.set_updated_at() RETURNS trigger LANGUAGE plpgsql AS
              $$ BEGIN NEW.updated_at=clock_timestamp(); RETURN NEW; END $$;
        """)
        server.psql((MIGRATIONS / "20260709140000_approval_batches.sql").read_text())
        server.psql("""
          ALTER ROLE service_role BYPASSRLS;
          GRANT SELECT, INSERT, UPDATE, DELETE ON approval_batches, approval_batch_items TO authenticated, service_role;
        """)
        server.psql((MIGRATIONS / "20261206202800_scope_graph_approval_batch_decisions.sql").read_text())
        server.psql(MIGRATION.read_text())
        server.psql(CLAIM_TYPES_MIGRATION.read_text())
        server.psql((MIGRATIONS / "20261206202900_relay_pending_graph_batch_continuation.sql").read_text())
        server.psql((MIGRATIONS / "20261206203000_scope_batch_graph_orphan_recovery.sql").read_text())
        server.psql((MIGRATIONS / "20261206203100_scope_batch_graph_effect_and_readback.sql").read_text())
        with connect(server) as db:
            insert_run(db)
            db.execute("UPDATE workflow_runs SET status='awaiting_approval', parameters=%s WHERE id=%s",
                       (Jsonb({"_graph_execution": CHECKPOINT}), RUN))
            for batch in (BATCH, OLD):
                db.execute("INSERT INTO approval_batches(id,org_id,run_id,node_id) VALUES (%s,%s,%s,'review')",
                           (batch, ORG, RUN))
                db.execute("""
                  INSERT INTO approval_batch_items(batch_id,org_id,item_key,label,route_to_node_id) VALUES
                    (%s,%s,'a','First','upstream'),(%s,%s,'b','Second','upstream')
                """, (batch, ORG, batch, ORG))
        yield server


def sql(db, mode, decisions=None, items=None, batch=BATCH, checkpoint=CHECKPOINT):
    return db.execute("""
        SELECT public.access_scoped_graph_approval_batch(%s,%s,'fixture',%s,%s,%s,%s,%s,%s,%s)
    """, (ORG, RUN, ENV, batch, Jsonb(checkpoint), mode, ACTOR, Jsonb(decisions), Jsonb(items))).fetchone()[0]


def decisions(a="approved", b="rejected"):
    return [{"item_key": "a", "decision": a}, {"item_key": "b", "decision": b}]


def test_atomic_batch_decisions_and_exactly_once_claim(pg):
    with connect(pg) as db:
        db.execute("SET LOCAL ROLE service_role")
        assert sql(db, "save", decisions(), batch=OLD) is None
        assert sql(db, "save", [decisions()[0], {"item_key": "missing", "decision": "approved"}]) is None
        assert sql(db, "save", [{**decisions()[0], "route_to_node_id": "different"}]) is None
        assert [item["status"] for item in sql(db, "read")["items"]] == ["pending", "pending"]
        partial = sql(db, "save", decisions()[:1])
        assert partial["status"] == "partial" and sql(db, "claim", items=partial["items"]) is None
        saved = sql(db, "save", decisions()[1:])
        assert saved["status"] == "resolved"
        assert sql(db, "save", decisions())["items"] == saved["items"]
        assert sql(db, "save", decisions(a="rejected")) is None
        assert sql(db, "claim", items=partial["items"]) is None
        assert sql(db, "read")["items"] == saved["items"]
        assert sql(db, "begin", items=saved["items"]) is None
        assert sql(db, "claim", items=saved["items"])["id"] == BATCH
        assert sql(db, "claim", items=saved["items"])["id"] == BATCH
        assert db.execute("SELECT status FROM workflow_runs WHERE id=%s", (RUN,)).fetchone() == ("awaiting_approval",)
        assert sql(db, "begin", items=saved["items"])["id"] == BATCH
        assert sql(db, "begin", items=saved["items"]) is None
        assert sql(db, "claim", items=saved["items"]) is None
        state = db.execute("SELECT status, parameters->'batch_approved_items' FROM workflow_runs WHERE id=%s",
                           (RUN,)).fetchone()
        assert state[0] == "running" and [item["itemKey"] for item in state[1]] == ["a"]


@pytest.mark.parametrize("change", ["cancelled", "replaced", "checkpoint"])
def test_no_claim_after_saved_decisions_if_scope_changed(pg, change):
    with connect(pg) as db:
        saved = sql(db, "save", decisions())
        assert sql(db, "claim", items=saved["items"])
        db.commit()  # simulate loss after the continuation claim was saved
        with connect(pg) as competing:
            if change == "cancelled":
                competing.execute("UPDATE workflow_runs SET status='cancelled' WHERE id=%s", (RUN,))
            elif change == "replaced":
                competing.execute("DELETE FROM environments WHERE id=%s", (ENV,))
                competing.execute("INSERT INTO environments VALUES (%s,%s,'fixture',true)", (REPLACEMENT, ORG))
            else:
                competing.execute("UPDATE workflow_runs SET parameters=%s WHERE id=%s", (
                    Jsonb({"_graph_execution": {**CHECKPOINT, "step_index": 8}}), RUN))
        assert sql(db, "begin", items=saved["items"]) is None
        assert db.execute("SELECT array_agg(status ORDER BY item_key) FROM approval_batch_items WHERE batch_id=%s",
                          (BATCH,)).fetchone()[0] == ["approved", "rejected"]


def test_public_role_cannot_write_around_rpc(pg):
    with connect(pg) as db:
        db.execute("SET LOCAL ROLE authenticated")
        with pytest.raises(InsufficientPrivilege), db.transaction():
            db.execute("UPDATE approval_batch_items SET status='approved'")
        with pytest.raises(InsufficientPrivilege), db.transaction():
            sql(db, "save", decisions())


@pytest.mark.parametrize("change", ["none", "replaced_after_read"])
def test_runtime_reads_saved_decisions_and_claims_before_dispatch(pg, monkeypatch, change):
    from app.workflows import execution_engine_runtime as runtime

    node = {"id": "review", "node_type": "approval", "title": "Approve"}
    checkpoint = {**CHECKPOINT, "nodes": [node], "edges": [], "batch_index": 0}
    with connect(pg) as db:
        db.execute("UPDATE workflow_runs SET parameters=%s WHERE id=%s", (
            Jsonb({"_graph_execution": checkpoint}), RUN))
        saved = sql(db, "save", decisions(b="approved"), checkpoint=checkpoint)
        assert saved["status"] == "resolved"

    class ScopedSql:
        @staticmethod
        def rpc(name, params):
            assert name == "access_scoped_graph_approval_batch"
            mode = params["p_mode"]
            assert params["p_checkpoint"] == checkpoint
            assert params["p_batch_id"] == BATCH
            def execute():
                with connect(pg) as db:
                    db.execute("SET LOCAL ROLE service_role")
                    value = sql(db, mode, items=params["p_expected_items"], checkpoint=checkpoint)
                if mode == "read" and change == "replaced_after_read":
                    with connect(pg) as db:
                        db.execute("UPDATE environments SET is_active=false WHERE id=%s", (ENV,))
                return SimpleNamespace(data=value)
            return SimpleNamespace(execute=execute)

    def read(*_):
        with connect(pg) as db:
            state, params, original_env = db.execute(
                "SELECT status,parameters,environment_id::text FROM workflow_runs WHERE id=%s", (RUN,)
            ).fetchone()
        return {"status": state, "parameters": params, "environment_id": original_env}

    calls = []
    def dispatch(ctx, *_args, **_kw):
        calls.append(ctx.node_outputs)
        assert read()["status"] == "running"
        return "completed", [], False

    monkeypatch.setattr(runtime, "get_run_with_steps", read)
    monkeypatch.setattr(runtime, "_run_graph_batches", dispatch)
    monkeypatch.setattr(runtime, "_finalize_run", lambda *_a, **_kw: ("completed", [], [], False))
    run = lambda: runtime.resolve_approval_batch_and_resume(
        SimpleNamespace(), ORG, ACTOR, RUN, batch_id=BATCH, client=ScopedSql(), environment_name="fixture",
    )
    if change == "replaced_after_read":
        with pytest.raises(runtime.GraphValidationError, match="scope changed"):
            run()
        assert not calls and read()["status"] == "awaiting_approval"
    else:
        assert run()[0] == "completed"
        assert len(calls) == 1 and calls[0]["review"]["approved"] is True


@pytest.mark.parametrize("control", ["none", "revoked", "replacement", "already_started"])
def test_outbox_recovers_exact_pending_claim_after_producer_exit(pg, monkeypatch, control):
    from fastapi import HTTPException
    from app.services import batch_continuation_relay as recovery, domain_events
    from app.routers import workflows
    from app.workflows import execution_engine_runtime as runtime
    from app.workers import workflow_worker

    checkpoint = {**CHECKPOINT, "nodes": [{"id": "review", "node_type": "approval", "title": "Review"}],
                  "edges": [], "batch_index": 0, "step_index": 3,
                  "node_outputs": {"prior": {"private": "fixture-proprietary-output"}}}
    with connect(pg) as db:
        db.execute("UPDATE workflow_runs SET parameters=%s WHERE id=%s", (
            Jsonb({"_graph_execution": checkpoint}), RUN))
        saved = sql(db, "save", decisions(b="approved"), checkpoint=checkpoint)
    producer = """
import os, sys, json, psycopg
from psycopg.types.json import Jsonb
host, port, org, run, env, batch, actor, checkpoint, items, control = sys.argv[1:]
with psycopg.connect(host=host,port=port,user='postgres',dbname='postgres') as db:
    db.execute('SET LOCAL ROLE service_role')
    claimed = db.execute(
        "SELECT public.access_scoped_graph_approval_batch(%s,%s,'fixture',%s,%s,%s,'claim',%s,NULL,%s)",
        (org,run,env,batch,Jsonb(json.loads(checkpoint)),actor,Jsonb(json.loads(items))),
    ).fetchone()[0]
    assert claimed["id"] == batch
if control == "already_started":
    with psycopg.connect(host=host,port=port,user='postgres',dbname='postgres') as db:
        db.execute('SET LOCAL ROLE service_role')
        started = db.execute(
            "SELECT public.access_scoped_graph_approval_batch(%s,%s,'fixture',%s,%s,%s,'begin',%s,NULL,%s)",
            (org,run,env,batch,Jsonb(json.loads(checkpoint)),actor,Jsonb(json.loads(items))),
        ).fetchone()[0]
        assert started["id"] == batch
os._exit(93)
"""
    p = subprocess.run([
        sys.executable, "-c", producer, pg.host, pg.port, ORG, RUN, ENV, BATCH, ACTOR,
        json.dumps(checkpoint), json.dumps(saved["items"]), control,
    ], timeout=15)
    assert p.returncode == 93

    with connect(pg) as db:
        db.execute("CREATE TABLE batch_dispatch_effects(run_id uuid PRIMARY KEY)")
        original = db.execute("SELECT status,parameters->'_graph_execution' FROM workflow_runs WHERE id=%s",
                              (RUN,)).fetchone()
        if control == "already_started":
            assert original == ("running", {
                "version": 1, "pause_reason": "batch_begin_unconfirmed", "paused_at_node": "review",
                "batch_index": 0, "step_index": 3, "approval_context": {"batch_id": BATCH},
            })
            assert sql(db, "begin", items=saved["items"], checkpoint=checkpoint) is None
            # A cursor is not a provider receipt and is not eligible for the
            # existing in-flight stale-run recovery path.
            db.execute("INSERT INTO workflow_steps VALUES (%s,'running',now() - interval '1 day')", (RUN,))
            assert db.execute("SELECT * FROM claim_stale_graph_recovery('fixture-owner',300,60)").fetchall() == []
        else:
            assert original == ("awaiting_approval", checkpoint)
        assert db.execute("SELECT payload FROM domain_event_outbox WHERE event_type=%s",
                          (recovery.EVENT_TYPE,)).fetchone()[0] == {"batch_id": BATCH, "environment_id": ENV}
        if control == "replacement":
            db.execute("DELETE FROM environments WHERE id=%s", (ENV,))
            db.execute("INSERT INTO environments VALUES (%s,%s,'fixture',true)", (REPLACEMENT, ORG))

    class ScopedTransport:
        def table(self, name):
            # Fetch original active environment from an actual disposable database.
            if name != "environments":
                return PgRepositoryClient(pg).table(name)
            from psycopg.rows import dict_row
            class EnvironmentQuery:
                def __init__(self):
                    self._filters = []
                def select(self, columns):
                    assert columns == "id"
                    return self
                def eq(self, key, value):
                    self._filters.append((key, value))
                    return self
                def limit(self, n):
                    assert n == 1
                    return self
                def execute(self):
                    assert [key for key, _ in self._filters] == ["id", "org_id", "name", "is_active"]
                    with connect(pg) as db, db.cursor(row_factory=dict_row) as cur:
                        cur.execute("SELECT id::text FROM environments WHERE id=%s AND org_id=%s "
                                    "AND name=%s AND is_active=%s", [v for _, v in self._filters])
                        return SimpleNamespace(data=cur.fetchall())
            return EnvironmentQuery()

        def rpc(self, name, params):
            if name in {"claim_domain_events", "complete_domain_event", "fail_domain_event"}:
                return _PsqlRpcClient(pg).rpc(name, params)
            assert name == "access_scoped_graph_approval_batch"
            def execute():
                with connect(pg) as db:
                    db.execute("SET LOCAL ROLE service_role")
                    return SimpleNamespace(data=sql(db, params["p_mode"], params["p_decisions"],
                                                     params["p_expected_items"], checkpoint=params["p_checkpoint"]))
            return SimpleNamespace(execute=execute)

    def read(*_):
        with connect(pg) as db:
            status, params, original_env = db.execute(
                "SELECT status,parameters,environment_id::text FROM workflow_runs WHERE id=%s", (RUN,)
            ).fetchone()
        return {"status": status, "parameters": params, "environment_id": original_env, "environment": "fixture"}

    def request_authority(_client, org, actor, _settings):
        assert (org, actor) == (ORG, ACTOR)
        if control == "revoked":
            raise HTTPException(403, "Fixture authority revoked")

    def synthetic_dispatch(ctx, *_args, **_kw):
        assert ctx.run_id == RUN
        assert read()["parameters"]["_workflow_batch_continuation"]["phase"] == "dispatch_started"
        with connect(pg) as db:
            db.execute("INSERT INTO batch_dispatch_effects VALUES (%s)", (RUN,))
        return "completed", [], False

    client = ScopedTransport()
    monkeypatch.setattr(recovery, "get_settings", lambda: SimpleNamespace(disable_execute=False))
    monkeypatch.setattr(workflows, "_require_graph_approval_admin", request_authority)
    monkeypatch.setattr(runtime, "get_run_with_steps", read)
    monkeypatch.setattr(runtime, "_run_graph_batches", synthetic_dispatch)
    monkeypatch.setattr(runtime, "_finalize_run", lambda *_a, **_kw: ("completed", [], [], False))
    monkeypatch.setattr(workflow_worker, "get_supabase_client", lambda *_: client)
    monkeypatch.setattr(workflow_worker, "get_run_with_steps", read)
    def forbidden_execute(**_):
        pytest.fail("A generic queue delivery must not replay a claimed graph")
    monkeypatch.setattr(workflow_worker, "execute_workflow_steps", forbidden_execute)

    domain_events.reset_domain_event_handlers_for_tests()
    recovery.register_batch_continuation_handler()
    try:
        assert domain_events.DomainEventRelay(client, worker_id="after-crash").run_once().delivered == 1
        with connect(pg) as db:
            db.execute("UPDATE domain_event_outbox SET status='pending', delivered_handlers='{}', delivered_at=NULL "
                       "WHERE event_type=%s", (recovery.EVENT_TYPE,))
        assert domain_events.DomainEventRelay(client, worker_id="duplicate").run_once().delivered == 1
        assert workflow_worker.process_workflow_run_job(
            SimpleNamespace(), json.dumps({"run_id": RUN, "org_id": ORG, "workflow_id": "fixture"}))
        with connect(pg) as db:
            assert db.execute("SELECT count(*) FROM batch_dispatch_effects").fetchone() == (
                1 if control == "none" else 0,)
            assert db.execute("SELECT count(*) FROM domain_event_outbox WHERE event_type=%s",
                              (recovery.EVENT_TYPE,)).fetchone() == (1,)
    finally:
        domain_events.reset_domain_event_handlers_for_tests()


@pytest.mark.parametrize("lease_end", ["expired", "released"])
def test_batch_takeover_permanently_fences_original_owner(pg, lease_end):
    with connect(pg) as db:
        saved = sql(db, "save", decisions(b="approved"))
        assert sql(db, "claim", items=saved["items"])
        assert sql(db, "begin", items=saved["items"])
        db.execute(
            "UPDATE workflow_runs SET parameters=jsonb_set(parameters,'{_graph_execution,pause_reason}',"
            "'\"executor_in_flight\"') WHERE id=%s", (RUN,),
        )
        db.execute("INSERT INTO workflow_steps VALUES (%s,'running',now() - interval '1 day')", (RUN,))

        def allowed(token=None):
            return db.execute(
                "SELECT scoped_batch_graph_effect_allowed(%s,%s,'fixture',%s,%s,%s)",
                (ORG, RUN, ENV, ACTOR, token),
            ).fetchone()[0]

        def take_over(owner):
            return db.execute(
                "SELECT claim_token FROM claim_stale_graph_recovery(%s,300,60)", (owner,),
            ).fetchone()[0]

        def generation():
            return db.execute(
                "SELECT parameters->'_workflow_batch_continuation'->'recovery_generation' "
                "FROM workflow_runs WHERE id=%s", (RUN,),
            ).fetchone()[0]

        assert allowed()
        original_recovery = take_over("fixture-first")
        assert generation() == 1
        assert allowed(original_recovery) and not allowed()
        # The run may be active again while the worker's lease is ending.
        db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s", (RUN,))
        if lease_end == "released":
            assert db.execute(
                "SELECT release_graph_recovery_lease(%s,%s)", (RUN, original_recovery),
            ).fetchone()[0]
        else:
            db.execute(
                "UPDATE workflow_recovery_leases SET lease_expires_at=now() - interval '1 second' WHERE run_id=%s",
                (RUN,),
            )
        assert not allowed() and not allowed(original_recovery)
        replacement = take_over("fixture-replacement")
        assert replacement != original_recovery and generation() == 2
        assert allowed(replacement) and not allowed(original_recovery) and not allowed()
        db.execute("UPDATE workflow_runs SET status='cancelled' WHERE id=%s", (RUN,))
        assert not allowed(replacement)


def test_checkpoint_cas_requires_exact_batch_epoch_and_original_scope(pg):
    with connect(pg) as db:
        saved = sql(db, "save", decisions(b="approved"))
        assert sql(db, "claim", items=saved["items"])
        assert sql(db, "begin", items=saved["items"])
        before = db.execute(
            "SELECT parameters->'_graph_execution' FROM workflow_runs WHERE id=%s", (RUN,),
        ).fetchone()[0]
        after = {"paused_at_node": "write", "pause_reason": "executor_in_flight"}
        next_checkpoint = {**after, "paused_at_node": "next"}

        def persist(expected, new, *, batch=BATCH, gen=0, lease=None, env=ENV):
            return db.execute(
                "SELECT persist_scoped_batch_graph_checkpoint(%s,%s,'fixture',%s,%s,%s,%s,%s,%s,%s)",
                (ORG, RUN, env, ACTOR, lease, batch, gen, Jsonb(expected), Jsonb(new)),
            ).fetchone()[0]

        assert not persist(before, after, batch=OLD)
        assert not persist(before, after, gen=1)
        assert not persist(before, after, env=REPLACEMENT)
        assert persist(before, after)
        assert not persist(before, next_checkpoint)
        db.execute("INSERT INTO workflow_steps VALUES (%s,'running',now() - interval '1 day')", (RUN,))
        lease = db.execute(
            "SELECT claim_token FROM claim_stale_graph_recovery('fixture-owner',300,60)",
        ).fetchone()[0]
        db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s", (RUN,))
        assert not persist(after, next_checkpoint)
        assert not persist(after, next_checkpoint, gen=1)
        assert not persist(after, next_checkpoint, lease=lease)
        assert persist(after, next_checkpoint, gen=1, lease=lease)
        db.execute("SELECT release_graph_recovery_lease(%s,%s)", (RUN, lease))
        assert not persist(next_checkpoint, after, gen=1, lease=lease)
        assert not persist(next_checkpoint, after, gen=1)
        db.execute("UPDATE workflow_runs SET status='cancelled' WHERE id=%s", (RUN,))
        assert not persist(next_checkpoint, after, gen=1)

        db.execute("SET LOCAL ROLE authenticated")
        with pytest.raises(InsufficientPrivilege), db.transaction():
            persist(next_checkpoint, after, gen=1)
