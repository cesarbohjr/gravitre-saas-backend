"""CH-22. Exercise historical Goal data with real signed routes and disposable PostgreSQL."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import UUID

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from app.config import Settings
from app.plays import outcomes
from app.routers import goals
from app.services import business_metrics_service as metrics
from app.services import objective_capability_composer as composer
from app.services.objective_execution_scope import objective_claims
from tests.db import test_nexus_decision_genome_chain_pg as chain
from tests.db.test_nexus_signed_goal_decision_proof_pg import _ReadClient
from tests.db.pg_harness import PG_BIN, requires_pg
from tests.db.test_nexus_decision_genome_chain_pg import (
    ENV, GOAL, METRIC, NOW, ORG, PLAN, PLAY, RIVAL_AFTER, attested_world,  # noqa: F401
)
from tests.db.test_objective_strategy_review_pg import CONTRACT, GATE

ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = ROOT / ".ch22-protected" / "backend"
ACTOR = str(UUID(int=401))
INSTALLATION = str(UUID(int=402))
APPROVER = str(UUID(int=403))
BASE = f"/api/goals/objectives/{GOAL}"
pytestmark = requires_pg


def settings():
    return Settings(app_env="test", supabase_url="http://127.0.0.1:1",
                    supabase_anon_key="fixture", supabase_service_role_key="fixture",
                    supabase_jwt_secret="only-a-disposable-signed-goal-review-secret",
                    objective_verified_reuse_qualification_enabled=False)


def headers():
    config = settings()
    now = int(time.time())
    token = jwt.encode({"sub": ACTOR, "aud": config.jwt_audience, "iss": config.jwt_issuer,
                        "iat": now, "exp": now + 300}, config.supabase_jwt_secret, algorithm="HS256")
    return {"Authorization": f"Bearer {token}", "x-org-id": ORG, "x-environment": "synthetic"}


def resource(key):
    return {**chain._resource(key), "approvals": [dict(GATE)]}


def configure(monkeypatch, module, options):
    # Same clock and synthetic discovery on both sides of the upgrade.
    # The measurement, scheduler, authorization and replan implementations run unchanged.
    monkeypatch.setattr(module, "_now", lambda: NOW)
    monkeypatch.setattr(module, "org_context", lambda *_a, **_kw: {
        "connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(module, "discover_resources", lambda *_a, **_kw: deepcopy(options))
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_kw: [])
    monkeypatch.setattr(metrics, "compute_business_metrics", chain.real_business_metrics)
    monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
    monkeypatch.setattr(chain.measurement, "_now", lambda: NOW)


def application(monkeypatch, client):
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr("app.auth.dependencies._get_cached_service_client", lambda _: client)
    monkeypatch.setattr("app.auth.dependencies.is_platform_admin", lambda *_: False)
    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides[goals.get_settings] = settings
    return TestClient(app)


def plans(db):
    return db.execute("SELECT id::text, proposed_steps, estimated_impact, approval_gates "
                      "FROM goal_plans WHERE org_id=%s AND goal_id=%s "
                      "ORDER BY (estimated_impact->>'revision')::int", (ORG, GOAL)).fetchall()


def saved(db):
    with psycopg.connect(db.info.dsn) as reader:
        reader.execute("SET TRANSACTION READ ONLY")
        effects = {}
        for table in ("workflow_runs", "play_runs", "write_invoke_idempotency",
                      "intelligence_outcome_events", "strategy_performance_records"):
            effects[table] = reader.execute(sql.SQL(
                "SELECT to_jsonb(t.*) FROM {} t ORDER BY to_jsonb(t.*)::text"
            ).format(sql.Identifier(table))).fetchall()
        return plans(reader), effects


def sweep(client, *, count, scanned=1, module=composer, stale=False):
    now = NOW + module.REPLAN_EVERY + timedelta(seconds=1) if stale else NOW
    with patch.object(module, "replan_objective", wraps=module.replan_objective) as replan, \
            patch.object(module.logger, "warning", wraps=module.logger.warning) as warning:
        result = module.replan_due_objectives(client, org_id=ORG, settings=settings(), now=now)
        assert result == {"scanned": scanned, "replanned": count}
        if scanned and stale:
            assert any(call.kwargs.get("force") for call in replan.call_args_list)
        assert not any("failed" in str(call.args[0]) for call in warning.call_args_list)


def progress(http, revision, *, guarded=True, current=1):
    response = http.get(BASE + "/progress", headers=headers())
    assert response.status_code == 200
    view = response.json()
    assert view["revisionId"] == revision
    assert view.get("strategyReviewRequired", False) is guarded
    if current is not None:
        assert (view["currentStatus"], view["current"], view["remaining"]) == ("verified", current, 3-current)
        assert view["attributedToObjective"][METRIC] == current
    return view


def recheck(http, review=None):
    return http.post(BASE + "/replan", headers=headers(), json={"review": review} if review else {})


def preview(http, revision):
    response = recheck(http)
    assert response.status_code == 200 and response.json()["changed"] is False
    proposal = response.json()["strategyProposal"]
    assert proposal["revisionId"] == revision and proposal["executionAuthorized"] is False
    assert [step["playKey"] for step in proposal["steps"]] == [PLAY, RIVAL_AFTER]
    return {"revisionId": revision, "fingerprint": proposal["fingerprint"], "confirmed": True}


def measure_claimed(world, index, revision):
    """Stage a historical approved run for the actual saved plan, then measure its receipt."""
    db = world.db
    stored_id, steps, _, _ = plans(db)[-1]
    assert stored_id == revision
    [claim] = objective_claims(org_id=ORG, environment_id=ENV, actor_id=ACTOR, objective_id=GOAL,
                               plan={"id": revision, "proposed_steps": steps},
                               requests=[{"playKey": PLAY}], key=None)
    register = world.register_attestation

    def bind(i, run):
        assert i == index
        authority = "canonical_workflow_runtime"
        db.execute("INSERT INTO play_runs(id,org_id,installation_id,play_key,workflow_run_ids,created_by,metadata) "
                   "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                   (claim.run_id, ORG, INSTALLATION, PLAY, Jsonb([run]), ACTOR,
                    Jsonb({"objective_id": GOAL, "execution_authority": authority,
                           "objective_execution": claim.marker()})))
        db.execute("UPDATE workflow_runs SET triggered_by=%s,required_approvals=1,"
                   "parameters=jsonb_set(parameters,'{play}',parameters->'play' || %s) WHERE id=%s AND org_id=%s",
                   (ACTOR, Jsonb({"run_id": claim.run_id, "installation_id": INSTALLATION,
                                 "execution_authority": authority}), run, ORG))
        register(i, run)
        db.execute("INSERT INTO run_approvals(run_id,org_id,approver_id,status,created_at) "
                   "VALUES (%s,%s,%s,'approved','2026-12-08T09:59:00Z')", (run, ORG, APPROVER))

    # The bridge stamps insertion time independently of occurred_at. Pin the
    # writer to the historical event clock so SQL and the recipe agree on age.
    acted_at = datetime.fromisoformat("2026-12-08T10:00:01+00:00")

    class BridgeClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return acted_at.astimezone(tz) if tz else acted_at.replace(tzinfo=None)

    with patch.object(chain, "PLAN", revision), patch.object(world, "register_attestation", bind), \
            patch.object(outcomes, "datetime", BridgeClock):
        action = world.act(index, attest=True)
    assert datetime.fromisoformat(action["created_at"]) == acted_at
    assert composer._acted_revision(world.client, ORG, action) == revision
    # The historical ticket needs first response as well as resolution.
    # Otherwise the registered recipe leaves MTTA pending despite SLA credit.
    from app.services.approved_measurement_source import READ_EXPECTED_SOURCE

    _, _, ticket = chain._ids(index)

    def read_ticket(_recipe, record_id, windows):
        assert str(record_id) == str(ticket)
        record = {"current": {"ticket": {"id": ticket, "created_at": "2026-12-08T08:00:00Z",
                                         "due_by": "2026-12-08T14:00:00Z",
                                         "stats": {"first_responded_at": "2026-12-08T09:00:00Z",
                                                   "resolved_at": "2026-12-08T12:00:00Z"}}}, "baseline": None}
        if windows.get(READ_EXPECTED_SOURCE) is not None:
            record["measurement_source"] = chain._source(ticket)
        return record

    early = chain.measurement.measure_actioned_row(world.client, ORG, action, reader=read_ticket,
                                                   now=acted_at + timedelta(minutes=59))
    assert (early.pending, early.verified, early.errors) == (5, 0, 0)
    summary = chain.measurement.measure_actioned_row(world.client, ORG, action, reader=read_ticket, now=NOW)
    assert summary.verified == 5, summary.as_dict()
    settled = composer.revision_results(world.client, ORG, composer.load_objective(world.client, ORG, GOAL))
    assert settled and settled["settled"] and settled["revisionId"] == revision


@pytest.fixture
def historical(attested_world, monkeypatch):
    world = attested_world
    db = world.db
    db.execute("ALTER TABLE goals ADD COLUMN updated_at timestamptz DEFAULT now()")
    db.execute("ALTER TABLE goal_plans ADD COLUMN required_connectors jsonb, ADD COLUMN approval_gates jsonb")
    db.execute("CREATE TABLE org_metric_definitions(org_id uuid, metric_key text)")
    db.execute("CREATE TABLE organization_members(org_id uuid, user_id uuid, role text, created_at timestamptz DEFAULT now())")
    db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')", (ORG, ACTOR))
    db.execute("UPDATE goals SET success_metrics=%s WHERE id=%s",
               (Jsonb({"contract": {**CONTRACT, "definitionSource": "platform"}}), GOAL))
    db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')", (ORG, APPROVER))
    db.execute("CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, "
               "created_at timestamptz, UNIQUE(run_id,approver_id))")
    # Preserve the role-bound attestation RPC and support bounded in_ reads for the claim join.
    monkeypatch.setattr(world.client, "table", _ReadClient(db).table)
    options = [resource(PLAY)]
    configure(monkeypatch, composer, options)
    path = ROOT / ".ch22-writer/backend/app/services/objective_capability_composer.py"
    spec = importlib.util.spec_from_file_location("ch22_old_composer", path)
    old = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, old)
    spec.loader.exec_module(old)
    configure(monkeypatch, old, options)
    steps = old.recommend_plan(CONTRACT, options)["steps"]
    db.execute("UPDATE goal_plans SET proposed_steps=%s, approval_gates=%s, "
               "estimated_impact=estimated_impact || %s WHERE id=%s",
               (Jsonb(steps), Jsonb([GATE]), Jsonb({"planned_at": NOW.isoformat()}), PLAN))
    with application(monkeypatch, world.client) as http:
        progress(http, PLAN, guarded=False, current=None)
        # Ordinary revisions remain eligible for normal replanning.
        options.append(resource(RIVAL_AFTER))
        with db.transaction(force_rollback=True):
            ordinary = recheck(http)
            assert ordinary.status_code == 200 and ordinary.json()["changed"] is True
            assert "strategyProposal" not in ordinary.json() and len(plans(db)) == 2
        options.pop()
    measure_claimed(world, 1, PLAN)
    settled = old.revision_results(world.client, ORG, old.load_objective(world.client, ORG, GOAL))
    assert settled and settled["settled"] and settled["revisionId"] == PLAN
    sweep(world.client, module=old, count=1)
    (first, legacy), effects = saved(db)
    assert first[0] == PLAN and legacy[1] == steps
    impact = legacy[2]
    assert "strategyReviewRequired" not in impact and impact["verifiedProgress"]["current"] == 1
    assert impact["replanLineage"]["basedOnMeasurementId"] == settled["measurementId"]
    assert impact["replanLineage"]["actionsBefore"] == impact["replanLineage"]["actionsAfter"] == [PLAY]
    assert len(effects["write_invoke_idempotency"]) == 1
    options.append(resource(RIVAL_AFTER))
    return world, legacy, old


def test_signed_legacy_schedule_and_marker_transition(historical, monkeypatch):
    world, legacy, _ = historical
    db, client = world.db, world.client
    before = saved(db)
    with application(monkeypatch, client) as http:
        for path, method in (("/progress", http.get), ("/replan", http.post)):
            assert method(BASE + path).status_code == 401
            assert method(BASE + path, headers={**headers(), "x-org-id": chain.OTHER_ORG}).status_code == 403
        progress(http, legacy[0])
        stale = preview(http, legacy[0])
        sweep(client, count=0, stale=True)
        assert saved(db) == before
        # The new synthetic action is bound to the revision that really exists.
        measure_claimed(world, 2, legacy[0])
        progress(http, legacy[0], current=2)
        effects = saved(db)[1]
        sweep(client, count=1)
        rows, after = saved(db)
        assert rows[:-1] == before[0] and after == effects
        marked = rows[-1]
        assert marked[1] == legacy[1] and marked[3] == legacy[3]
        assert marked[2]["predecessorId"] == legacy[0] and marked[2]["strategyReviewRequired"] is True
        assert marked[2]["strategyChanged"] is False and marked[2]["verifiedProgress"]["current"] == 2
        progress(http, marked[0], current=2)
        assert recheck(http, stale).status_code == 409
        preview(http, marked[0])
        sweep(client, count=0)
        sweep(client, count=0, stale=True)
        assert saved(db) == (rows, effects)


def test_paused_archive_restore_and_review_rollback(historical, monkeypatch):
    world, legacy, _ = historical
    source = world.db
    source.execute("UPDATE goals SET status='paused' WHERE id=%s", (GOAL,))
    original = saved(source)
    # Full custom-format archive confined to the disposable cluster. No
    # credentials, managed URLs or persisted dumps in the CI evidence.
    host = source.info.host
    assert host.startswith("/") and host.endswith("/sock")
    args = ["-w", "-h", host, "-p", str(source.info.port), "-U", "postgres"]
    archive = subprocess.run([PG_BIN / "pg_dump", *args, "-Fc", "-d", "postgres"],
                             check=True, capture_output=True, timeout=45).stdout
    source.execute("CREATE DATABASE ch22_restored TEMPLATE template0")
    subprocess.run([PG_BIN / "pg_restore", *args, "--exit-on-error", "--single-transaction",
                    "-d", "ch22_restored"], input=archive, check=True, timeout=45)
    with psycopg.connect(source.info.dsn, dbname="ch22_restored", autocommit=True) as db:
        assert db.info.dbname == "ch22_restored" and saved(db) == original
        client = _ReadClient(db)
        with application(monkeypatch, client) as http:
            assert progress(http, legacy[0])["status"] == "paused"
            sweep(client, count=0, scanned=0, stale=True)
            assert recheck(http).status_code == 404
            assert saved(db) == original
            db.execute("UPDATE goals SET status='active' WHERE id=%s", (GOAL,))
            assert progress(http, legacy[0])["status"] == "active"
            sweep(client, count=0, stale=True)
            review = preview(http, legacy[0])
            assert recheck(http, {**review, "fingerprint": "0"*64}).status_code == 409
            assert saved(db) == original
            # Abort after the real insert, then discard the writer connection.
            with db.transaction(force_rollback=True):
                applied = recheck(http, review)
                assert applied.status_code == 200 and applied.json()["changed"] is True
                assert plans(db)[-1][0] == applied.json()["revisionId"] != legacy[0]
                assert saved(db) == original
    with psycopg.connect(source.info.dsn, dbname="ch22_restored", autocommit=True) as reopened:
        assert saved(reopened) == original
        with application(monkeypatch, _ReadClient(reopened)) as http:
            progress(http, legacy[0])
            assert preview(http, legacy[0]) == review
            accepted = recheck(http, review)
            assert accepted.status_code == 200
            rows, effects = saved(reopened)
            assert rows[:-1] == original[0] and effects == original[1]
            revision, steps, impact, gates = rows[-1]
            assert revision == accepted.json()["revisionId"] == applied.json()["revisionId"]
            assert [step["playKey"] for step in steps] == [PLAY, RIVAL_AFTER] and gates == [GATE, GATE]
            assert impact["strategyReviewRequired"] is True and impact["predecessorId"] == legacy[0]
            assert impact["strategyReview"]["memberId"] == ACTOR
            assert impact["strategyReview"]["executionAuthorized"] is False
            progress(http, revision)
            assert recheck(http, review).status_code == 409
            assert saved(reopened) == (rows, effects)
    assert saved(source) == original
    assert source.execute("SELECT status FROM goals WHERE id=%s", (GOAL,)).fetchone() == ("paused",)


def test_protected_application_rollback(historical, monkeypatch):
    world, legacy, old = historical
    db = world.db
    before = saved(db)
    with application(monkeypatch, world.client) as http:
        review = preview(http, legacy[0])
    # Historical writer only, never an eligible rollback target. Characterize
    # the pre-guard behavior in a transaction that cannot commit.
    with db.transaction(force_rollback=True):
        unsafe = old.replan_objective(world.client, ORG, GOAL, environment_name="synthetic",
                                      settings=settings(), reason="requested", force=True)
        assert unsafe["changed"] and len(plans(db)) == 3
    assert saved(db) == before
    # Restart the signed API in a clean interpreter at the first protected
    # development pin. It must still present exactly the same review.
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(PREVIOUS), str(ROOT / "backend")))}
    subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), db.info.host,
                    str(db.info.port), legacy[0], review["fingerprint"]],
                   env=env, cwd=PREVIOUS, check=True, timeout=90)
    assert saved(db) == before
    with application(monkeypatch, world.client) as http:
        progress(http, legacy[0])
        assert preview(http, legacy[0]) == review
    assert saved(db) == before


def rollback_reader(host, port, revision, fingerprint):
    assert host.startswith("/") and host.endswith("/sock") and port == "54329"
    for module in (goals, composer):
        assert Path(module.__file__).resolve().is_relative_to(PREVIOUS / "app")
    with psycopg.connect(host=host, port=port, user="postgres", dbname="postgres", autocommit=True) as db, \
            pytest.MonkeyPatch.context() as patcher:
        client = _ReadClient(db)
        configure(patcher, composer, [resource(PLAY), resource(RIVAL_AFTER)])
        before = saved(db)
        with application(patcher, client) as http:
            progress(http, revision)
            sweep(client, count=0, stale=True)
            review = preview(http, revision)
            assert review["fingerprint"] == fingerprint
            assert recheck(http, {**review, "confirmed": False}).status_code == 409
            assert saved(db) == before


if __name__ == "__main__":
    rollback_reader(*sys.argv[1:])
