"""NEXUS-LEARN-001. Signed, read-only support-volume question, no provider access."""
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import dependencies
from app.config import get_settings
from app.routers import intelligence_engine as endpoint
from tests.db.pg_harness import pg_cluster
from tests.db.test_objective_receipt_outcome_pg import Client

ORG, ADMIN, MEMBER, OTHER = [str(UUID(int=n)) for n in range(40, 44)]
ASK = "/api/intelligence/ask"
QUESTION = "How many support tickets are expected next week?"
UNRELATED = "Where are office hours posted?"
DDL = f"""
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
