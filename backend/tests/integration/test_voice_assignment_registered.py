"""Native assignment approval on the disposable fully migrated Auth/PostgREST stack."""
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

CONFIG = os.environ.get("MSP_LOCAL_CONFIG")
pytestmark = pytest.mark.skipif(not CONFIG, reason="requires disposable registered stack")


@pytest.mark.parametrize("rpc_present", [True, False], ids=["registered", "missing_rpc"])
def test_voice_assignment_confirmation_persists_one_job_and_audit_on_replay(monkeypatch, rpc_present, record_property):
    import httpx
    import psycopg
    from supabase import create_client
    from app.config import Settings
    from app.services.conversational_execution_service import ConversationalExecutionService

    record_property("assignment_stage", "setup")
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

    async def observed_create(*args, **kwargs):
        record_property("assignment_stage", "create")
        try:
            return await create_assignment(*args, **kwargs)
        except Exception as exc:
            record_property("assignment_db_code", str(getattr(exc, "code", "")))
            raise

    monkeypatch.setattr(service, "_create_assignment", observed_create)
    # Use the same local client on state writes that omit the optional client argument.
    monkeypatch.setattr(service._state, "_client", lambda client=None: writer if client is None else client)
    if not rpc_present:
        # Exercise a genuine PostgREST schema-cache miss without altering the shared schema.
        rpc = writer.rpc

        def missing_tracking_rpc(name, *args, **kwargs):
            if name == "create_assignment_tracking_job":
                name = "fixture_absent_tracking_function"
            return rpc(name, *args, **kwargs)

        monkeypatch.setattr(writer, "rpc", missing_tracking_rpc)
    enqueue = AsyncMock()
    monkeypatch.setattr("app.workers.queue.enqueue_agent_execution_job", enqueue)
    with psycopg.connect(config["DB_URL"], autocommit=True) as reader:
        org, = reader.execute("select org_id::text from organization_members where user_id=%s", (actor,)).fetchone()
        writer.table("conversations").insert({"id": conversation, "org_id": org, "user_id": actor,
                                             "title": "Disposable native approval"}).execute()

        async def turn(message):
            state = await service._state.get_task_state(conversation, org, client=writer)
            return await service.process_turn(org_id=org, user_id=actor, conversation_id=conversation,
                                              message=message, task_state=state, client=writer,
                                              understanding={}, classification={}, environment_name="development")

        def rows():
            return reader.execute("""
                select j.id::text, j.bound_run_id::text, a.id::text
                from agent_jobs j left join audit_events a on a.org_id=j.org_id
                  and a.resource_id::text=j.id::text and a.action='assignment.created'
                  and a.actor_id=j.created_by and a.resource_type='agent_job'
                where j.org_id=%s and j.created_by=%s
                  and j.payload->'context'->>'conversation_id'=%s
            """, (org, actor, conversation)).fetchall()

        record_property("assignment_stage", "stage")
        staged = asyncio.run(turn("Create an internal Gravitre assignment to draft a welcome note for Alex."))
        assert staged["pending_task"]["status"] == "awaiting_confirm"
        assert rows() == []
        record_property("assignment_stage", "approve")
        approved = asyncio.run(turn("Yes."))
        if not rpc_present:
            assert approved["execution_result"]["error_code"] == "ASSIGNMENT_NOT_CREATED"
            assert approved["task_state"]["pending_task"]["status"] == "awaiting_confirm"
            assert rows() == []
            enqueue.assert_not_awaited()
            return
        record_property("assignment_stage", "verify")
        first = rows()
        assert len(first) == 1 and all(first[0])
        assert approved["task_state"]["pending_task"]["status"] == "executed"
        assert approved["execution_result"]["entity_id"] == first[0][0]
        record_property("assignment_stage", "replay")
        replay = asyncio.run(turn("Yes."))
        assert replay["execution_result"]["entity_id"] == first[0][0]
        assert replay["execution_result"]["structured"]["replayed"] is True
        assert rows() == first
        enqueue.assert_awaited_once_with(first[0][0])
