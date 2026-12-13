"""The Nexus N1 proposal (docs/delivery/proposals/…sql) on a throwaway PostgreSQL. It is not a migration."""
from __future__ import annotations

import json

import pytest

from tests.db.pg_harness import REPO_ROOT, pg_cluster, requires_pg
from tests.db.test_domain_event_outbox_pg import BOOTSTRAP_SQL, CLAIM_TYPES_MIGRATION, MIGRATION, ORG

pytestmark = requires_pg
PROPOSAL = REPO_ROOT / "docs" / "delivery" / "proposals" / "nexus_n1_event_environment_correlation.sql"
ENV_ID = "44444444-4444-4444-8444-444444444444"
EXTRA = f"""
CREATE TABLE public.environments (id uuid PRIMARY KEY, org_id uuid, name text);
INSERT INTO public.environments VALUES ('{ENV_ID}', '{ORG}', 'production');
ALTER TABLE public.workflow_runs
  ADD COLUMN environment text NOT NULL DEFAULT 'default',
  ADD COLUMN environment_id uuid REFERENCES public.environments(id) ON DELETE SET NULL;
"""


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BOOTSTRAP_SQL + EXTRA, MIGRATION.read_text(), CLAIM_TYPES_MIGRATION.read_text()) as server:
        yield server


def _finish(pg, status="completed") -> dict:
    pg.psql("TRUNCATE public.domain_event_outbox; DELETE FROM public.workflow_runs;")
    rid = pg.value(f"""INSERT INTO public.workflow_runs (org_id, status, environment, environment_id)
                      VALUES ('{ORG}', 'running', 'production', '{ENV_ID}') RETURNING id;""")
    pg.psql(f"UPDATE public.workflow_runs SET status = '{status}' WHERE id = '{rid}';")
    rows = json.loads(pg.value("SELECT coalesce(json_agg(o), '[]') FROM public.domain_event_outbox o;"))
    assert len(rows) == 1
    return {"run_id": rid, **rows[0]}


def test_proposal_is_not_a_migration():
    assert not list((REPO_ROOT / "supabase" / "migrations").glob("*n1_event_environment*"))
    assert "PROPOSAL ONLY" in PROPOSAL.read_text()


def test_proposal_adds_environment_and_correlation_without_changing_identity(pg):
    before = _finish(pg)
    assert "environment" not in before["payload"]
    pg.psql(PROPOSAL.read_text())
    after = _finish(pg)
    p = after["payload"]
    assert p["environment"] == "production" and p["environment_id"] == ENV_ID
    assert p["correlation_id"] == after["run_id"]
    assert after["idempotency_key"] == f"{after['run_id']}:completed"
    assert after["event_type"] == before["event_type"] and after["schema_version"] == before["schema_version"]
    # Rollback restores the original payload exactly.
    head = "CREATE OR REPLACE FUNCTION public.emit_workflow_run_terminal_event()"
    original = head + MIGRATION.read_text().split(head)[1].split("$$;")[0] + "$$;"
    pg.psql(original)
    assert "environment" not in _finish(pg)["payload"]
