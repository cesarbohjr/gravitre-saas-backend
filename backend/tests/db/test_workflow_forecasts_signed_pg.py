"""NEXUS-LEARN-001. Observe signed API evidence, never infer a future deadline decision."""
import asyncio
import hashlib
import json
import os
import secrets
import socket
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from postgrest import SyncPostgrestClient

from app.config import get_settings
from app.ml import feature_extraction, registry
from app.ml.forecasting import WorkflowForecaster, WorkflowSuccessPredictor
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.ml.training_consent import training_disclosure
from app.routers import intelligence_engine, ml_admin
from app.services import intelligence_router
from tests.audit_reader_pg_transport import tcp_pg_cluster
from tests.db.pg_harness import requires_pg

pytestmark = requires_pg
SCHEMA = """
CREATE ROLE forecast_api LOGIN NOINHERIT;
CREATE ROLE anon;
CREATE ROLE service_role;
GRANT anon, service_role TO forecast_api;
CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb DEFAULT '{}');
CREATE TABLE organization_members(org_id uuid, user_id uuid, role text, created_at timestamptz DEFAULT now());
CREATE TABLE platform_admins(user_id uuid);
CREATE TABLE intelligence_overview_profiles(org_id uuid PRIMARY KEY, capabilities jsonb);
CREATE TABLE workflow_runs(id uuid PRIMARY KEY, org_id uuid, workflow_id uuid, status text,
    created_at timestamptz DEFAULT clock_timestamp(), completed_at timestamptz,
    duration_ms bigint, definition_snapshot jsonb);
CREATE TABLE workflow_steps(run_id uuid, org_id uuid, status text, started_at timestamptz,
    completed_at timestamptz, is_retryable bool, output_snapshot jsonb, step_index int);
CREATE TABLE trained_models(id text, org_id uuid, name text, description text, model_type text,
    status text, current_version int, deployed_version int, dataset_id text, base_model text,
    task_type text, created_at timestamptz, updated_at timestamptz, created_by text);
CREATE TABLE model_versions(model_id text, version int, artifact_url text);
CREATE TABLE model_predictions(org_id uuid, model_id text, version int, input_hash text,
    prediction jsonb, latency_ms int);
GRANT SELECT ON ALL TABLES IN SCHEMA public TO service_role;
GRANT INSERT ON model_predictions TO service_role;
GRANT UPDATE(settings) ON organizations TO service_role;
"""


@pytest.fixture
def storage(tmp_path):
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("requires disposable PostgREST")
    with tcp_pg_cluster() as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as sql:
        sql.execute(SCHEMA)
        secret = secrets.token_hex(32)
        service = jwt.encode({"role": "service_role", "exp": int(time.time()) + 300}, secret, algorithm="HS256")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = dict(HOME=str(tmp_path), PGRST_DB_URI=f"postgresql://forecast_api@127.0.0.1:{pg.port}/postgres",
                   PGRST_SERVER_HOST="127.0.0.1", PGRST_SERVER_PORT=str(port), PGRST_DB_ANON_ROLE="anon",
                   PGRST_JWT_SECRET=secret)
        process = subprocess.Popen([binary], env=env, cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            headers = {"Authorization": "Bearer " + service}
            with httpx.Client(trust_env=False, headers=headers) as probe:
                for _ in range(100):
                    assert process.poll() is None
                    try:
                        if probe.get(url + "/workflow_runs?limit=0").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.05)
                else:
                    pytest.fail("loopback PostgREST unavailable")
            with SyncPostgrestClient(url, headers=headers) as db:
                yield sql, db, url
        finally:
            process.terminate()
            process.wait(timeout=5)


async def trained(name):
    rows = [{"step_count": n, "duration_ms": n * 100, "status": "completed" if n <= 20 else "failed"}
            for n in range(1, 41)]
    if name == "workflow_success_predictor":
        model = WorkflowSuccessPredictor()
        data = feature_extraction.features_to_success_train(rows)
    else:
        model = WorkflowForecaster(target="duration_ms", algorithm="gradient_boosting")
        data = feature_extraction.features_to_forecaster_train(rows)
    await model.train(*data)
    return model.save()


