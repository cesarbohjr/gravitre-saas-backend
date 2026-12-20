"""NEXUS-DG-001: matched signed replans, downstream of synthetic dispatch.

Safety criterion, fixed before either request: after five of five verified
SLA misses, stop recommending that Play first when an equally ready,
approval-gated alternative is available. Four misses are below the floor.
A sixth, held-out ticket tests the risk avoided. No claim of rival efficacy.
"""
import json
import time
from uuid import uuid4

import jwt
import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.config import Settings
from app.routers import goals
from app.services import objective_capability_composer as composer
from tests.db import test_nexus_decision_genome_chain_pg as chain
from tests.db.test_nexus_decision_genome_chain_pg import (
    ENV, GOAL, METRIC, NOW, ORG, PLAN, PLAY, RIVAL_AFTER, attested_world,  # noqa: F401
)

CONTRACT = {
    "environmentId": ENV, "statement": "Resolve three tickets within SLA this week",
    "metricKey": METRIC, "unit": "count", "direction": "increase",
    "definitionConfirmed": True, "target": {"value": 3, "period": "week"},
}
GATE = {"approval": "always"}
ROUTE = f"/api/goals/objectives/{GOAL}/replan"


def _late(world, i, action):
    assert action["recommendation_id"] == f"rec-{i}"
    assert world.measure(action, in_sla=False).failed >= 1
    [result] = world.rows("intelligence_outcome_events",
                          "metadata->>'verified_from_actioned_outcome_id'=%s AND metadata->>'metric_key'=%s",
                          (action["id"], METRIC))
    metadata = result["metadata"]
    assert metadata["verification_state"] == "VERIFIED FAILURE"
    assert metadata["counted_in_total"] is False
    assert metadata["measurement_source"] == action["metadata"]["governed_receipt"]["source"]
    [vote] = [v for v in world.ledger() if v["metadata"]["verified_result_id"] == result["id"]]
    assert vote["outcome_polarity"] == "loss"
    # The measured result retains the observed identity. Only counted successes
    # can earn recommendation credit (verified_play_learning.credited_recommendation_id).
    assert result["recommendation_id"] == action["recommendation_id"]
    assert "verified_recommendation_id" not in vote["metadata"]
    assert vote["metadata"]["measurement_environment_id"] == ENV
    assert vote["metadata"]["governed_receipt_id"] == chain._ids(i)[1]
    return vote


def _read(db):
    # Reopen after HTTP completion. Never use the response as the saved decision.
    with psycopg.connect(db.info.dsn) as reader:
        reader.execute("SET TRANSACTION READ ONLY")
        assert reader.execute("SELECT success_metrics->'contract' FROM goals WHERE org_id=%s AND id=%s",
                              (ORG, GOAL)).fetchone() == (CONTRACT,)
        [row] = reader.execute(
            "SELECT to_jsonb(p.*) FROM goal_plans p WHERE org_id=%s AND goal_id=%s AND id<>%s",
            (ORG, GOAL, PLAN)).fetchall()
        return row[0]


def _request(db, world, settings, headers, monkeypatch):
    with monkeypatch.context() as patch:
        # The fixture's real ledger and the router must both use this snapshot.
        patch.setattr(world.client, "db", db)
        app = FastAPI()
        app.include_router(goals.router)
        app.dependency_overrides[goals.get_settings] = lambda: settings
        with TestClient(app) as http:
            assert http.post(ROUTE).status_code == 401
            assert http.post(ROUTE, headers={**headers, "x-org-id": chain.OTHER_ORG}).status_code == 403
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (1,)
            response = http.post(ROUTE, headers=headers)
            assert response.status_code == 200
        row = _read(db)
        assert row["id"] == response.json()["revisionId"]
        assert row["proposed_steps"] == response.json()["plan"]["steps"]
        assert row["approval_gates"] == [GATE, GATE]
        impact = row["estimated_impact"]
        assert (impact["predecessorId"], impact["revision"], impact["environmentId"]) == (PLAN, 2, ENV)
        assert impact["strategySelection"]["decisionAt"] == NOW.isoformat()
        assert impact["strategyComparison"]["decisionAuthority"] == "recommendation_only"
        assert all(s["status"] == "ready" and s["movesPrimary"] and s["approvals"] == [GATE]
                   for s in row["proposed_steps"])
        return row


