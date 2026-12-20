"""A progress revision is not evidence that the strategy improved."""
import time
from copy import deepcopy
from datetime import timedelta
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
from tests.services import test_objective_scheduled_replan_reconciliation as scheduler
from tests.services.test_objective_scheduled_replan_reconciliation import setup  # noqa: F401


def test_progress_only_sweep_keeps_strategy_across_rerank_and_replay(setup, monkeypatch):
    db, progress, calls = setup
    original = deepcopy(db.goal["plan"]["proposed_steps"])
    monkeypatch.setattr(composer, "revision_results", lambda *_: (
        {"settled": True, "withoutResult": [], "revisionId": scheduler.FIRST, "measurementId": "observed"}
        if db.goal["plan"]["id"] == scheduler.FIRST else None))

    def sweep(now=scheduler.NOW):
        return composer.replan_due_objectives(db, org_id=scheduler.ORG, now=now)["replanned"]

    assert sweep() == 1
    [saved] = db.inserts
    impact = saved["estimated_impact"]
    assert impact["strategyReviewRequired"] is True and impact["strategyChanged"] is False
    assert impact["verifiedProgress"] == {"current": 4, "remaining": 6, "currentStatus": "verified"}
    assert impact["replanLineage"]["basedOnMeasurementId"] == "observed"
    assert impact["replanLineage"]["actionsBefore"] == impact["replanLineage"]["actionsAfter"]
    assert saved["proposed_steps"] == original and len(calls) == 1
    assert sweep() == 0
    later = scheduler.NOW + timedelta(minutes=2)
    progress["metrics"][0]["latestVerifiedAt"] = later.isoformat()
    assert sweep(later) == 0
    assert sweep(later + composer.REPLAN_EVERY + timedelta(days=1)) == 0
    # Five observations qualify the other Play for first place in the
    # ordinary scheduler fixture. Here only the new progress can be saved.
    progress.update(current=5, remaining=5)
    progress["metrics"][0].update(verifiedResultCount=5, value=5)
    assert sweep(later) == 1
    assert db.inserts[-1]["estimated_impact"]["verifiedProgress"]["current"] == 5
    assert db.inserts[-1]["proposed_steps"] == original
    assert sweep(later) == 0 and len(db.inserts) == 2
    assert len(calls) == 1


CONTRACT = {
    "environmentId": ENV, "statement": "Resolve three tickets within SLA this week",
    "metricKey": METRIC, "unit": "count", "direction": "increase",
    "definitionConfirmed": True, "target": {"value": 3, "period": "week"},
}
GATE = {"approval": "always"}
ROUTE = f"/api/goals/objectives/{GOAL}/replan"