def fixed_context(monkeypatch, settings):
    # Keep the department and unrelated presentation inputs constant. Leave classification,
    # policy, domain pack, consent, extraction, registry, models and response assembly live.
    router = intelligence_router.IntelligenceRouter(settings)
    monkeypatch.setattr(intelligence_engine, "get_intelligence_router", lambda _: router)
    monkeypatch.setattr(router._understanding, "understand", AsyncMock(return_value={
        "domain": {"department_key": "operations", "routing_active": True},
    }))
    monkeypatch.setattr(router._clarification, "should_clarify", AsyncMock(return_value={"should_clarify": False}))
    monkeypatch.setattr(router._context_assembler, "assemble", AsyncMock(side_effect=lambda *_: {"rag_context": []}))
    monkeypatch.setattr(router._model_selector, "select", AsyncMock(return_value={"primary_model": "llm"}))
    monkeypatch.setattr(router._consensus, "refine_if_warranted", AsyncMock(return_value={}))
    monkeypatch.setattr(router._guidance, "get_suggestions", AsyncMock(return_value=[]))
    monkeypatch.setattr(router._outcome_tracker, "track", Mock())
    monkeypatch.setattr(intelligence_router, "load_chat_dialogue_settings", AsyncMock(return_value={
        "sentiment_detection_enabled": False,
    }))
    monkeypatch.setattr("app.services.knowledge_intelligence_service.enrich_classification_with_query_cluster",
                        AsyncMock(side_effect=lambda classification, *_: classification))
    monkeypatch.setattr(intelligence_router, "get_dialogue_policy_engine", Mock(return_value=SimpleNamespace(
        select_mode=Mock(return_value={"mode": "answer", "reason": "fixture", "next_move": ""}))))
    recommend = AsyncMock(return_value={"recommendations": []})
    monkeypatch.setattr(intelligence_router, "get_decision_intelligence_service",
                        lambda _: SimpleNamespace(recommend_next_action=recommend))
    monkeypatch.setattr(intelligence_router, "get_model_router",
                        lambda: SimpleNamespace(should_trigger_agent_debate=lambda *_: False))
    monkeypatch.setattr(intelligence_router, "get_explanation_generator",
                        lambda: SimpleNamespace(explain=AsyncMock(return_value="fixture")))
    monkeypatch.setattr(intelligence_router, "resolve_average_source_reliability", AsyncMock(return_value=None))
    monkeypatch.setattr(intelligence_router, "get_confidence_scorer",
                        lambda: SimpleNamespace(compute_with_calibration=lambda *a, **k: .8))
    monkeypatch.setattr("app.services.intelligence_visibility_service.get_intelligence_visibility_service",
                        lambda _: SimpleNamespace(is_enabled=lambda: False))
    return recommend


