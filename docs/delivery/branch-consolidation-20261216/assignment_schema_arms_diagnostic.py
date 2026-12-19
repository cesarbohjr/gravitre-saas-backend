"""DIAGNOSTIC: native assignment approval against real schema states on a disposable stack.

Runs only against the local fully migrated Supabase replay (MSP_LOCAL_CONFIG). Each
arm alters the disposable schema with real DDL, reloads the PostgREST schema cache,
approves once (expect a released claim and no rows), then re-applies the repository
migration files and approves again (expect exactly one bound job, then a replay).

Not collected by CI (outside backend/tests). To rerun, from backend/ with a stack built
by scripts/ci/qualify-msp-first-client.sh and its local.json:
  cp ../docs/delivery/branch-consolidation-20261216/assignment_schema_arms_diagnostic.py \
     tests/integration/_diag_assignment_schema_arms_test.py
  MSP_LOCAL_CONFIG=<local.json> python -m pytest --noconftest tests/integration/_diag_assignment_schema_arms_test.py
Never point MSP_LOCAL_CONFIG at a shared, staging or production database: every arm runs DDL.
"""
import asyncio
import json
import os
import time
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

CONFIG = os.environ.get("MSP_LOCAL_CONFIG")
MIGRATIONS = Path(os.environ.get("REPLAY_MIGRATIONS", "../supabase/migrations"))
BINDING = MIGRATIONS / "20261125040000_agent_job_run_binding.sql"
RPC = MIGRATIONS / "20261125050000_atomic_assignment_tracking_job.sql"
pytestmark = pytest.mark.skipif(not CONFIG, reason="requires disposable registered stack")

DROP_RPC = "DROP FUNCTION public.create_assignment_tracking_job(jsonb);"
# Exactly the objects 20261125040000 creates, so its file restores them.
DROP_BINDING = """
DROP TRIGGER agent_job_run_binding_guard ON public.agent_jobs;
DROP FUNCTION public.guard_agent_job_run_binding();
DROP INDEX public.agent_jobs_bound_run_unique;
ALTER TABLE public.agent_jobs DROP COLUMN bound_run_id;
"""
PROJECTION = "public.refresh_workflow_run_projection(uuid)"

ARMS = {
    "rpc_dropped": {"break": [DROP_RPC], "restore": [RPC], "code": "PGRST202"},
    # Acceptance catalog before 9dbdf4219: no RPC, no bound_run_id, projection present.
    "acceptance_pre_apply": {"break": [DROP_RPC, DROP_BINDING], "restore": [BINDING, RPC], "code": "PGRST202"},
    # Only 20261125050000 applied: plpgsql creates, the column is missing at run time.
    "rpc_without_binding": {"break": [DROP_BINDING], "restore": [BINDING], "code": "42703"},
    # Projection refuses inside the RPC: the run and job inserts must roll back.
    "projection_refused": {"break": ["projection_false"], "restore": ["projection_restore"], "code": "P0001"},
}


