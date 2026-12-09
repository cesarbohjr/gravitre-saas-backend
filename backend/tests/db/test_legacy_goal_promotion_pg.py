from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg


def connect(pg):
    return psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres")

ORG, ACTOR, ENV, GOAL, OTHER, FOREIGN = [str(UUID(int=i)) for i in range(1, 7)]
STAMP = "2026-12-07T12:00:00Z"
SCHEMA = f"""
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role;
CREATE TABLE organization_members(org_id uuid,user_id uuid,role text);
CREATE TABLE environments(id uuid,org_id uuid,name text,is_active bool);
CREATE TABLE goals(id uuid PRIMARY KEY,org_id uuid,objective text,status text,category text,
 success_metrics jsonb,updated_at timestamptz);
CREATE TABLE goal_plans(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),org_id uuid,goal_id uuid,
 proposed_steps jsonb,required_connectors text[],approval_gates jsonb,estimated_impact jsonb);
CREATE TABLE audit_events(org_id uuid,actor_id uuid,action text,resource_type text,resource_id uuid,metadata jsonb);
INSERT INTO organization_members VALUES ('{ORG}','{ACTOR}','admin'),('{ORG}','{OTHER}','viewer');
INSERT INTO environments VALUES ('{ENV}','{ORG}','stage',true),('{FOREIGN}','{OTHER}','stage',true);
INSERT INTO goals VALUES ('{GOAL}','{ORG}','Reduce SLA misses','draft',NULL,'{{"prior":1}}','{STAMP}');
"""

def promote(db, *, actor=ACTOR, environment=ENV, stamp=STAMP, fingerprint="a"*64):
    contract = {"environmentId": environment, "statement": "Reduce SLA misses",
                "metricKey": "sla_compliance", "definitionConfirmed": True}
    plan = {"proposed_steps": [], "required_connectors": [], "approval_gates": [],
            "estimated_impact": {"revision": 999}}
    return db.execute(
        "SELECT promote_legacy_goal_in_place(%s,%s,%s,'stage',%s,%s,%s,%s,%s)",
        (ORG, actor, environment, GOAL, stamp, fingerprint, Jsonb(contract), Jsonb(plan)),
    ).fetchone()[0]


@requires_pg
def test_promotion_is_scoped_atomic_and_replays_across_connections():
    sql = (MIGRATIONS / "20261207051000_promote_legacy_goal_in_place.sql").read_text()
    with pg_cluster(SCHEMA, sql) as pg:
        with connect(pg) as db:
            assert promote(db, actor=OTHER) == "forbidden"
            assert promote(db, environment=FOREIGN) == "missing"
            assert promote(db, stamp="2026-11-07T12:00:00Z") == "conflict"
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone()[0] == 0

        def request(_):
            with connect(pg) as db:
                return promote(db)

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(request, range(2))) == ["promoted", "resolved"]
        with connect(pg) as db:
            assert promote(db, fingerprint="b"*64) == "conflict"
            assert db.execute("SELECT id::text,category,status,success_metrics->>'prior' FROM goals").fetchone() == (
                GOAL, "objective", "draft", "1",
            )
            assert db.execute("SELECT count(*), min(estimated_impact->>'revision') FROM goal_plans").fetchone() == (1, "1")
            assert db.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 1


@requires_pg
def test_audit_failure_rolls_back_the_goal_and_revision():
    sql = (MIGRATIONS / "20261207051000_promote_legacy_goal_in_place.sql").read_text()
    with pg_cluster(SCHEMA, sql, "ALTER TABLE audit_events ADD CHECK (action <> 'goal.promoted')") as pg:
        from psycopg.errors import CheckViolation

        with connect(pg) as db:
            with pytest.raises(CheckViolation), db.transaction():
                promote(db)
            assert db.execute("SELECT category FROM goals").fetchone()[0] is None
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone()[0] == 0


def test_promotion_http_handler_requires_confirmation_and_builds_scoped_canonical_plan(monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from pydantic import ValidationError
    from app.routers import goals
    from app.services import goal_records, objective_execution_scope

    body = {"expectedUpdatedAt": STAMP, "metricKey": "sla_compliance",
            "target": 99, "period": "month", "confirmed": True}
    with pytest.raises(ValidationError):
        goals.LegacyObjectivePromotionRequest(**(body | {"confirmed": False}))
    captured = []
    client = SimpleNamespace(rpc=lambda name, params: (
        captured.append((name, params)) or SimpleNamespace(execute=lambda: SimpleNamespace(data="promoted"))
    ))
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(objective_execution_scope, "active_environment_id", lambda *_: ENV)
    monkeypatch.setattr(goal_records, "get_goal", lambda *_: {"objective": "Reduce SLA misses", "status": "draft"})
    monkeypatch.setattr(goals, "_objective_brief", lambda *_: {
        "contract": {"statement": "Reduce SLA misses", "metricKey": "sla_compliance",
                     "definitionConfirmed": True, "target": {"value": 99, "period": "month"}},
        "plan": {"steps": []},
    })
    request = goals.LegacyObjectivePromotionRequest(**body)
    with pytest.raises(HTTPException) as denied:
        goals.promote_goal_objective(GOAL, request, ({"user_id": ACTOR}, ORG, "member"), "stage", object())
    assert denied.value.status_code == 403
    assert not captured
    assert goals.promote_goal_objective(GOAL, request, ({"user_id": ACTOR}, ORG, "admin"), "stage", object()) == {
        "objectiveId": GOAL, "status": "promoted"
    }
    name, params = captured.pop()
    assert name == "promote_legacy_goal_in_place" and params["p_environment"] == ENV
    assert params["p_contract"]["environmentId"] == ENV
    assert params["p_plan"]["estimated_impact"]["revision"] == 1


@requires_pg
def test_authenticated_legacy_transport_cannot_write_canonical_goal_or_plan():
    from psycopg.errors import InsufficientPrivilege

    sql = (MIGRATIONS / "20261207051000_promote_legacy_goal_in_place.sql").read_text()
    grant = "GRANT SELECT, INSERT, UPDATE, DELETE ON goals, goal_plans TO authenticated"
    with pg_cluster(SCHEMA, sql, grant) as pg, connect(pg) as db:
        assert promote(db) == "promoted"
        db.execute("SET ROLE authenticated")
        for statement in (
            "UPDATE goals SET category='legacy'",
            "UPDATE goals SET objective='unreviewed'",
            "DELETE FROM goals",
            "UPDATE goal_plans SET proposed_steps='[]'",
            "DELETE FROM goal_plans",
            "INSERT INTO goals(id,org_id,objective,status,category) VALUES (gen_random_uuid(),gen_random_uuid(),'X','draft',' Objective ')",
        ):
            with pytest.raises(InsufficientPrivilege), db.transaction():
                db.execute(statement)
        db.execute("INSERT INTO goals(id,org_id,objective,status) VALUES (%s,%s,'Legacy','draft')", (OTHER, ORG))
        db.execute("UPDATE goals SET objective='Changed legacy' WHERE id=%s", (OTHER,))
        assert db.execute("SELECT objective FROM goals WHERE id=%s", (OTHER,)).fetchone()[0] == "Changed legacy"