@pytest.mark.parametrize("name", ["workflow_duration_forecaster", "workflow_success_predictor"])
def test_signed_workflow_evidence(storage, monkeypatch, mock_settings, name):
    sql, db, url = storage
    org, rival, admin, member, run, foreign = (str(uuid4()) for _ in range(6))
    settings = mock_settings.model_copy(update=dict(
        supabase_url=url, supabase_jwt_secret=secrets.token_hex(32),
        blob_read_write_token="vercel_blob_rw_fixture_synthetic", blob_store_id="fixture",
    ))
    sql.execute("INSERT INTO organizations(id) VALUES (%s),(%s)", (org, rival))
    sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin'),(%s,%s,'member')",
                (org, admin, org, member))
    sql.execute("""INSERT INTO intelligence_overview_profiles VALUES
                   (%s,'{"adaptive":{"enabled":false},"causal":{"enabled":false}}')""", (org,))
    snapshot = json.dumps({"steps": [{"id": "a", "type": "noop"}]})
    sql.execute("""INSERT INTO workflow_runs(id,org_id,status,definition_snapshot,duration_ms) VALUES
                   (%s,%s,'running',%s,NULL),(%s,%s,'completed',%s,2000)""", (run, org, snapshot, foreign, rival, snapshot))

    content = asyncio.run(trained(name))
    digest = hashlib.sha256(content).hexdigest()
    location = f"https://fixture.private.blob.vercel-storage.com/models/local/v1/{digest}.pkl"
    kind = "classifier" if name == "workflow_success_predictor" else "forecaster"
    sql.execute("""INSERT INTO trained_models VALUES
                   ('local',%s,%s,NULL,%s,'deployed',1,1,NULL,NULL,NULL,now(),now(),NULL)""",
                (org, CATALOG_MODEL_NAMES[name], kind))
    sql.execute("INSERT INTO model_versions VALUES ('local',1,%s)", (location,))

    def download(request):
        assert request.method == "GET" and str(request.url) == location
        return httpx.Response(200, content=content)

    fetch = Mock(side_effect=download)
    monkeypatch.setattr(registry, "httpx", SimpleNamespace(
        AsyncClient=lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(fetch), **kw)))
    model_registry = registry.ModelRegistry()
    monkeypatch.setattr(registry, "get_settings", lambda: settings)
    monkeypatch.setattr(registry, "get_model_registry", lambda: model_registry)
    for path in ("app.auth.dependencies._get_cached_service_client", "app.ml.training_consent.get_supabase_client",
                 "app.ml.registry.get_supabase_client", "app.ml.feature_extraction.get_supabase_client",
                 "app.workflows.repository.get_supabase_client"):
        monkeypatch.setattr(path, lambda *_: db)
    monkeypatch.setattr("app.services.company_intelligence_orchestrator.run_company_intelligence_for_org_sync", Mock())
    collect = Mock(wraps=feature_extraction.collect_workflow_run_features)
    monkeypatch.setattr(feature_extraction, "collect_workflow_run_features", collect)
    recommend = fixed_context(monkeypatch, settings)
    app = FastAPI()
    app.include_router(intelligence_engine.router)
    app.include_router(ml_admin.router)
    app.dependency_overrides[get_settings] = lambda: settings

    def signed(actor, workspace=org):
        token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                            "exp": int(time.time()) + 300}, settings.supabase_jwt_secret, algorithm="HS256")
        return {"Authorization": "Bearer " + token, "x-org-id": workspace}

    question = {"question": "Forecast operations workflow duration against tomorrow's deadline."}
    path = "/api/intelligence/ask"
    headers = signed(admin)

    def permission(state):
        response = client.post("/api/admin/ml/training-permissions/" + name, headers=headers, json={
            "state": state, "scope_digest": training_disclosure(name)["scope_digest"],
        })
        assert response.status_code == 200
        assert sql.execute("SELECT settings->'model_training_consents'->(%s::text)->>'state' FROM organizations WHERE id=%s",
                           (name, org)).fetchone() == (state,)

    def ask():
        response = client.post(path, json=question, headers=headers)
        assert response.status_code == 200 and foreign not in response.text
        body = response.json()
        assert body["classification"]["requires_prediction"] and not body["classification"]["requires_action"]
        assert body["advisory_only"] and not body["actions_taken"] and not body["actions_pending_approval"]
        recommend.assert_awaited_with(org, question["question"])
        return body

    def admitted(body):
        prediction = body["enrichments"]["prediction"]
        assert prediction["domain"] == "operations" and prediction["status"] == "available"
        card = prediction["predictions"][name]
        assert card["status"] == "ok" and card["advisory_only"] and not card["used_fallback"]
        assert card["run_ids"] == [run] and card["registry_ref"] == {"model_id": "local", "version": 1}
        assert "observed workflow runs" in card["scope_note"]
        assert any(source.get("type") == "prediction" for source in body["sources"])
        assert len(card["predictions"]) == 1
        if name == "workflow_success_predictor":
            assert card["predictions"][0] in {"success", "failure"}
        else:
            assert card["predictions"][0] > 0
        proof = card["execution_evidence"]
        assert proof["recorded"] and proof["scope"] == "inference_execution_only"
        assert sql.execute("""SELECT prediction->'execution_evidence'->>'trace_id' FROM model_predictions
                              WHERE org_id=%s AND model_id='local' AND version=1 AND input_hash=%s
                              AND prediction->'execution_evidence'->>'catalog_model'=%s
                              AND prediction->'execution_evidence'->>'source'='predictive_operations'""",
                           (org, "invocation:" + proof["trace_id"], name)).fetchall() == [(proof["trace_id"],)]
        return card["predictions"]

    def withheld(body, status):
        assert run not in json.dumps(body) and not any(s.get("type") == "prediction" for s in body["sources"])
        if status == "off":
            assert body["intelligence_overview_policy"]["predictive"] == "off"
            assert "prediction" not in body["enrichments"]
        else:
            prediction = body["enrichments"]["prediction"]
            assert prediction["status"] == "insufficient_data"
            assert prediction["predictions"][name] == {"status": status, "advisory_only": True}

    with TestClient(app) as client:
        assert client.post(path, json=question).status_code == 401
        assert client.post(path, json=question, headers=signed(member)).status_code == 403
        assert client.post(path, json=question, headers=signed(admin, rival)).status_code == 403
        permission("approved")
        generic = client.post("/api/intelligence/forecast", headers=headers,
                              json={"metric": "operations workflow duration", "horizon_days": 1})
        assert generic.status_code == 200
        assert generic.json()["advisory_only"] and not generic.json()["actions_taken"]
        assert run not in generic.text and foreign not in generic.text
        missing = ask()
        withheld(missing, "not_available")
        collect.assert_called_once()
        fetch.assert_not_called()

        # Independently timestamp the fixture interval. No scored value supplies the observation.
        sql.execute("UPDATE workflow_runs SET completed_at=clock_timestamp(), status='completed' WHERE id=%s", (run,))
        sql.execute("""INSERT INTO workflow_steps(run_id,org_id,status,started_at,completed_at,step_index)
                       SELECT id,org_id,status,created_at,completed_at,0 FROM workflow_runs WHERE id=%s""", (run,))
        elapsed = sql.execute("""SELECT floor(extract(epoch FROM completed_at-created_at)*1000)::bigint
                                 FROM workflow_runs WHERE id=%s AND duration_ms IS NULL""", (run,)).fetchone()[0]
        measured = feature_extraction.collect_workflow_run_features(settings, org, client=db)
        assert elapsed > 0 and [(row["run_id"], row["duration_ms"]) for row in measured] == [(run, elapsed)]
        assert measured[0]["step_count"] == 1
        enabled = ask()
        first = admitted(enabled)
        collect.reset_mock()
        sql.execute("""UPDATE intelligence_overview_profiles SET capabilities=capabilities ||
                       '{"predictive":{"enabled":false}}'::jsonb WHERE org_id=%s""", (org,))
        disabled = ask()
        withheld(disabled, "off")
        sql.execute("UPDATE intelligence_overview_profiles SET capabilities=capabilities-'predictive' WHERE org_id=%s", (org,))
        permission("revoked")
        revoked = ask()
        withheld(revoked, "dormant")
        collect.assert_not_called()
        assert fetch.call_count == 1
        permission("approved")
        replay = ask()
        assert admitted(replay) == first
        assert enabled["answer"] == disabled["answer"] == revoked["answer"] == replay["answer"]
        sql.execute("UPDATE workflow_runs SET definition_snapshot=NULL WHERE id=%s", (run,))
        withheld(ask(), "not_available")
        assert fetch.call_count == 2
        assert sql.execute("SELECT count(*),count(DISTINCT input_hash) FROM model_predictions").fetchone() == (2, 2)
