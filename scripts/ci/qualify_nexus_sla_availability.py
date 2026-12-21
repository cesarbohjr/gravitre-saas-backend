"""NEXUS-LEARN-001: distinguish SLA diagnostics from support decisions.

Use the existing synthetic risk-model fixture and real signed admin routers.
No training endpoint, consent change, catalog mutation or external service.
A diagnostic score must not become a support alert or a learning observation.
"""
import asyncio
import hashlib
import json
import secrets
import time
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.ai_architecture_registry import AI_ARCHITECTURE_REGISTRY
from app.config import Settings, get_settings
from app.ml import genome_coverage, registry
from app.ml.bound_risk_training import risk_training_rows
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.ml.predictive_ops_models import SLA_FEATURE_KEYS, SlaBreachPredictor
from app.ml.training_consent import SETTINGS_KEY, training_disclosure
from app.routers import admin_intelligence, ai_architecture_admin, ml_admin
from app.services.predictive_operations_engine import PredictiveOperationsEngine
from tests.db.test_workflow_forecasts_signed_pg import storage  # noqa: F401
from tests.ml.test_phase1_bound_risk_models import records

MODEL = "sla_breach_predictor"
VERIFY = f"/api/admin/ml/models/{MODEL}/verify-inference"
SUMMARY = "/api/admin/intelligence/predictive-ops/domain/support"


def test_register_and_executable_routes():
    manifest = genome_coverage.load_manifest()
    errors = genome_coverage.validate(manifest)
    assert not errors, errors
    summary = genome_coverage.summary(manifest)
    print("Register", summary["total"], summary["blockers"], "closed", summary["gate_closed"])
    assert MODEL in PredictiveOperationsEngine.DOMAIN_PREDICTION_PACKS["support"]
    assert MODEL in PredictiveOperationsEngine.PER_ENTITY_FEATURE_MODELS
    # F7: the advertised status URL and the domain engine have different handlers.
    status = AI_ARCHITECTURE_REGISTRY["predictive_operations"]["endpoint"]
    assert status == "/api/admin/intelligence/predictive-ops"
    for router, method, path, endpoint in (
        (ai_architecture_admin.router, "GET", status, ai_architecture_admin.get_predictive_ops),
        (admin_intelligence.router, "GET", status + "/domain/{domain}", admin_intelligence.get_predictive_ops_domain),
        (ml_admin.router, "POST", VERIFY.replace(MODEL, "{model_name}"), ml_admin.verify_ml_inference),
    ):
        route, = [r for r in router.routes if r.path == path and method in r.methods]
        assert route.endpoint is endpoint


