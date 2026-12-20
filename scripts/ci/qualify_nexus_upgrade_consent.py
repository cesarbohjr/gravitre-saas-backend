"""NEXUS-LEARN-001 F4. Signed admin upgrade against disposable PostgREST."""
import asyncio
import secrets
import time
from unittest.mock import Mock
from uuid import uuid4

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.config import Settings, get_settings
from app.ml.training_consent import training_disclosure
from app.routers import admin_intelligence, ml_admin
from app.services.adaptive_learning_service import AdaptiveLearningService
from app.services.ml_upgrade_service import MLUpgradeService
from tests.db import test_workflow_forecasts_signed_pg as forecasts
from tests.db.test_workflow_forecasts_signed_pg import storage  # noqa: F401

PATH = "/api/admin/intelligence/ml-upgrades/run"
STEP = "org_adaptive_learning"
FLAG = "domain_adaptive_learning_enabled"


@pytest.fixture
def upgrade(request, monkeypatch):
    # The same service role can really update settings. Observe committed writes
    # independently, even if a second write later restores the previous value.
    monkeypatch.setattr(forecasts, "SCHEMA", forecasts.SCHEMA + """
        CREATE TABLE agent_action_outcomes(id bigserial PRIMARY KEY, org_id uuid);
        GRANT SELECT ON agent_action_outcomes TO service_role;
    """)
    sql, db, url = request.getfixturevalue("storage")
    org, rival, admin, member = (str(uuid4()) for _ in range(4))
    sql.execute("INSERT INTO organizations(id) VALUES (%s),(%s)", (org, rival))
    sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin'),(%s,%s,'member')",
                (org, admin, org, member))
    sql.execute("INSERT INTO agent_action_outcomes(org_id) SELECT %s FROM generate_series(1,80)", (rival,))
    settings = Settings(app_env="test", supabase_url=url, supabase_anon_key="fixture",
                        supabase_service_role_key="fixture", supabase_jwt_secret=secrets.token_hex(32),
                        domain_adaptive_learning_enabled=False)
    for path in ("app.auth.dependencies._get_cached_service_client",
                 "app.services.org_learning_profile_service.get_supabase_client",
                 "app.services.ml_upgrade_service.get_supabase_client", "app.ml.training_consent.get_supabase_client"):
        monkeypatch.setattr(path, lambda *_: db)
    # Only F4 may run. Keep real dependency checks, dispatcher, count and profile IO.
    assert STEP in MLUpgradeService.UPGRADE_STEPS
    monkeypatch.setattr(MLUpgradeService, "UPGRADE_STEPS", (STEP,))
    monkeypatch.setattr("app.services.company_intelligence_orchestrator.run_company_intelligence_for_org_sync", Mock())
    app = FastAPI()
    app.include_router(admin_intelligence.router)
    app.include_router(ml_admin.router)
    app.dependency_overrides[get_settings] = lambda: settings

    def signed(actor, workspace=org):
        token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                            "exp": int(time.time()) + 300}, settings.supabase_jwt_secret, algorithm="HS256")
        return {"Authorization": "Bearer " + token, "x-org-id": workspace}

    def state():
        with psycopg.connect(sql.info.dsn) as reader:
            reader.execute("SET TRANSACTION READ ONLY")
            return reader.execute("SELECT id, xmin::text, settings FROM organizations ORDER BY id").fetchall()

    def enabled():
        return asyncio.run(AdaptiveLearningService(settings).is_enabled_for_org(org))

    def add(n):
        sql.execute("INSERT INTO agent_action_outcomes(org_id) SELECT %s FROM generate_series(1,%s)", (org, n))

    def profile(value):
        data = {"learning_profile": {FLAG: value, "segments": {"kept": {}}}, "keep": "unchanged"}
        sql.execute("UPDATE organizations SET settings=%s WHERE id=%s", (Jsonb(data), org))

    with TestClient(app) as http:
        def run(count, expected, *, active=False, source=None):
            before = state()
            response = http.post(PATH, headers=signed(admin))
            assert response.status_code == 200
            result = response.json()
            assert result["org_id"] == org and set(result) == {"org_id", "completed_at", STEP}
            step = result[STEP]
            assert step.get("outcome_events") == count, step.get("status")
            assert (enabled(), state() == before) == (active, True)
            assert step["status"] == expected
            if source:
                assert step["source"] == source
            else:
                assert step["required"] == 50
            return step

        yield http, sql, org, rival, admin, member, signed, run, state, enabled, add, profile, settings


def test_upgrade_cannot_opt_in_at_threshold_or_on_replay(upgrade):
    http, _, _, rival, admin, member, signed, run, state, enabled, add, _, _ = upgrade
    before = state()
    assert http.post(PATH).status_code == 401
    assert http.post(PATH, headers=signed(member)).status_code == 403
    assert http.post(PATH, headers=signed(admin, rival)).status_code == 403
    assert state() == before and not enabled()
    add(49)
    run(49, "waiting")
    add(1)
    run(50, "consent_required")
    add(1)
    run(51, "consent_required")
    run(51, "consent_required")


def test_upgrade_respects_existing_flags_and_refuses_malformed_profile(upgrade):
    _, _, _, _, _, _, _, run, _, enabled, add, profile, settings = upgrade
    add(65)
    profile(True)
    assert enabled()
    run(65, "enabled", active=True, source="org_profile")
    profile(False)
    run(65, "consent_required")
    profile("false")
    run(65, "consent_required")
    profile(False)
    settings.domain_adaptive_learning_enabled = True
    run(65, "enabled", active=True, source="global")
    settings.domain_adaptive_learning_enabled = False
    assert not enabled()


def test_training_permission_is_separate_from_adaptation(upgrade):
    http, sql, org, _, admin, _, signed, run, _, enabled, add, _, _ = upgrade
    add(50)
    model = "workflow_duration_forecaster"
    for permission in ("approved", "revoked"):
        result = http.post("/api/admin/ml/training-permissions/" + model, headers=signed(admin),
                           json={"state": permission, "scope_digest": training_disclosure(model)["scope_digest"]})
        assert result.status_code == 200
        assert sql.execute("SELECT settings->'model_training_consents'->(%s::text)->>'state' "
                           "FROM organizations WHERE id=%s", (model, org)).fetchone() == (permission,)
        assert not enabled()
        run(50, "consent_required")
