"""Decision Genome: a saved recommendation must stop using withdrawn learning inputs.

Same Goal, two ready approval-gated Plays, ordinary signed replans on one scratch
database. Only the existing synthetic receipt/source and discovery adapters are used.
A deliberate new member replan is a new request. Replay here means measurement,
delivery and erasure, never another forced replan.
"""
import json
import time
from datetime import timedelta
from uuid import uuid4

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.config import Settings
from app.routers import goals
from app.services import objective_capability_composer as composer
from app.services.verified_play_learning import (
    deliver_verified_play_learning, erase_play_learning_inputs,
)
from tests.db import test_nexus_decision_genome_chain_pg as chain
from tests.db.test_nexus_decision_genome_chain_pg import (
    ENV, GOAL, NOW, ORG, PLAN, PLAY, RIVAL_AFTER, attested_world,  # noqa: F401
)
from tests.db.test_nexus_dg_play_learning_erasure_pg import _ErasingQuery
from qualify_nexus_saved_decision import CONTRACT, GATE, ROUTE, _late


def _history(db):
    with psycopg.connect(db.info.dsn) as reader:
        reader.execute("SET TRANSACTION READ ONLY")
        assert reader.execute("SELECT success_metrics->'contract' FROM goals WHERE org_id=%s AND id=%s",
                              (ORG, GOAL)).fetchone() == (CONTRACT,)
        return [r[0] for r in reader.execute(
            "SELECT to_jsonb(p.*) FROM goal_plans p WHERE org_id=%s AND goal_id=%s AND id<>%s "
            "ORDER BY (estimated_impact->>'revision')::int", (ORG, GOAL, PLAN))]


def _saved(http, headers, db, prior, samples, when):
    response = http.post(ROUTE, headers=headers)
    assert response.status_code == 200
    rows = _history(db)
    assert len(rows) == len(prior) + 1 and rows[:-1] == prior
    row = rows[-1]
    assert row["id"] == response.json()["revisionId"]
    assert row["proposed_steps"] == response.json()["plan"]["steps"]
    impact = row["estimated_impact"]
    assert impact["predecessorId"] == (prior[-1]["id"] if prior else PLAN)
    assert impact["revision"] == 1 + len(rows) and impact["environmentId"] == ENV
    assert row["approval_gates"] == [GATE, GATE]
    assert all(s["status"] == "ready" and s["movesPrimary"] and s["approvals"] == [GATE]
               for s in row["proposed_steps"])
    order = [RIVAL_AFTER, PLAY] if samples == 5 else [PLAY, RIVAL_AFTER]
    assert [s["playKey"] for s in row["proposed_steps"]] == order
    selection = impact["strategySelection"]
    assert selection["decisionAt"] == when.isoformat()
    assert selection["evidenceUsed"] is (samples == 5)
    comparison = impact["strategyComparison"]
    assert comparison["decisionAuthority"] == "recommendation_only"
    assert [c["playKey"] for c in comparison["candidates"]] == order
    original, other = sorted(comparison["candidates"], key=lambda c: c["playKey"])
    assert original["decidedSamples"] == samples and other["decidedSamples"] == 0
    assert original["evidenceState"] == ("qualified" if samples == 5 else "insufficient")
    assert original["observedWinRate"] == (0.0 if samples == 5 else None)
    if prior:
        assert comparison["policy"] == prior[-1]["estimated_impact"]["strategyComparison"]["policy"]
        assert response.json()["changed"] is True
    return rows


@chain.requires_pg
@pytest.mark.parametrize("scope", ["receipt", "org"])
def test_signed_withdrawal(attested_world, monkeypatch, record_property, scope):
    world = attested_world
    db = world.db
    world.client.table = lambda name: _ErasingQuery(db, name)
    actor = str(uuid4())
    db.execute("CREATE TABLE organization_members(org_id uuid, user_id uuid, created_at timestamptz DEFAULT now())")
    db.execute("INSERT INTO organization_members(org_id,user_id) VALUES (%s,%s)", (ORG, actor))
    db.execute("ALTER TABLE goal_plans ADD COLUMN required_connectors jsonb, ADD COLUMN approval_gates jsonb")
    db.execute("UPDATE goals SET success_metrics=%s WHERE id=%s", (Jsonb({"contract": CONTRACT}), GOAL))
    settings = Settings(app_env="test", supabase_url="http://127.0.0.1:1",
                        supabase_anon_key="fixture", supabase_service_role_key="fixture",
                        supabase_jwt_secret="only-a-disposable-signed-replan-fixture",
                        objective_verified_reuse_qualification_enabled=True)
    now = int(time.time())
    token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                        "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
    headers = {"Authorization": f"Bearer {token}", "x-org-id": ORG, "x-environment": "synthetic"}
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: world.client)
    monkeypatch.setattr("app.auth.dependencies._get_cached_service_client", lambda _: world.client)
    monkeypatch.setattr("app.auth.dependencies.is_platform_admin", lambda *_: False)
    monkeypatch.setattr(composer, "_now", lambda: clock)
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_kw: {
        "connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(composer, "discover_resources", lambda *_a, **_kw: [
        {**chain._resource(key), "approvals": [dict(GATE)]} for key in (RIVAL_AFTER, PLAY)])

    assert chain.MIN_SAMPLES_FOR_UCB == 5

    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides[goals.get_settings] = lambda: settings
    clock = NOW
    actions = {i: world.act(i, attest=True) for i in range(71, 76)}
    votes = [_late(world, i, action) for i, action in actions.items()]
    assert len({v["id"] for v in votes}) == len(world.ledger()) == 5
    with TestClient(app) as http:
        assert http.post(ROUTE).status_code == 401
        assert http.post(ROUTE, headers={**headers, "x-org-id": chain.OTHER_ORG}).status_code == 403
        assert _history(db) == []
        prior = _saved(http, headers, db, [], 5, clock)
        clock += timedelta(seconds=1)
        receipt = chain._ids(75)[1] if scope == "receipt" else None
        erased = erase_play_learning_inputs(world.client, ORG, receipt_id=receipt, now=clock)
        assert erased["marker_created"] and erased["removed_total"] > 0
        kept = votes[:-1] if receipt else []
        assert {v["id"] for v in world.ledger()} == {v["id"] for v in kept}
        clock += timedelta(seconds=1)
        saved = _saved(http, headers, db, prior, len(kept), clock)

    for action, vote in zip(actions.values(), votes, strict=True):
        again = world.measure(action, in_sla=False)
        assert (again.verified, again.failed, again.errors, again.learning_pending) == (0, 0, 0, 0)
        status = deliver_verified_play_learning(
            world.client, ORG, vote["metadata"]["verified_result_id"], delivered_at=clock)
        assert status == ("complete" if vote in kept else "ineligible")
    assert erase_play_learning_inputs(world.client, ORG, receipt_id=receipt, now=clock)["removed_total"] == 0
    assert {v["id"]: v for v in world.ledger()} == {v["id"]: v for v in kept}
    assert _history(db) == saved
    assert world.plan()[:2] == ([PLAY, RIVAL_AFTER], False)
    record_property("saved_plans", json.dumps([{
        "revision": row["id"], "previous": row["estimated_impact"]["predecessorId"],
        "selection": row["estimated_impact"]["strategySelection"],
        "comparison": row["estimated_impact"]["strategyComparison"],
    } for row in saved], sort_keys=True))