def test_signed_sla_diagnostic_is_not_a_ticket_alert(storage, monkeypatch):
    sql, db, url = storage
    org, revoked, foreign, admin, member = (str(uuid4()) for _ in range(5))
    settings = Settings(app_env="test", supabase_url=url, supabase_anon_key="fixture",
                        supabase_service_role_key="fixture", supabase_jwt_secret=secrets.token_hex(32),
                        blob_read_write_token="vercel_blob_rw_fixture_synthetic", blob_store_id="fixture")
    disclosure = training_disclosure(MODEL)
    for tenant, state in ((org, "approved"), (revoked, "revoked")):
        policy = {SETTINGS_KEY: {MODEL: {"state": state, "actor_id": admin,
                  "scope_digest": disclosure["scope_digest"], "sharing_scope": disclosure["sharing_scope"]}}}
        sql.execute("INSERT INTO organizations VALUES (%s,%s)", (tenant, Jsonb(policy)))
        sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')", (tenant, admin))
    sql.execute("INSERT INTO organizations(id) VALUES (%s)", (foreign,))
    sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (org, member))
    before = sql.execute("SELECT id, settings FROM organizations ORDER BY id").fetchall()

    # Build an in-memory fixture only. No application training, publication or learning jobs.
    samples = records(SLA_FEATURE_KEYS)
    rows, labels, split = risk_training_rows(samples, include_split=True)
    assert (len(rows), split["training_split"]) == (80, 64)
    model = SlaBreachPredictor()
    asyncio.run(model.train(rows, labels, **split))
    content = model.save()
    digest = hashlib.sha256(content).hexdigest()
    dataset = hashlib.sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest()
    location = f"https://fixture.private.blob.vercel-storage.com/models/local/v1/{digest}.pkl"
    sql.execute("""INSERT INTO trained_models VALUES
        ('local',%s,%s,NULL,'classifier','deployed',1,1,NULL,NULL,NULL,now(),now(),NULL)""",
                (org, CATALOG_MODEL_NAMES[MODEL]))
    sql.execute("INSERT INTO model_versions VALUES ('local',1,%s)", (location,))

    def download(request):
        assert request.method == "GET" and str(request.url) == location
        return httpx.Response(200, content=content)

    fetch = Mock(side_effect=download)
    monkeypatch.setattr(registry, "httpx", SimpleNamespace(
        AsyncClient=lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(fetch), **kw)))
    local = registry.ModelRegistry()
    monkeypatch.setattr(registry, "get_settings", lambda: settings)
    monkeypatch.setattr(registry, "get_model_registry", lambda: local)
    for path in ("app.auth.dependencies._get_cached_service_client", "app.ml.training_consent.get_supabase_client",
                 "app.ml.model_catalog.get_supabase_client", "app.ml.registry.get_supabase_client", "app.workflows.repository.get_supabase_client"):
        monkeypatch.setattr(path, lambda *_: db)

    scores = []
    predict = SlaBreachPredictor.predict_structured

    async def observed(self, **kw):
        scores.append(kw.get("org_id"))
        return await predict(self, **kw)

    monkeypatch.setattr(SlaBreachPredictor, "predict_structured", observed)
    app = FastAPI()
    app.include_router(ml_admin.router)
    app.include_router(admin_intelligence.router)
    app.dependency_overrides[get_settings] = lambda: settings

    def signed(actor, tenant=org):
        token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                            "exp": int(time.time()) + 300}, settings.supabase_jwt_secret, algorithm="HS256")
        return {"Authorization": "Bearer " + token, "x-org-id": tenant}

    with TestClient(app) as http:
        payload = {"inputs": {"inputs": rows[-2:]}}
        for headers, expected in (({}, 401), (signed(member), 403), (signed(admin, foreign), 403)):
            assert http.post(VERIFY, headers=headers, json=payload).status_code == expected
            assert http.get(SUMMARY, headers=headers).status_code == expected
        denied = http.post(VERIFY, headers=signed(admin, revoked), json=payload)
        assert denied.status_code == 200 and denied.json()["inference_health"] == "not_verified"
        assert denied.json()["result"]["reason"] == "training_permission_inactive"
        assert not scores and not fetch.called

        headers = signed(admin)
        response = http.post(VERIFY, headers=headers, json=payload)
        assert response.status_code == 200
        body = response.json()
        assert body["org_id"] == org and body["inference_health"] == "verified"
        result = body["result"]
        assert result["model"] == MODEL and result["advisory_only"] and not result["used_fallback"]
        assert result["registry_ref"] == {"model_id": "local", "version": 1}
        assert not result["execution_evidence"]["recorded"]
        low, high = result["predictions"]
        assert low["risk_score"] < .25 and high["risk_score"] > .75
        assert scores == [org, org] and fetch.called
        fetch.reset_mock()
        start = time.perf_counter()
        response = http.get(SUMMARY, headers=headers)
        elapsed = round(1000 * (time.perf_counter() - start), 1)
        assert response.status_code == 200 and fetch.called
        pack = response.json()
        assert pack["domain"] == "support" and pack["advisory_only"]
        card = pack["predictions"][MODEL]
        assert card["status"] == "not_available" and card["reason"] == "no_features"
        assert card["advisory_only"] and "risk_score" not in card and scores == [org, org]
        alerts = asyncio.run(PredictiveOperationsEngine(settings).generate_early_warning_alerts(
            org, domains=["support"], precomputed={"support": pack}, persist_suggestions=False))
        assert alerts == []
        assert sql.execute("SELECT count(*) FROM model_predictions").fetchone() == (0,)
        assert sql.execute("SELECT id, settings FROM organizations ORDER BY id").fetchall() == before
        print("SLA diagnostic artifact v1", digest, "dataset", dataset)
        print("signed diagnostic verified, revoked withheld, support no_features, zero alerts and prediction logs",
              "summary_ms", elapsed, "summary_fixture_fetches", fetch.call_count)
