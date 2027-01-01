"""Opt-in integration probe. Explicit local PostgreSQL, PostgREST and Redis only."""
import asyncio
import json
import os
import secrets
import socket
import subprocess
import time
from contextlib import ExitStack
from uuid import uuid4
from unittest.mock import patch, AsyncMock

import httpx
import jwt
import redis
import psycopg
from psycopg.types.json import Jsonb
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from postgrest import SyncPostgrestClient
from app.config import get_settings
from app.routers.settings import router
from app.services.confidence_calibrator import ConfidenceCalibrator
from app.services.model_selector import ModelSelector
from app.services.source_reliability_resolver import resolve_source_credibility
from app.services.cache_service import CacheService
from app.services.rag_service import RAGService
from tests.db.pg_harness import pg_cluster


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_signed_workspace_aggregate_lifecycle(mock_settings, tmp_path):
    org, admin, other = [str(uuid4()) for _ in range(3)]
    migration = Path(__file__).resolve().parents[3] / "supabase/migrations/20261222210000_workspace_private_outcome_consent.sql"
    schema = f"""
    CREATE ROLE fixture_api LOGIN NOINHERIT; CREATE ROLE anon; CREATE ROLE service_role;
    GRANT anon,service_role TO fixture_api;
    CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb NOT NULL);

    INSERT INTO organizations VALUES ('{org}', jsonb_build_object('timezone', 'UTC')), ('{other}', '{{}}');
    CREATE TABLE organization_members(org_id uuid,user_id uuid,role text,created_at timestamptz DEFAULT now());
    INSERT INTO organization_members(org_id,user_id,role) VALUES ('{org}','{admin}','admin'),('{other}','{admin}','admin');
    CREATE TABLE platform_admins(user_id uuid);
    CREATE TABLE audit_events(id uuid DEFAULT gen_random_uuid(), org_id uuid, action text, resource_type text,
        resource_id uuid, actor_id uuid, metadata jsonb);
    CREATE TABLE audit_logs (LIKE audit_events INCLUDING DEFAULTS);
    ALTER TABLE audit_logs RENAME metadata TO details;
    CREATE TABLE intelligence_learning_signals(org_id uuid, polarity text, weight float, created_at timestamptz DEFAULT now());
    INSERT INTO intelligence_learning_signals SELECT '{org}', 'positive', 1 FROM generate_series(1,10);
    CREATE TABLE strategy_performance_records(org_id uuid, strategy_key text, segment_key text, outcome_polarity text,
        latency_ms int, metadata jsonb DEFAULT '{{}}', created_at timestamptz DEFAULT now());
    INSERT INTO strategy_performance_records(org_id,strategy_key,segment_key,outcome_polarity)
        SELECT '{org}', strategy, 'default:summary', polarity FROM generate_series(1,30)
        CROSS JOIN (VALUES ('llm:standard','loss'),('llm:reasoning','win')) outcomes(strategy,polarity);
    CREATE TABLE rag_chunk_outcomes(org_id uuid,source_document_id text,message_id text,outcome_helpful boolean,recorded_at timestamptz NOT NULL DEFAULT now());
    INSERT INTO rag_chunk_outcomes SELECT '{org}', doc, i::text, doc='b' FROM generate_series(1,10) i
        CROSS JOIN (VALUES ('a'),('b'),('c')) docs(doc);
    {migration.read_text()}
    CREATE FUNCTION rag_reader(p_org_id uuid, p_user_id uuid DEFAULT NULL) RETURNS jsonb LANGUAGE sql AS -- Without an answer to who may read, nothing is cached.
        $$ SELECT '{{"readable": [], "everything": false, "version": "1"}}'::jsonb $$;
    GRANT INSERT ON audit_events, audit_logs TO service_role;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO service_role;
    GRANT UPDATE(settings, private_outcome_consent) ON organizations TO service_role;
    """
    with pg_cluster(schema) as pg, ExitStack() as stack:
        secret = secrets.token_hex(32)
        dbport, redisport = port(), port()
        def start(args, env=None):
            proc = subprocess.Popen(args, env=env, cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stack.callback(proc.wait,5)
            stack.callback(proc.terminate)
        start([os.environ["GRAVITRE_POSTGREST_BIN"]], {
            "HOME":str(tmp_path),"PGRST_DB_URI":f"postgresql://fixture_api@127.0.0.1:{pg.port}/postgres",
            "PGRST_SERVER_HOST":"127.0.0.1","PGRST_SERVER_PORT":str(dbport),"PGRST_DB_ANON_ROLE":"anon","PGRST_JWT_SECRET":secret})
        start([os.environ["RANK_REDIS_BIN"],"--bind","127.0.0.1","--port",str(redisport),"--save","","--appendonly","no"])
        url = f"http://127.0.0.1:{dbport}"
        http = stack.enter_context(httpx.Client(trust_env=False))
        for _ in range(100):
            try:
                if http.get(url).is_success: break
            except httpx.ConnectError: pass
            time.sleep(.05)
        else: raise RuntimeError("PostgREST startup failed")
        service_token = jwt.encode({"role":"service_role","exp":int(time.time())+600},secret,algorithm="HS256")
        local = httpx.Client(base_url=url, trust_env=False, headers={"Authorization":"Bearer "+service_token})
        db = stack.enter_context(SyncPostgrestClient(url, http_client=local))
        settings = mock_settings.model_copy(update={"supabase_url":url,"supabase_jwt_secret":secret,"redis_url":f"redis://127.0.0.1:{redisport}/0"})
        cache = CacheService(settings)
        assert cache._redis and cache._redis.ping()
        raw = redis.Redis.from_url(settings.redis_url,decode_responses=True)

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_settings] = lambda: settings
        def substitute(path,value):
            stack.enter_context(patch(path,return_value=value))
        substitute("app.auth.dependencies._get_cached_service_client", db)

        substitute("app.routers.settings.shared_service_client", db)
        substitute("app.workflows.audit._schedule_siem_dispatch", None)
        for module in ("org_learning_profile_service", "confidence_calibrator", "source_reliability_resolver",
                       "strategy_performance_ledger", "rag_service"):
            substitute(f"app.services.{module}.get_supabase_client", db)
        substitute("app.services.rag_service.get_settings", settings)
        substitute("app.services.rag_service.get_model_router", None)
        substitute("app.services.rag_service.get_cache_service", cache)
        substitute("app.services.memory_source_liveness.epoch_parts", ())
        stack.enter_context(patch("app.services.rag_service.get_weight_for_org", AsyncMock(return_value=.15)))
        stack.enter_context(patch("app.services.meta_learning_service.MetaLearningService.get_selection_guidance",
                                  AsyncMock(return_value={"status": "disabled"})))
        substitute("app.services.rag_service.embed_with_failover", ([1.0], "fixture"))
        substitute("app.services.rag_service.search_chunks", [])
        substitute("app.services.rag_service.fetch_bm25_corpus", ([], {}))
        rows = [{"id": doc, "document_id": doc, "score": score} for doc, score in zip("abc", [.7, .65, .2])]
        substitute("app.services.rag_service.rrf_merge", rows)

        api = stack.enter_context(TestClient(app))
        token = jwt.encode({"sub":admin,"aud":"authenticated","iss":settings.jwt_issuer,
                            "exp":int(time.time())+600},secret,algorithm="HS256")
        headers = {"x-org-id":org, "Authorization":"Bearer "+token}
        path = "/api/settings/workspace"
        field = "privateOutcomeOptIn"
        cal, selector, rag = ConfidenceCalibrator(settings), ModelSelector(settings), RAGService()

        async def decision(workspace):
            tier = await selector.select(workspace, {"intent":"summary","risk_level":"low"})
            score = await resolve_source_credibility(workspace, "b", "rag", settings)
            ranked, _ = await rag.retrieve_hybrid_rows(workspace, "fixture", filters={"disable_rerank":True})
            return cal.get_multiplier(workspace), tier["llm_tier"], score, ranked[0]["id"]

        def read():
            return json.loads(pg.value(f"""SELECT jsonb_build_object('settings', settings,
                'private_outcome_consent', private_outcome_consent) FROM organizations WHERE id='{org}'"""))

        def set_choice(value):
            response = api.patch(path, headers=headers, json={field:value})
            assert response.status_code == 200
            assert response.json()["workspace"].get(field) is value
            assert api.get(path, headers=headers).json()["workspace"][field] is value
            settings_row = read()
            assert settings_row["settings"]["timezone"] == "UTC"
            assert "learning_profile" not in settings_row["settings"]
            assert "private_outcome_consent" not in settings_row["settings"]
            consent = settings_row["private_outcome_consent"]
            assert consent["enabled"] is value
            assert consent["org_id"] == org and consent["actor_id"] == admin

        neutral = (1.0, "standard", .55, "a")
        opted_in = (1.15, "reasoning", 1.0, "b")
        assert asyncio.run(decision(org)) == neutral
        set_choice(True)
        enrolled = read()
        set_choice(True)
        assert read() == enrolled
        assert asyncio.run(decision(org)) == opted_in
        hits = int(raw.hget("gie:stats:retrieval", "hit") or 0)
        assert asyncio.run(decision(org)) == opted_in
        assert int(raw.hget("gie:stats:retrieval", "hit")) > hits
        assert len(raw.keys("gie:retrieval:*")) == 2
        assert asyncio.run(decision(other)) == neutral
        assert pg.value(f"SELECT settings FROM organizations WHERE id='{other}'") == "{}"
        other_headers = {**headers, "x-org-id":other}
        assert api.patch(path, headers=other_headers, json={field:True}).status_code == 200
        assert api.get(path, headers=other_headers).json()["workspace"][field] is True
        assert asyncio.run(decision(other)) == neutral
        set_choice(False)
        withdrawn = read()
        set_choice(False)
        assert read() == withdrawn
        assert asyncio.run(decision(org)) == neutral
        for invalid in (None, "true", 1):
            assert api.patch(path, headers=headers, json={field:invalid}).status_code == 422
        assert read() == withdrawn
        assert api.patch("/api/settings", headers=headers, json={"settings":enrolled["settings"]}).status_code == 200
        assert read() == withdrawn
        assert asyncio.run(decision(org)) == neutral
        for table, column in (("audit_events","metadata"), ("audit_logs","details")):
            changes = pg.value(f"""SELECT jsonb_agg({column}->'{field}' ORDER BY {column}->>'{field}')
                FROM {table} WHERE action='settings.workspace_updated' AND org_id='{org}'
                AND actor_id='{admin}' AND resource_id='{org}'""")
            assert json.loads(changes) == [False, True]

        old_keys = set(raw.keys("gie:retrieval:*"))
        set_choice(True)
        assert read() != enrolled
        assert asyncio.run(decision(org)) == opted_in
        assert len(set(raw.keys("gie:retrieval:*")) - old_keys) == 1
        # A profile writer holds a stale settings snapshot across a signed withdrawal.
        with psycopg.connect(host=pg.host, port=pg.port, user="fixture_api", dbname="postgres") as writer:
            writer.execute("SET LOCAL ROLE service_role")
            snapshot = writer.execute("SELECT settings FROM organizations WHERE id=%s", (org,)).fetchone()[0]
            set_choice(False)
            snapshot["learning_profile"] = {"segments": {"default": {}}}
            assert writer.execute("UPDATE organizations SET settings=%s WHERE id=%s",
                                  (Jsonb(snapshot), org)).rowcount == 1
        assert read()["settings"]["learning_profile"] == {"segments": {"default": {}}}
        assert asyncio.run(decision(org)) == neutral
        assert api.get(path, headers=headers).json()["workspace"][field] is False
