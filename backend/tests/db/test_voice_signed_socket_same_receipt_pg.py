"""Signed Voice route + registered Goal read on the same attested receipt.

Only the STT/TTS/media runner and seat dependency are fixtures. The ASGI socket,
JWT verification, DB membership, Goal tool, renderer and ledgers are real.
This does not exercise audio transport or claim a physical interruption result.
"""
from types import SimpleNamespace
from uuid import uuid4
import time

import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services.tool_registry import ToolRegistry
from app.services.tool_types import ToolContext
from app.services.pipecat_voice.voice_goal_readback import render_goal_progress
from tests.db.pg_harness import requires_pg
from tests.db.test_goal_environment_handoff_pg import ACTOR, GOAL, ORG
from tests.db.test_nexus_decision_genome_chain_pg import METRIC, OTHER_ORG, attested_world
from tests.db.test_objective_receipt_outcome_pg import _Query


@requires_pg
def test_signed_socket_reads_pending_then_same_attested_credit_without_replay(attested_world, monkeypatch):
    from app.routers import pipecat_voice as route
    from app.services.pipecat_voice import pipeline
    from pipecat.pipeline.runner import PipelineRunner

    world = attested_world
    world.db.execute("CREATE TABLE organization_members(org_id uuid, user_id uuid, role text, "
                     "created_at timestamptz DEFAULT now())")
    world.db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (ORG, ACTOR))
    eq = _Query.eq
    monkeypatch.setattr(_Query, "eq", lambda q,k,v: eq(q,k,str(v).lower() if isinstance(v,bool) else v))
    secret = uuid4().hex + uuid4().hex
    cfg = SimpleNamespace(voice_pipecat_enabled=True, voice_pipecat_stt_fallback_enabled=False,
                          supabase_jwt_secret=secret, jwt_audience="authenticated",
                          jwt_issuer="https://fixture.invalid/auth/v1", supabase_jwt_leeway_seconds=0)
    token = jwt.encode({"sub": ACTOR, "aud": cfg.jwt_audience, "iss": cfg.jwt_issuer,
                        "exp": int(time.time())+120}, secret, algorithm="HS256")
    headers = {"Authorization": "Bearer " + token}
    monkeypatch.setattr(route, "get_settings", lambda: cfg)
    monkeypatch.setattr(route, "get_supabase_client", lambda _cfg: world.client)
    monkeypatch.setattr(route, "assert_voice_org_enabled", lambda *_a, **_k: {})
    monkeypatch.setattr(route, "resolve_seat_context", lambda *_a, **_k: None)
    monkeypatch.setattr(route, "assert_agent_voice_use", lambda *_a, **_k: None)
    monkeypatch.setattr("app.services.chat_turn_cancel_service.clear_stop", lambda *_a, **_k: None)
    builds = []

    def build(**kwargs):
        builds.append((kwargs["org_id"], kwargs["user_id"], kwargs["conversation_id"]))
        return SimpleNamespace(**kwargs), {}

    async def run(self, task):
        # Replace provider media with one scripted request; use the registered
        # tool rather than a hard-coded Goal result.
        request = await task.websocket.receive_json()
        assert request == {"type": "fixture.read"}
        ctx = ToolContext(settings=cfg, client=world.client, org_id=task.org_id, actor_id=task.user_id,
                          environment_name="synthetic", conversation_id=task.conversation_id,
                          turn_id=str(uuid4()))
        answer = await ToolRegistry().execute_tool(ctx=ctx, tool_name="assistant_objective_progress",
                                                   args={"objectiveId": GOAL})
        assert answer["success"], answer
        await task.websocket.send_json({
            "type": "fixture.readback", "turn": answer["result"]["scope"]["turnId"],
            "credit": answer["result"]["attributedToObjective"],
            "spoken": render_goal_progress(answer, conversation_id=task.conversation_id),
        })

    monkeypatch.setattr(pipeline, "build_pipecat_voice_task", build)
    monkeypatch.setattr(PipelineRunner, "run", run)
    app = FastAPI()
    app.include_router(route.router)
    conv = str(uuid4())
    url = f"/api/voice/pipecat/ws?org_id={ORG}&conversation_id={conv}"

    actioned = world.act(203, attest=True)
    assert actioned["recommendation_id"] == "rec-203"
    with TestClient(app) as client:
        def read():
            with client.websocket_connect(url, headers=headers) as ws:
                ws.send_json({"type": "fixture.read"})
                msg = ws.receive_json()
                assert msg["type"] == "fixture.readback", msg
                return msg

        with client.websocket_connect(url) as ws:
            assert ws.receive_json()["error_class"] == "auth"
        with client.websocket_connect(f"/api/voice/pipecat/ws?org_id={OTHER_ORG}", headers=headers) as ws:
            assert ws.receive_json()["error_class"] == "forbidden"
        assert not builds

        pending = read()
        assert pending["credit"] == {} and "still being confirmed" in pending["spoken"]
        assert world.measure(actioned, account="different-account").verified == 0
        assert read()["credit"] == {}
        assert world.measure(actioned).verified > 0
        credited = read()
        assert credited["credit"][METRIC] == 1
        assert "Verified and credited to this goal" in credited["spoken"]
        assert world.measure(actioned).verified == 0
        replay = read()
        assert replay["turn"] != credited["turn"]
        assert replay["credit"] == credited["credit"]
    assert builds == [(ORG, ACTOR, conv)] * 4
