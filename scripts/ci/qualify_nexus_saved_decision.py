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


@chain.requires_pg
def test_review_fences_signed_execution_after_fifth_loss(attested_world, monkeypatch, record_testsuite_property):
    """Fixed safety criterion: no unreviewed successor or stale predecessor reaches Play entry.

    Clone after the fifth loss. Compare identical signed execute requests in both
    worlds. Each current revision must reach the actual Play router once so
    blanket refusal cannot pass. Neither arm may start a write or earn credit.
    This tests revision authority, not efficacy of the supplied second choice.
    """
    from unittest.mock import patch

    from psycopg import sql

    from app.routers import plays
    from app.services.objective_decision_lineage import plan_decision_id

    world = attested_world
    db = world.db
    actor = str(uuid4())
    db.execute("CREATE TABLE organization_members(org_id uuid, user_id uuid, role text, created_at timestamptz DEFAULT now())")
    db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (ORG, actor))
    db.execute("ALTER TABLE goal_plans ADD COLUMN required_connectors jsonb, ADD COLUMN approval_gates jsonb")
    db.execute("CREATE TABLE org_metric_definitions(org_id uuid, metric_key text)")
    db.execute("CREATE TABLE play_installations(id uuid, org_id uuid, environment_name text, play_key text, operating_mode text)")
    db.execute("UPDATE goals SET success_metrics=%s WHERE id=%s", (Jsonb({"contract": CONTRACT}), GOAL))
    resources = [{**chain._resource(k), "approvals": [dict(GATE)]} for k in (RIVAL_AFTER, PLAY)]
    for resource in resources:
        db.execute("INSERT INTO play_installations VALUES (%s,%s,'synthetic',%s,'ACT WITH APPROVAL')",
                   (uuid4(), ORG, resource["playKey"]))
    # Start at the existing member-review boundary. No recommendation,
    # outcome, proposed order or confirmation is inserted for the successor.
    original = composer.recommend_plan(CONTRACT, resources)["steps"]
    assert [s["playKey"] for s in original] == [PLAY, RIVAL_AFTER]
    db.execute("UPDATE goal_plans SET proposed_steps=%s, approval_gates=%s, "
               "estimated_impact=estimated_impact || %s WHERE id=%s",
               (Jsonb(original), Jsonb([GATE, GATE]), Jsonb({"strategyReviewRequired": True}), PLAN))
    settings = Settings(app_env="test", supabase_url="http://127.0.0.1:1",
                        supabase_anon_key="fixture", supabase_service_role_key="fixture",
                        supabase_jwt_secret="only-a-disposable-signed-replan-fixture",
                        objective_verified_reuse_qualification_enabled=True)
    now = int(time.time())
    token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                        "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
    headers = {"Authorization": f"Bearer {token}", "x-org-id": ORG, "x-environment": "synthetic"}

    def context(client, org, *, environment_name, settings=None):
        assert org == ORG and environment_name == "synthetic"
        rows = client.table("play_installations").select("*").eq("org_id", org).eq(
            "environment_name", environment_name).execute().data
        return {"connected": [], "blocks": [], "webResearch": {}, "plan": {},
                "playInstallations": {r["play_key"]: r for r in rows}}

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: world.client)
    monkeypatch.setattr("app.auth.dependencies._get_cached_service_client", lambda _: world.client)
    monkeypatch.setattr("app.auth.dependencies.is_platform_admin", lambda *_: False)
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr(composer, "org_context", context)
    monkeypatch.setattr(composer, "discover_resources", lambda *_a, **_kw: resources)
    monkeypatch.setattr(plays, "get_supabase_client", lambda *_: world.client)
    # Fixed disconnected execution environment. Do not stub a successful
    # preflight, Play start, approval, or receipt for either planning option.
    monkeypatch.setattr(plays, "connected_vendors", lambda *_a, **_kw: set())
    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides[goals.get_settings] = lambda: settings

    def snapshot(connection):
        with psycopg.connect(connection.info.dsn) as reader:
            reader.execute("SET TRANSACTION READ ONLY")
            return {table: reader.execute(sql.SQL("SELECT to_jsonb(t.*) FROM {} t ORDER BY to_jsonb(t.*)::text")
                                         .format(sql.Identifier(table))).fetchall()
                    for table in ("goals", "goal_plans", "organization_members", "play_installations",
                                  "play_runs", "workflow_runs", "write_invoke_idempotency",
                                  "intelligence_outcome_events", "strategy_performance_records",
                                  "nexus_exact_learning_consent")}

    def decision(revision):
        return plan_decision_id(org_id=ORG, objective_id=GOAL, revision_id=revision,
                                step_key=PLAY if revision == PLAN else RIVAL_AFTER)

    def probe(http, revision, decision_id):
        with patch.object(plays, "_run_play", wraps=plays._run_play) as entry:
            result = http.post(f"/api/goals/objectives/{GOAL}/execute",
                               headers={**headers, "Idempotency-Key": "fixed-review-probe"},
                               json={"revisionId": revision, "decisionId": decision_id})
            if result.status_code == 200:
                assert result.json()["started"] == []
                entry.assert_awaited_once()
                assert entry.await_args.args[1].decision_id == decision_id
                claim = entry.await_args.kwargs["objective_claim"]
                assert (claim.actor_id, claim.org_id, claim.environment_id, claim.objective_id, claim.revision) == (
                    actor, ORG, ENV, GOAL, revision)
                assert result.json()["steps"][0]["state"] == "not_started"
                return entry.await_args.args[0]
            entry.assert_not_awaited()
            assert result.status_code in (409, 422), result.status_code
            return result.status_code

    assert chain.MIN_SAMPLES_FOR_UCB == 5
    for i in range(1, 5):
        _late(world, i, world.act(i, attest=True))
    fifth = world.act(5, attest=True)
    with TestClient(app) as http:
        assert len(world.ledger()) == 4
        before = snapshot(db)
        check = http.post(ROUTE, headers=headers, json={})
        assert check.status_code == 200 and not check.json()["changed"] and "strategyProposal" not in check.json()
        assert snapshot(db) == before
        _late(world, 5, fifth)
        assert len(world.ledger()) == 5
        baseline = snapshot(db)
        assert not baseline["play_runs"] and len(baseline["workflow_runs"]) == 5
        assert len(baseline["write_invoke_idempotency"]) == 5
        db.execute("CREATE DATABASE review_withheld TEMPLATE postgres")
        with psycopg.connect(db.info.dsn, dbname="review_withheld", autocommit=True) as withheld:
            assert snapshot(withheld) == baseline

            def preview(connection):
                with patch.object(world.client, "db", connection):
                    response = http.post(ROUTE, headers=headers, json={})
                    assert response.status_code == 200 and response.json()["changed"] is False
                    proposal = response.json()["strategyProposal"]
                    assert proposal["executionAuthorized"] is False
                    assert [s["playKey"] for s in proposal["steps"]] == [RIVAL_AFTER, PLAY]
                    assert proposal["revisionId"] == PLAN and snapshot(connection) == baseline
                    return proposal

            proposal = preview(db)
            assert preview(withheld) == proposal
            review = {"revisionId": PLAN, "fingerprint": proposal["fingerprint"], "confirmed": True}
            with patch.object(world.client, "db", withheld):
                assert http.post(ROUTE, headers=headers, json={"review": {**review, "confirmed": False}}).status_code == 409
            approved = http.post(ROUTE, headers=headers, json={"review": review})
            assert approved.status_code == 200 and approved.json()["changed"] is True
            successor = _read(db)
            current = successor["id"]
            assert current != PLAN and current == approved.json()["revisionId"]
            impact = successor["estimated_impact"]
            assert impact["strategyReview"]["fingerprint"] == proposal["fingerprint"]
            assert impact["strategyReview"]["executionAuthorized"] is False
            assert impact["strategySelection"]["evidenceUsed"] is True
            assert successor["approval_gates"] == [GATE, GATE]
            assert [s["playKey"] for s in successor["proposed_steps"]] == [RIVAL_AFTER, PLAY]
            candidate = next(c for c in impact["strategyComparison"]["candidates"] if c["playKey"] == PLAY)
            assert candidate["evidenceState"] == "qualified" and candidate["decidedSamples"] == 5
            assert candidate["observedWinRate"] == 0.0
            after = snapshot(db)
            assert len(after["goal_plans"]) == 2 and baseline["goal_plans"][0] in after["goal_plans"]
            assert {**after, "goal_plans": baseline["goal_plans"]} == baseline
            # Use only the independently re-read successor ID. These are
            # dispatch selectors, never receipt-backed recommendation IDs.
            for connection, label, expected in (
                (withheld, "withheld", [PLAY, 409]),
                (db, "confirmed", [409, RIVAL_AFTER]),
            ):
                with patch.object(world.client, "db", connection):
                    results = [probe(http, r, decision(r)) for r in (PLAN, current)]
                    assert results == expected
                    if connection is db:
                        assert probe(http, current, decision(PLAN)) == 422
                        assert http.post(ROUTE, headers=headers, json={"review": review}).status_code == 409
                        assert probe(http, PLAN, decision(PLAN)) == 409
                    assert snapshot(connection) == (after if connection is db else baseline)
                    record_testsuite_property("review_" + label, json.dumps({
                        "qualified_losses": 5, "old_then_new_play_entry_or_refusal": results,
                        "new_runs": 0, "new_receipts": 0, "new_credit": 0}, sort_keys=True))