@chain.requires_pg
def test_signed_strategy_review_binds_member_revision_and_proposed_steps(attested_world, monkeypatch):
    world = attested_world
    db = world.db
    actor, second = str(uuid4()), str(uuid4())
    db.execute("CREATE TABLE organization_members(org_id uuid, user_id uuid, role text, created_at timestamptz DEFAULT now())")
    for member in (actor, second):
        db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (ORG, member))
    db.execute("ALTER TABLE goal_plans ADD COLUMN required_connectors jsonb, ADD COLUMN approval_gates jsonb")
    db.execute("UPDATE goals SET success_metrics=%s WHERE id=%s", (Jsonb({"contract": CONTRACT}), GOAL))
    # Legacy progress-only revision without the new marker.
    impact = {"environmentId": ENV, "revision": 2, "reason": "below_target", "shortfallSignal": "prior",
              "verifiedProgress": {"current": 1, "remaining": 2, "currentStatus": "verified"},
              "replanLineage": {"trigger": "schedule", "basedOnMeasurementId": str(uuid4()),
                                "actionsBefore": [PLAY], "actionsAfter": [PLAY]}}
    resources = [{**chain._resource(PLAY), "approvals": [dict(GATE)]}]
    original = composer.recommend_plan(CONTRACT, resources)["steps"]
    db.execute("UPDATE goal_plans SET estimated_impact=%s, proposed_steps=%s WHERE id=%s",
               (Jsonb(impact), Jsonb(original), PLAN))
    settings = Settings(app_env="test", supabase_url="http://127.0.0.1:1",
                        supabase_anon_key="fixture", supabase_service_role_key="fixture",
                        supabase_jwt_secret="only-a-disposable-signed-replan-fixture",
                        objective_verified_reuse_qualification_enabled=False)
    now = int(time.time())

    def headers_for(member):
        token = jwt.encode({"sub": member, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                            "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
        return {"Authorization": f"Bearer {token}", "x-org-id": ORG, "x-environment": "synthetic"}

    def saved():
        with psycopg.connect(db.info.dsn) as reader:
            reader.execute("SET TRANSACTION READ ONLY")
            return reader.execute("SELECT id::text, proposed_steps, estimated_impact, approval_gates "
                                  "FROM goal_plans WHERE org_id=%s AND goal_id=%s "
                                  "ORDER BY (estimated_impact->>'revision')::int", (ORG, GOAL)).fetchall()

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: world.client)
    monkeypatch.setattr("app.auth.dependencies._get_cached_service_client", lambda _: world.client)
    monkeypatch.setattr("app.auth.dependencies.is_platform_admin", lambda *_: False)
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_kw: {
        "connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(composer, "discover_resources", lambda *_a, **_kw: deepcopy(resources))
    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides[goals.get_settings] = lambda: settings
    headers = headers_for(actor)
    before = saved()
    with TestClient(app) as http:
        assert http.post(ROUTE).status_code == 401
        assert http.post(ROUTE, headers={**headers, "x-org-id": chain.OTHER_ORG}).status_code == 403
        same = http.post(ROUTE, headers=headers, json={})
        assert same.status_code == 200 and same.json()["changed"] is False
        assert "strategyProposal" not in same.json() and saved() == before

        resources.append({**chain._resource(RIVAL_AFTER), "approvals": [dict(GATE)]})
        preview = http.post(ROUTE, headers=headers)
        assert preview.status_code == 200 and preview.json()["changed"] is False
        proposal = preview.json()["strategyProposal"]
        assert proposal["revisionId"] == PLAN and proposal["executionAuthorized"] is False
        assert [s["playKey"] for s in proposal["steps"]] == [PLAY, RIVAL_AFTER]
        review = {"revisionId": PLAN, "fingerprint": proposal["fingerprint"], "confirmed": True}

        def submit(member=actor, **overrides):
            return http.post(ROUTE, headers=headers_for(member), json={"review": {**review, **overrides}})

        assert submit(confirmed=False).status_code == 409
        assert submit(revisionId=str(uuid4())).status_code == 409
        assert submit(second).status_code == 409
        resources[-1]["approvals"] = [{"approval": "policy"}]
        assert submit().status_code == 409
        resources[-1]["approvals"] = [dict(GATE)]
        db.execute("UPDATE organization_members SET role='viewer' WHERE user_id=%s", (actor,))
        assert submit().status_code == 409
        db.execute("UPDATE organization_members SET role='member' WHERE user_id=%s", (actor,))
        assert saved() == before
        applied = submit()
        assert applied.status_code == 200 and applied.json()["changed"] is True
        first, (revision, steps, metadata, gates) = saved()
        assert [first] == before and revision == applied.json()["revisionId"] != PLAN
        assert len(steps) == len(proposal["steps"]) == 2 and gates == [GATE, GATE]
        for step, displayed in zip(steps, proposal["steps"]):
            assert {k: step[k] for k in displayed} == displayed
        assert metadata["predecessorId"] == PLAN and metadata["strategyReviewRequired"] is True
        assert metadata["strategyReview"] == {"memberId": actor, "revisionId": PLAN,
            "fingerprint": review["fingerprint"], "confirmedAt": NOW.isoformat(), "executionAuthorized": False}
        assert submit().status_code == 409
        assert len(saved()) == 2
