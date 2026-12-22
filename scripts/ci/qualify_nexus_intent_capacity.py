"""NEXUS-LEARN-001. Signed, read-only support-volume question, no provider access."""
import asyncio
import hashlib
import json
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import dependencies
from app.config import get_settings
from psycopg.types.json import Jsonb

from app.ml import bound_training_data, intelligence_training, model_catalog, registry, training_consent
from app.ml.capacity_series import load_daily_capacity_series
from app.ml.causal_analysis import CausalImpactAnalyzer
from app.ml.classifiers import IntentClassifier
from app.ml.predictive_ops_models import CapacityForecaster
from app.services import intelligence_router as routing
from app.services.domain_intelligence_service import DomainIntelligenceService
from app.services.intelligence_overview_policy import normalize_policy
from app.services.task_classifier import TaskClassifier
from app.routers import intelligence_engine as endpoint
from tests.db.pg_harness import pg_cluster
from tests.db.test_objective_receipt_outcome_pg import Client

ORG, ADMIN, MEMBER, OTHER = [str(UUID(int=n)) for n in range(40, 44)]
ASK = "/api/intelligence/ask"
QUESTION = "How many support tickets are expected next week?"
UNRELATED = "Where are office hours posted?"
DDL = f"""
CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb);
CREATE TABLE agent_action_outcomes(org_id uuid, target_entity_type text, target_entity_id uuid,
    metric_name text, metric_value_after int, measured_at timestamptz);
CREATE TABLE trained_models(id text PRIMARY KEY, org_id uuid, name text, model_type text, base_model text,
    description text, status text DEFAULT 'deployed', current_version int DEFAULT 1, deployed_version int DEFAULT 1,
    dataset_id text, task_type text, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now(),
    created_by text);
CREATE TABLE model_versions(model_id text, version int, artifact_url text);
CREATE TABLE platform_admins(user_id uuid PRIMARY KEY);
CREATE TABLE organization_members(org_id uuid, user_id uuid, role text, created_at timestamptz DEFAULT now());
INSERT INTO organization_members(org_id,user_id,role)
VALUES ('{ORG}','{ADMIN}','admin'), ('{ORG}','{MEMBER}','member');
"""


def headers(actor=ADMIN, org=ORG):
    settings = get_settings()
    now = int(time.time())
    token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                        "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
    return {"Authorization": f"Bearer {token}", "x-org-id": org}


@pytest.fixture
def signed(monkeypatch):
    app = FastAPI()
    app.include_router(endpoint.router)
    with pg_cluster(DDL) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as db, TestClient(app) as http:
        client = Client(db)
        monkeypatch.setattr(dependencies, "_get_cached_service_client", lambda _: client)
        yield http, client


def test_signed_ask_passes_the_requesting_member(signed, monkeypatch):
    http, _ = signed
    route = AsyncMock(return_value={})
    monkeypatch.setattr(endpoint, "get_intelligence_router", lambda _: SimpleNamespace(route=route))
    body = {"question": QUESTION}
    assert http.post(ASK, json=body).status_code == 401
    assert http.post(ASK, json=body, headers=headers(MEMBER)).status_code == 403
    assert http.post(ASK, json=body, headers=headers(ADMIN, OTHER)).status_code == 403
    route.assert_not_awaited()
    assert http.post(ASK, json=body, headers=headers()).status_code == 200
    route.assert_awaited_once_with(ORG, ADMIN, QUESTION, surface="api_ask", mode="standard")


ROOT = Path("../evidence")
INTENT, CAPACITY = "intent_classifier", "capacity_forecaster"


def policy(intent="approved", capacity="approved"):
    records = {}
    for name, state in ((INTENT, intent), (CAPACITY, capacity)):
        disclosure = training_consent.training_disclosure(name)
        records[name] = dict(state=state, actor_id=ADMIN, scope_digest=disclosure["scope_digest"],
                             sharing_scope=disclosure["sharing_scope"], policy_version=disclosure["policy_version"])
    return Jsonb({training_consent.SETTINGS_KEY: records})


