"""NEXUS-LEARN-001 F6. Signed executive advice with synthetic, provider-free inputs."""
# Final M1 build check, one run on this commit (replaces 3a706004).
import secrets
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.routers import assistant
from app.services import advisor_mode_engine, decision_intelligence_service
from tests.db.test_workflow_forecasts_signed_pg import storage  # noqa: F401

PATH = "/api/assistant/advisor-brief/executive"


@pytest.fixture
def executive(storage, monkeypatch):
    sql, db, url = storage
    org, rival, member = (str(uuid4()) for _ in range(3))
    sql.execute("INSERT INTO organizations(id) VALUES (%s),(%s)", (org, rival))
    sql.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (org, member))
    settings = Settings(app_env="test", supabase_url=url, supabase_anon_key="fixture",
                        supabase_service_role_key="fixture", supabase_jwt_secret=secrets.token_hex(32))
    monkeypatch.setattr("app.auth.dependencies._get_cached_service_client", lambda _: db)
    monkeypatch.setattr(assistant, "get_supabase_client", lambda _: db)
    engine = advisor_mode_engine.AdvisorModeEngine(settings)
    monkeypatch.setattr(advisor_mode_engine, "get_advisor_mode_engine", lambda _: engine)
    signals = AsyncMock(return_value={"title": "Fixture operations", "departments": [], "top_risks": []})
    monkeypatch.setattr(engine._signals, "generate_executive_brief", signals)
    monkeypatch.setattr(engine._quality, "filter_advisor_actions", AsyncMock(return_value=[]))
    decide = AsyncMock(return_value={"recommendations": [{"action": "fixture-private-action"}]})
    monkeypatch.setattr(decision_intelligence_service, "get_decision_intelligence_service",
                        lambda _: SimpleNamespace(recommend_next_action=decide))
    app = FastAPI()
    app.include_router(assistant.router)
    app.dependency_overrides[get_settings] = lambda: settings
    token = jwt.encode({"sub": member, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                        "exp": int(time.time()) + 300}, settings.supabase_jwt_secret, algorithm="HS256")
    headers = {"Authorization": "Bearer " + token, "x-org-id": org}

    with TestClient(app) as http:
        assert http.get(PATH).status_code == 401
        assert http.get(PATH, headers={**headers, "x-org-id": rival}).status_code == 403
        signals.assert_not_awaited()

        def read():
            response = http.get(PATH, headers=headers)
            assert response.status_code == 200
            body = response.json()
            assert body["mode"] == "advisor_executive" and body["advisory_only"] is True
            assert body["title"] == "Fixture operations" and body["recommended_actions"] == []
            assert "fixture-private" not in response.text and rival not in response.text
            return body["research_summary"]

        yield engine._research, read, org, decide


def test_signed_executive_brief_uses_real_research_contract(executive, monkeypatch):
    research, read, org, decide = executive
    calls = []

    async def collect(tenant, topic, *, depth):
        calls.append((tenant, topic, depth))
        return {"findings": [{"summary": "  " + topic + " finding  ", "source_credibility": 0.8}],
                "sources": [{"id": "fixture-private-source"}]}

    # The real executive producer determines the shape, including key_findings.
    monkeypatch.setattr(research, "research", collect)
    summary = read()
    assert calls == [(org, "business health", "deep"), (org, "operations", "deep")]
    decide.assert_awaited_once_with(org, "business health; operations")
    assert summary == "business health finding\noperations finding"


def test_signed_executive_brief_withholds_unusable_research(executive, monkeypatch):
    research, read, _, _ = executive
    for payload in ({}, {"key_findings": []}, {"key_findings": ["  "]},
                    {"key_findings": "wrong shape", "summary": "do not use"},
                    {"key_findings": ["partial", {"summary": "wrong type"}]},
                    {"key_findings": ["invalid"], "advisory_only": False},
                    {"summary": ["invalid"]}, {"headline": 42}, None, []):
        monkeypatch.setattr(research, "generate_executive_brief", AsyncMock(return_value=payload))
        assert read() is None
    monkeypatch.setattr(research, "generate_executive_brief", AsyncMock(side_effect=TimeoutError()))
    assert read() is None


def test_signed_executive_brief_respects_text_boundary(executive, monkeypatch):
    research, read, _, _ = executive
    for key in ("summary", "headline"):
        monkeypatch.setattr(research, "generate_executive_brief", AsyncMock(return_value={key: "Legacy brief"}))
        assert read() == "Legacy brief"
    malformed = {"key_findings": ["x" * 201], "advisory_only": True}
    monkeypatch.setattr(research, "generate_executive_brief", AsyncMock(return_value=malformed))
    assert read() is None
    overflow = {"key_findings": ["x"] * 11, "advisory_only": True}
    monkeypatch.setattr(research, "generate_executive_brief", AsyncMock(return_value=overflow))
    assert read() is None
