"""An opted-in Objective has one atomic admission per workspace, metric and period."""
import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
MIGRATION = MIGRATIONS / "20261214140000_objective_continuation_unique_active.sql"
SCHEMA = """
CREATE ROLE service_role;
CREATE ROLE authenticated;
CREATE ROLE anon;
CREATE TABLE public.goals (
    org_id text NOT NULL, category text NOT NULL, status text NOT NULL, success_metrics jsonb
);
GRANT SELECT, INSERT, UPDATE ON public.goals TO service_role, authenticated;
"""


@pytest.fixture
def db():
    with pg_cluster(SCHEMA, MIGRATION.read_text()) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True,
    ) as db:
        db.execute("SET ROLE service_role")
        yield db


def persist(db, *, org="org-a", workspace="env-a", metric="opportunities_created", period="month",
            status="active", mode="unattended_with_approval", consent_workspace=None):
    payload = {"contract": {"environmentId": workspace, "metricKey": metric, "target": {"period": period}}}
    if mode:
        payload["continuation"] = {"mode": mode, "environmentId": consent_workspace or workspace}
    db.execute("INSERT INTO public.goals VALUES (%s, 'objective', %s, %s)", (org, status, Jsonb(payload)))


def test_unique_admission_does_not_cross_scope_or_affect_manual_objectives(db):
    persist(db)
    with pytest.raises(psycopg.errors.UniqueViolation) as error:
        persist(db)
    assert error.value.diag.constraint_name == "goals_one_active_continuation_uidx"
    for change in ({"org": "org-b"}, {"workspace": "env-b"}, {"metric": "won_revenue"},
                   {"period": "week"}, {"status": "draft"}, {"mode": None}):
        persist(db, **change)
    assert db.execute("SELECT count(*) FROM public.goals").fetchone() == (7,)


@pytest.mark.parametrize("invalid", [{"metric": None}, {"period": ""}, {"workspace": " "},
                                      {"consent_workspace": "env-b"}])
def test_active_consent_requires_unambiguous_scope(db, invalid):
    with pytest.raises(psycopg.errors.CheckViolation) as error:
        persist(db, **invalid)
    assert error.value.diag.constraint_name == "goals_active_continuation_has_scope"


def test_client_goal_writes_cannot_bind_or_change_server_owned_consent(db):
    persist(db)
    db.execute("SET ROLE authenticated")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        persist(db, workspace="env-b")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("UPDATE public.goals SET status = 'draft'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("UPDATE public.goals SET success_metrics = success_metrics - 'continuation'")
    persist(db, mode=None, status="draft")
    db.execute("UPDATE public.goals SET status = 'active' WHERE status = 'draft'")
    assert db.execute("SELECT count(*) FROM public.goals WHERE status = 'active'").fetchone() == (2,)