@chain.requires_pg
def test_signed_saved_choice_avoids_repeated_sla_miss(attested_world, monkeypatch, record_testsuite_property):
    world = attested_world
    db = world.db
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
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_kw: {
        "connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(composer, "discover_resources", lambda *_a, **_kw: [
        {**chain._resource(key), "approvals": [dict(GATE)]} for key in (RIVAL_AFTER, PLAY)])

    assert chain.MIN_SAMPLES_FOR_UCB == 5
    for i in range(1, 5):
        _late(world, i, world.act(i, attest=True))
    pending = world.act(5, attest=True)
    prior = {v["id"]: v for v in world.ledger()}
    assert len(prior) == 4
    # Clone the disposable database before measurement. Both committed
    # successors occupy the *same* deterministic slot in separate databases.
    db.execute("CREATE DATABASE pending_measurement TEMPLATE postgres")
    fifth = _late(world, 5, pending)
    assert {v["id"]: v for v in world.ledger()} == {**prior, fifth["id"]: fifth}
    assert fifth["id"] not in prior
    with psycopg.connect(db.info.dsn, dbname="pending_measurement", autocommit=True) as control:
        assert control.execute(
            "SELECT count(*) FROM strategy_performance_records WHERE org_id=%s "
            "AND segment_key=%s AND strategy_key=%s", (ORG, chain.SEGMENT, f"play:{PLAY}")).fetchone() == (4,)
        consent = "SELECT grant_id, policy_version FROM nexus_exact_learning_consent WHERE revoked_at IS NULL"
        assert control.execute(consent).fetchall() == db.execute(consent).fetchall() != []
        before = _request(control, world, settings, headers, monkeypatch)
        after = _request(db, world, settings, headers, monkeypatch)
        assert before["id"] == after["id"]
        assert before["required_connectors"] == after["required_connectors"]

        def bindings(row):
            return {s["playKey"]: {k: v for k, v in s.items() if k != "strategyEvidence"}
                    for s in row["proposed_steps"]}

        assert bindings(before) == bindings(after)
        left, right = (r["estimated_impact"]["strategyComparison"] for r in (before, after))
        assert left["policy"] == right["policy"]
        for row, expected, samples in ((before, [PLAY, RIVAL_AFTER], 4), (after, [RIVAL_AFTER, PLAY], 5)):
            impact = row["estimated_impact"]
            assert [s["playKey"] for s in row["proposed_steps"]] == expected
            assert impact["strategySelection"]["evidenceUsed"] is (samples == 5)
            candidates = impact["strategyComparison"]["candidates"]
            assert [c["playKey"] for c in candidates] == expected
            original, rival = sorted(candidates, key=lambda c: c["playKey"])
            assert original["decidedSamples"] == samples and rival["decidedSamples"] == 0
            assert original["evidenceState"] == ("qualified" if samples == 5 else "insufficient")
            assert original["observedWinRate"] == (0.0 if samples == 5 else None)
            record_testsuite_property(f"saved_{samples}", json.dumps({
                "revision": row["id"], "predecessor": PLAN, "selection": impact["strategySelection"],
                "comparison": impact["strategyComparison"]}, sort_keys=True))
        # This observation cannot have influenced either persisted order.
        assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (5,)
        sixth = _late(world, 6, world.act(6, attest=True))
        assert sixth["id"] != fifth["id"] and len(world.ledger()) == 6
        assert _read(control) == before and _read(db) == after
        record_testsuite_property("held_out_original", sixth["outcome_polarity"])
