"""The disposable database exercises atomic persistence, not execution."""
import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
MIGRATION = MIGRATIONS / "20261214140000_objective_continuation_unique_active.sql"
ORG = "10000000-0000-0000-0000-000000000001"
ENV = "20000000-0000-0000-0000-000000000001"
ACTOR = "30000000-0000-0000-0000-000000000001"
SCHEMA = f"""
CREATE ROLE service_role;
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE TABLE public.environments(id uuid PRIMARY KEY, org_id uuid, is_active boolean);
CREATE TABLE public.organization_members(org_id uuid, user_id uuid, role text);
CREATE TABLE public.goals(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL,
    objective text NOT NULL, category text, department text, success_metrics jsonb NOT NULL,
    connected_systems text[], status text);
CREATE TABLE public.goal_plans(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid,
    goal_id uuid REFERENCES public.goals(id), proposed_steps jsonb, required_connectors text[],
    approval_gates jsonb NOT NULL, estimated_impact jsonb);
INSERT INTO public.environments VALUES ('{ENV}', '{ORG}', true);
INSERT INTO public.organization_members VALUES ('{ORG}', '{ACTOR}', 'owner');
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
"""


@pytest.fixture(scope="module")
def db():
    with pg_cluster(SCHEMA, MIGRATION.read_text()) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True,
    ) as db:
        yield db


@pytest.fixture(autouse=True)
def rollback(db):
    class RollBack(Exception):
        pass

    with pytest.raises(RollBack), db.transaction():
        db.execute("SET LOCAL ROLE service_role")
        yield
        raise RollBack


def persist(db, *, actor=ACTOR, approval_gates=None, environment=ENV):
    contract = {"environmentId": environment, "definitionConfirmed": True, "confirmedBy": "member",
                "statement": "Increase opportunities", "metricKey": "opportunities_created", "target": {"period": "month"}}
    return db.execute(
        "SELECT objective_id, revision_id FROM public.save_continuing_objective(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (ORG, environment, actor, Jsonb(contract), "member", None, ["hubspot"], Jsonb([{}]), ["hubspot"],
         approval_gates, Jsonb({"environmentId": environment})),
    ).fetchone()


def test_saves_exact_goal_and_plan_together(db):
    goal_id, plan_id = persist(db, approval_gates=Jsonb([]))
    assert db.execute("SELECT goal_id FROM public.goal_plans WHERE id=%s", (plan_id,)).fetchone() == (goal_id,)
    assert db.execute("SELECT success_metrics->'continuation'->>'actorId' FROM public.goals WHERE id=%s",
                      (goal_id,)).fetchone() == (ACTOR,)


def test_failure_of_plan_insert_rolls_back_consent_and_objective(db):
    with pytest.raises(psycopg.errors.NotNullViolation), db.transaction():
        persist(db)
    assert db.execute("SELECT count(*) FROM public.goals").fetchone() == (0,)


def test_inactive_workspace_or_missing_member_cannot_save(db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        persist(db, actor="30000000-0000-0000-0000-000000000002")
    db.execute("UPDATE public.environments SET is_active=false")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        persist(db)
    assert db.execute("SELECT count(*) FROM public.goals").fetchone() == (0,)


def test_only_service_role_has_execute(db):
    for role in ("service_role", "anon", "authenticated"):
        allowed, = db.execute(
            "SELECT has_function_privilege(%s, 'public.save_continuing_objective(uuid,uuid,uuid,jsonb,text,text,text[],jsonb,text[],jsonb,jsonb)', 'EXECUTE')",
            (role,),
        ).fetchone()
        assert allowed == (role == "service_role")
