import asyncio
import hashlib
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
import pytest
import uvicorn
from fastapi import FastAPI, Response
from postgrest import SyncPostgrestClient
from app.config import get_settings
from app.routers.ml_admin import router
from app.ml.training_consent import training_disclosure
from app.ml.learning_to_rank import RetrievalRanker
from app.ml.registry import ModelRegistry
from app.services.cache_service import CacheService
from app.services.rag_service import RAGService
from tests.db.pg_harness import pg_cluster
from threading import Thread


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("artifact_delay_ms", [0, 25])
def test_loopback(mock_settings, tmp_path, artifact_delay_ms):
    org, admin, member = [str(uuid4()) for _ in range(3)]
    schema = f"""
    CREATE ROLE fixture_api LOGIN NOINHERIT; CREATE ROLE anon; CREATE ROLE service_role;
    GRANT anon,service_role TO fixture_api;
    CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb NOT NULL, private_outcome_consent jsonb);
    INSERT INTO organizations VALUES ('{org}', '{{}}',
        jsonb_build_object('enabled', true, 'org_id', '{org}', 'actor_id', '{admin}',
                           'changed_at', '2020-01-01T00:00:00+00:00'));
    CREATE TABLE organization_members(org_id uuid,user_id uuid,role text,created_at timestamptz DEFAULT now());
    INSERT INTO organization_members(org_id,user_id,role) VALUES ('{org}','{admin}','admin'),('{org}','{member}','member');
    CREATE TABLE platform_admins(user_id uuid);
    CREATE FUNCTION rag_reader(p_org_id uuid, p_user_id uuid DEFAULT NULL) RETURNS jsonb LANGUAGE sql AS -- Without an answer to who may read, nothing is cached.
        $$ SELECT '{{"readable": [], "everything": false, "version": "1"}}'::jsonb $$;
    CREATE TABLE trained_models(id text,org_id uuid,name text,description text,model_type text,status text,current_version int,deployed_version int,dataset_id text,base_model text,task_type text,created_at timestamptz,updated_at timestamptz,created_by text);
    INSERT INTO trained_models VALUES ('local','{org}','company-retrieval-ranker',null,'classifier','deployed',1,1,null,null,null,now(),now(),null);
    CREATE TABLE model_versions(model_id text,version int,artifact_url text);
    INSERT INTO model_versions VALUES ('local',1,'fixture-local');
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO service_role;
    GRANT UPDATE(settings) ON organizations TO service_role;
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
        registry = ModelRegistry()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_settings] = lambda: settings
        def substitute(path,value):
            stack.enter_context(patch(path,return_value=value))
        substitute("app.auth.dependencies._get_cached_service_client", db)
        substitute("app.ml.training_consent.get_supabase_client", db)
        substitute("app.ml.registry.get_supabase_client", db)
        substitute("app.ml.learning_to_rank.get_model_registry",registry)
        substitute("app.services.company_intelligence_orchestrator.run_company_intelligence_for_org_sync",None)
        substitute("app.services.rag_service.get_settings",settings)
        substitute("app.services.rag_service.get_model_router",None)
        substitute("app.services.rag_service.get_supabase_client",db)
        substitute("app.services.org_learning_profile_service.get_supabase_client", db)
        substitute("app.services.rag_service.get_cache_service",cache)
        rows=[{"id":k,"document_id":k,"score":s} for k,s in zip("ABC",[.8,.6,.3])]
        substitute("app.services.rag_service.embed_with_failover",([.1],"fixture"))
        substitute("app.services.rag_service.search_chunks",rows)
        substitute("app.services.rag_service.fetch_bm25_corpus",([],"fixture"))
        substitute("app.services.rag_service.rerank_rows",(rows,"fixture"))
        stack.enter_context(patch("app.services.rag_service.fetch_source_reliability_scores",AsyncMock(return_value={"A":0.,"B":1.,"C":.5})))
        model=RetrievalRanker()
        asyncio.run(model.train([{"source_reliability_score":float(i%2),"outcome_helpful":bool(i%2)} for i in range(120)]))
        artifact = model.save()
        digest = hashlib.sha256(artifact).hexdigest()
        artifact_url = f"https://fixture.private.blob.vercel-storage.com/models/local/v1/{digest}.pkl"
        pg.psql(f"UPDATE model_versions SET artifact_url='{artifact_url}'")
        registry._settings = settings.model_copy(update={"blob_read_write_token": "vercel_blob_rw_fixture_local", "blob_store_id": "fixture"})
        apiport = port()

        @app.get("/fixture-artifact")
        async def fixture_artifact():
            if artifact_delay_ms:
                await asyncio.sleep(artifact_delay_ms / 1000)
            return Response(artifact, media_type="application/octet-stream")

        async def fetch_fixture(url, *, model_id, version):
            assert (url, model_id, version) == (artifact_url, "local", 1)
            async with httpx.AsyncClient(trust_env=False) as client:
                response = await client.get(f"http://127.0.0.1:{apiport}/fixture-artifact")
                response.raise_for_status()
                assert hashlib.sha256(response.content).hexdigest() == digest
                return response.content

        download = stack.enter_context(patch.object(
            registry, "_download_artifact", AsyncMock(side_effect=fetch_fixture)
        ))
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=apiport,log_level="error",access_log=False))
        thread=Thread(target=server.run,daemon=True)
        thread.start()
        stack.callback(thread.join,5)
        stack.callback(setattr,server,"should_exit",True)
        for _ in range(100):
            if server.started: break
            time.sleep(.05)
        endpoint=f"http://127.0.0.1:{apiport}/api/admin/ml/training-permissions/retrieval_ranker"
        def update(user,state):
            headers={"x-org-id":org}
            if user:
                token=jwt.encode({"sub":user,"aud":"authenticated","iss":settings.jwt_issuer,"exp":int(time.time())+600},secret,algorithm="HS256")
                headers["Authorization"]="Bearer "+token
            return http.post(endpoint,headers=headers,json={"state":state,"scope_digest":training_disclosure("retrieval_ranker")["scope_digest"]}).status_code
        assert update(None,"revoked")==401
        assert update(member,"revoked")==403
        rag=RAGService()
        async def measure(state,expected):
            assert update(admin,state)==200
            assert pg.value("select settings->'model_training_consents'->'retrieval_ranker'->>'state' from organizations")==state
            samples=[]
            for i in range(106):
                begin=time.perf_counter_ns()
                result,metrics=await rag.retrieve_hybrid_rows(org,"fixed query",top_k=3)
                elapsed=(time.perf_counter_ns()-begin)/1e6
                assert "".join(row["id"] for row in result)==expected
                assert bool(metrics.get("cache_hit")) == (i>0)
                if i>=6: samples.append(elapsed)
            samples.sort()
            print("BENCH",state,"artifact_delay_ms",artifact_delay_ms,"artifact_bytes",len(artifact),[round(samples[idx],3) for idx in (49,94,98)],"ms")
        asyncio.run(measure("approved","BAC"))
        assert download.await_count==1
        assert len(raw.keys("gie:retrieval:*"))==1
        asyncio.run(measure("revoked","ABC"))
        assert download.await_count==1
        entries=[json.loads(raw.get(key)) for key in raw.keys("gie:retrieval:*")]
        assert sorted(x["metrics"]["reliability_weight"] for x in entries)==[0.15,0.35]