async def models(client, history):
    # Storage adapters only. Fresh synthetic model bytes never leave this process.
    db = client.db
    volumes = Counter(row["created"][:10] for row in history["events"])
    assert len(volumes) == 28 and max(volumes) < history["origin"]
    for day, count in volumes.items():
        db.execute("INSERT INTO agent_action_outcomes VALUES (%s,'organization',%s,'ticket_volume',%s,%s)",
                   (ORG, ORG, count, day + "T23:59:00Z"))
    series = load_daily_capacity_series(client, ORG)
    assert len(series) == 28
    for name in (INTENT, CAPACITY):
        assert await training_consent.training_is_approved(ORG, name, get_settings())
    capacity = CapacityForecaster()
    metrics = await capacity.train([], time_series=series)
    assert metrics.mae <= metrics.custom_metrics["one_day_naive_mae"]
    queries = [
        (f"{topic} for {team} in {month}", label)
        for label, topic in (("analytics", "Expected support tickets next week"),
                             ("general", "Where to find office hours"))
        for team in ("billing", "delivery", "onboarding", "retention", "orders")
        for month in ("January", "February", "March", "April", "May", "June")
    ]
    assert len(queries) >= intelligence_training.MIN_QUERY_ROWS
    assert all(q not in (QUESTION, UNRELATED) for q, _ in queries)
    intent = IntentClassifier()
    await intent.train_from_text([q for q, _ in queries], [label for _, label in queries])
    artifacts = {}
    for name, model in ((INTENT, intent), (CAPACITY, capacity)):
        artifacts[name] = model.save()
        db.execute("INSERT INTO trained_models(id,org_id,name,model_type,base_model) VALUES (%s,%s,%s,%s,%s)",
                   (name, ORG, intelligence_training.CATALOG_MODEL_NAMES[name], model.model_type.value, name))
        db.execute("INSERT INTO model_versions VALUES (%s,1,%s)", (name, "fixture/" + name))
    assert await registry.get_model_registry().list_models(org_id=OTHER) == []
    return artifacts


def offline_router(patch):
    # Keep the signed endpoint, understanding rules, clarification, classification,
    # policy, domain pack, catalog and final source projection in the application.
    service = routing.IntelligenceRouter.__new__(routing.IntelligenceRouter)
    service.settings = get_settings()
    service._task_classifier = TaskClassifier(service.settings)
    service._understanding = routing.get_contextual_understanding_service(service.settings)
    service._clarification = routing.get_clarification_engine(service.settings)
    patch.setattr(DomainIntelligenceService, "_load_org_domain_hints", AsyncMock(return_value={}))
    patch.setattr(DomainIntelligenceService, "_classify_by_llm", AsyncMock(return_value={}))
    patch.setattr(endpoint, "get_intelligence_router", lambda _: service)
    service._context_assembler = SimpleNamespace(assemble=AsyncMock(side_effect=lambda *_: {}))
    service._model_selector = SimpleNamespace(select=AsyncMock(return_value={}))
    service._consensus = SimpleNamespace(refine_if_warranted=AsyncMock(return_value={}))
    service._guidance = SimpleNamespace(get_suggestions=AsyncMock(return_value=[]))
    service._outcome_tracker = Mock()
    service._get_adaptive_context = AsyncMock(return_value={"status": "disabled"})
    patch.setattr(routing, "load_chat_dialogue_settings", AsyncMock(return_value={}))
    patch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: normalize_policy({}))
    patch.setattr(routing, "get_model_router", lambda: SimpleNamespace(should_trigger_agent_debate=lambda *_: False))
    patch.setattr(routing, "get_decision_intelligence_service",
                  lambda *_: SimpleNamespace(recommend_next_action=AsyncMock(return_value={})))
    patch.setattr(routing, "resolve_average_source_reliability", AsyncMock(return_value=None))
    patch.setattr(routing, "get_confidence_scorer", lambda: SimpleNamespace(compute_with_calibration=lambda *a, **kw: .55))
    patch.setattr(routing, "get_explanation_generator", lambda: SimpleNamespace(explain=AsyncMock(return_value="Fixture")))
    patch.setattr("app.services.intelligence_visibility_service.get_intelligence_visibility_service",
                  lambda *_: SimpleNamespace(is_enabled=lambda: False))
    pairs = Mock(return_value=[])
    patch.setattr(CausalImpactAnalyzer, "_load_pairs", pairs)
    snapshot = AsyncMock(return_value={})
    patch.setattr("app.services.correlational_causal_context.get_outcome_attribution_service",
                  lambda *_: SimpleNamespace(load_admin_outcomes_snapshot=snapshot))
    return service