@pytest.mark.parametrize("arm", list(ARMS))
def test_assignment_schema_arm_releases_then_recovers(monkeypatch, arm, record_property):
    import httpx
    import psycopg
    from app.config import Settings
    from app.services.conversational_execution_service import (
        ConversationalExecutionService,
    )
    from postgrest.exceptions import APIError

    from supabase import create_client

    spec = ARMS[arm]
    config = json.loads(Path(CONFIG).read_text())
    base = config["API_URL"]
    assert all(urlsplit(url).hostname == "127.0.0.1" for url in (base, config["DB_URL"]))
    for name, key in (("SUPABASE_URL", "API_URL"), ("SUPABASE_ANON_KEY", "ANON_KEY"),
                      ("SUPABASE_SERVICE_ROLE_KEY", "SERVICE_ROLE_KEY"), ("SUPABASE_JWT_SECRET", "JWT_SECRET")):
        monkeypatch.setenv(name, config[key])
    settings = Settings(supabase_url=base, supabase_service_role_key=config["SERVICE_ROLE_KEY"],
                        supabase_anon_key=config["ANON_KEY"])
    writer = create_client(base, config["SERVICE_ROLE_KEY"])
    login = {"email": f"assignment-{uuid4().hex}@example.test", "password": uuid4().hex}
    with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as issuer:
        assert issuer.post("/auth/v1/signup", json=login).is_success
        signed = issuer.post("/auth/v1/token", params={"grant_type": "password"}, json=login)
        signed.raise_for_status()
        actor = signed.json()["user"]["id"]
    conversation = str(uuid4())
    service = ConversationalExecutionService(settings)
    create_assignment = service._create_assignment
    raised: list[str] = []

    async def observed_create(*args, **kwargs):
        try:
            return await create_assignment(*args, **kwargs)
        except Exception as exc:
            raised.append(f"{type(exc).__name__}:{getattr(exc, 'code', '')}")
            raise

    monkeypatch.setattr(service, "_create_assignment", observed_create)
    monkeypatch.setattr(service._state, "_client", lambda client=None: writer if client is None else client)
    enqueue = AsyncMock()
    monkeypatch.setattr("app.workers.queue.enqueue_agent_execution_job", enqueue)

    def probe() -> str:
        # Invalid identity raises before any insert, so the probe writes nothing.
        try:
            writer.rpc("create_assignment_tracking_job", {"p_job": {}}).execute()
        except APIError as exc:
            return str(exc.code)
        return "no-error"

    def reload(admin, expect_present: bool):
        admin.execute("NOTIFY pgrst, 'reload schema'")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            code = probe()
            if (code != "PGRST202") == expect_present:
                return code
            time.sleep(0.25)
        raise AssertionError(f"schema cache did not settle: {code}")

    with psycopg.connect(config["DB_URL"], autocommit=True) as admin:
        projection_def = admin.execute(
            "select pg_get_functiondef(%s::regprocedure)", (PROJECTION,)).fetchone()[0]
        org, = admin.execute("select org_id::text from organization_members where user_id=%s", (actor,)).fetchone()
        writer.table("conversations").insert({"id": conversation, "org_id": org, "user_id": actor,
                                             "title": "Disposable native approval"}).execute()

        def apply(steps):
            for step in steps:
                if step == "projection_false":
                    admin.execute(f"CREATE OR REPLACE FUNCTION {PROJECTION.replace('(uuid)', '(p_run_id uuid)')} "
                                  "RETURNS boolean LANGUAGE sql AS $$ SELECT false $$")
                elif step == "projection_restore":
                    admin.execute(projection_def)
                elif isinstance(step, Path):
                    admin.execute(step.read_text())
                else:
                    admin.execute(step)

        async def turn(message):
            state = await service._state.get_task_state(conversation, org, client=writer)
            return await service.process_turn(org_id=org, user_id=actor, conversation_id=conversation,
                                              message=message, task_state=state, client=writer,
                                              understanding={}, classification={}, environment_name="development")

        def jobs():
            return admin.execute("""
                select j.id::text, j.bound_run_id::text, r.id::text, a.id::text
                from agent_jobs j
                left join workflow_runs r on r.id = j.bound_run_id and r.triggered_by = j.created_by
                left join audit_events a on a.org_id=j.org_id and a.resource_id::text=j.id::text
                  and a.action='assignment.created' and a.resource_type='agent_job'
                where j.org_id=%s and j.created_by=%s and j.payload->'context'->>'conversation_id'=%s
            """, (org, actor, conversation)).fetchall()

        def job_count():
            # No bound_run_id reference: valid while that column is absent.
            return admin.execute("""select count(*) from agent_jobs where org_id=%s and created_by=%s
                                    and payload->'context'->>'conversation_id'=%s""",
                                 (org, actor, conversation)).fetchone()[0]

        def tracking_runs():
            return admin.execute("""select count(*) from workflow_runs where org_id=%s and triggered_by=%s
                                    and parameters->>'assignment_tracking_only'='true'""",
                                 (org, actor)).fetchone()[0]

        has_column = "select count(*) from information_schema.columns where table_schema='public' and table_name='agent_jobs' and column_name='bound_run_id'"
        try:
            apply(spec["break"])
            reload(admin, expect_present=arm in ("rpc_without_binding", "projection_refused"))
            if arm == "rpc_without_binding":
                assert admin.execute(has_column).fetchone()[0] == 0

            staged = asyncio.run(turn("Create an internal Gravitre assignment to draft a welcome note for Alex."))
            assert staged["pending_task"]["status"] == "awaiting_confirm"
            failed = asyncio.run(turn("Yes."))
            record_property("raised", ",".join(raised))
            assert raised == [f"APIError:{spec['code']}"]
            assert failed["execution_result"]["error_code"] == "ASSIGNMENT_NOT_CREATED"
            assert spec["code"] not in failed["execution_result"]["body"]
            assert failed["task_state"]["pending_task"]["status"] == "awaiting_confirm"
            assert job_count() == 0 and tracking_runs() == 0
            enqueue.assert_not_awaited()
        finally:
            apply(spec["restore"])
            reload(admin, expect_present=True)
        assert admin.execute(has_column).fetchone()[0] == 1
        assert admin.execute("select pg_get_functiondef(%s::regprocedure)", (PROJECTION,)).fetchone()[0] == projection_def

        retried = asyncio.run(turn("Yes."))
        first = jobs()
        assert len(first) == 1 and all(first[0]), first
        assert first[0][1] == first[0][2]
        assert tracking_runs() == 1
        assert retried["task_state"]["pending_task"]["status"] == "executed"
        assert retried["execution_result"]["entity_id"] == first[0][0]
        replay = asyncio.run(turn("Yes."))
        assert replay["execution_result"]["entity_id"] == first[0][0]
        assert replay["execution_result"]["structured"]["replayed"] is True
        assert jobs() == first and tracking_runs() == 1
        enqueue.assert_awaited_once_with(first[0][0])
        record_property("outcome", f"released then one job; raised={raised}")