def test_intent_routes_measurable_support_forecast(signed, monkeypatch):
    http, client = signed
    db = client.db
    for module in (registry, model_catalog, training_consent):
        monkeypatch.setattr(module, "get_supabase_client", lambda _: client)
    # Support-pack siblings also inspect model bindings through their own
    # imported repository. Resolve them on this same scratch database so a
    # nonexistent REST service cannot consume the shared enrichment timeout.
    bound_store = Mock(return_value=client)
    monkeypatch.setattr(bound_training_data, "get_supabase_client", bound_store)
    db.execute("INSERT INTO organizations VALUES (%s,%s)", (ORG, policy()))
    history = json.loads((ROOT / "history.json").read_bytes())
    payloads = asyncio.run(models(client, history))
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}
    service = offline_router(monkeypatch)
    loads, capacities, checks = [], [], []
    approved = training_consent.training_is_approved
    predict = CapacityForecaster.predict_structured
    observations = []

    async def audit_consent(org_id, name, settings):
        value = await approved(org_id, name, settings)
        if name in (INTENT, CAPACITY):
            checks.append((name, value))
        return value

    async def download(url, *, model_id, version):
        assert url == "fixture/" + model_id and version == 1
        loads.append((model_id, version))
        return payloads[model_id]

    async def observe(model, **kwargs):
        capacities.append(kwargs["org_id"])
        try:
            result = await predict(model, **kwargs)
        except Exception as failure:
            observations.append(type(failure).__name__)
            raise
        observations.append(result.get("status"))
        return result

    monkeypatch.setattr(training_consent, "training_is_approved", audit_consent)
    monkeypatch.setattr(registry.get_model_registry(), "_download_artifact", download)
    monkeypatch.setattr(CapacityForecaster, "predict_structured", observe)
    results = {}
    for arm in ("missing", "approved", "revoked", "unrelated", "capacity_revoked"):
        # Primary pair differs only in presence of the intent registry pointer.
        # The same consent and capacity artifact are retained for both.
        present = arm != "missing"
        active = arm not in ("missing", "revoked")
        db.execute("UPDATE trained_models SET deployed_version=%s WHERE id=%s", (1 if present else None, INTENT))
        db.execute("UPDATE organizations SET settings=%s WHERE id=%s",
                   (policy("revoked" if arm == "revoked" else "approved",
                           "revoked" if arm == "capacity_revoked" else "approved"), ORG))
        assert db.execute("SELECT deployed_version FROM trained_models WHERE id=%s AND org_id=%s",
                          (CAPACITY, ORG)).fetchall() == [(1,)]
        access = training_consent.load_training_consents(ORG, get_settings())
        assert training_consent.consent_is_approved(access, CAPACITY) == (arm != "capacity_revoked")
        question = UNRELATED if arm == "unrelated" else QUESTION
        bound_store.reset_mock()
        loads.clear()
        capacities.clear()
        checks.clear()
        service._context_assembler.assemble.reset_mock()
        start = time.perf_counter_ns()
        response = http.post(ASK, json={"question": question}, headers=headers())
        elapsed = time.perf_counter_ns() - start
        assert response.status_code == 200
        answer = response.json()
        assert service._context_assembler.assemble.await_args.args[:3] == (ORG, ADMIN, question)
        assert answer["advisory_only"] and not answer["actions_taken"] and not answer["actions_pending_approval"]
        cls = answer["classification"]
        assert (INTENT, arm != "revoked") in checks
        assert cls["artifact_loaded"] is active
        assert loads.count((INTENT, 1)) == int(active)
        expected = active and arm != "unrelated"
        assert cls["intent"] == ("data_analysis" if expected else "question_answering")
        assert cls["requires_prediction"] is expected
        assert bound_store.called is expected
        sources = [s for s in answer["sources"] if s.get("type") == "prediction"]
        if arm == "approved":
            assert (CAPACITY, True) in checks and (CAPACITY, 1) in loads
            assert capacities == [ORG]
            if len(sources) != 1:
                pack = answer["enrichments"].get("prediction") or {}
                statuses = {k: v.get("status") for k, v in pack.get("predictions", {}).items()}
                raise AssertionError(
                    f"Expected one forecast source, got {len(sources)}. "
                    f"Predictor={observations}, pack={pack.get('status')}/{pack.get('reason')}, "
                    f"models={statuses}, action={cls.get('requires_action')}, elapsed_ms={elapsed // 10**6}"
                )
            [source] = sources
            assert source["advisory_only"] and source["data"] == answer["enrichments"]["prediction"]
            pack = source["data"]
            assert pack["domain"] == "support"
            forecast = pack["predictions"][CAPACITY]["prediction"]
            assert forecast["status"] == "ok" and forecast["sample_days"] == 28
            assert forecast["forecast_dates"] == history["dates"]
        else:
            assert not sources and not capacities and (CAPACITY, 1) not in loads
            if arm == "capacity_revoked":
                assert (CAPACITY, False) in checks
        results[arm] = dict(origin=history["origin"], question=question, response=answer, elapsed_ns=elapsed,
                            registry_reads=list(loads), consent=list(checks), model_sha256=hashes,
                            capacity_calls=len(capacities), binding_reads=bound_store.call_count)
    assert datetime.now(UTC).date().isoformat() == history["origin"]
    with (ROOT / "sealed.json").open("x") as stream:
        json.dump(results, stream, sort_keys=True, allow_nan=False)
