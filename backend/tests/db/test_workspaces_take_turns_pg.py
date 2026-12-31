"""Agent jobs and document ingestion are shared out between workspaces, against a real, throwaway PostgreSQL cluster."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_rag_pilot_claim_pg import ALL_ORGS, BOOTSTRAP_SQL, MIGRATION

pytestmark = requires_pg

BUSY = "11111111-1111-4111-8111-111111111111"
QUIET = "22222222-2222-4222-8222-222222222222"
THIRD = "33333333-3333-4333-8333-333333333333"
AGENT_JOBS = """
CREATE TABLE public.agent_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, kind text, status text NOT NULL DEFAULT 'queued',
  attempts int NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now());
"""
QUEUES = {
    "agent_jobs": ("kind", "SELECT kind FROM public.claim_agent_job();"),
    "rag_ingest_jobs": ("external_id", "SELECT external_id FROM public.claim_rag_ingest_job('w1', 300);"),
    "rag_ingest_jobs for some": ("external_id", "SELECT external_id FROM public.claim_rag_ingest_job_for_orgs('w1', 300, "
                                 f"ARRAY['{BUSY}', '{QUIET}', '{THIRD}']::uuid[]);"),
}


@pytest.fixture(scope="module")
def pg():
    turns = (MIGRATIONS / "20261230180000_workspaces_take_turns.sql").read_text()
    with pg_cluster(BOOTSTRAP_SQL, AGENT_JOBS, (MIGRATIONS / "20260607120000_agent_job_claim_skip_locked.sql").read_text(),
                    MIGRATION.read_text(), ALL_ORGS.read_text(), turns, turns) as server:  # Twice: safe to run again.
        yield server


@pytest.fixture(params=list(QUEUES))
def queue(pg, request):
    table, (name, claim) = request.param.split()[0], QUEUES[request.param]
    pg.psql(f"DELETE FROM public.{table};")

    def add(org: str, label: str, minutes_ago: int, status: str = "queued", worked_on: str = "NULL"):
        pg.psql(f"INSERT INTO public.{table} (org_id, {name}, status, created_at, started_at, updated_at) VALUES "
                f"('{org}', '{label}', '{status}', now() - interval '{minutes_ago} minutes', {worked_on}, COALESCE({worked_on}, now()));")

    return add, lambda: pg.value(claim), table


def test_a_backlog_in_one_workspace_does_not_hold_up_another(queue):
    add, take, _ = queue
    for n in range(4):
        add(BUSY, f"busy-{n}", 100 - n)
    add(QUIET, "quiet-0", 5)
    add(THIRD, "third-0", 3)
    add(THIRD, "third-1", 2)
    assert [take() for _ in range(8)] == ["busy-0", "quiet-0", "third-0", "busy-1", "third-1", "busy-2", "busy-3", ""]


def test_a_workspace_just_served_goes_after_one_not_yet_served_even_if_its_job_is_older(queue):
    add, take, _ = queue
    add(BUSY, "busy-finished", 60, status="completed", worked_on="now() - interval '1 minute'")
    add(BUSY, "busy-old", 50)
    add(QUIET, "quiet-new", 1)
    assert [take(), take()] == ["quiet-new", "busy-old"]


def test_many_workers_at_once_take_each_job_once(queue):
    add, take, table = queue
    for n in range(12):
        add((BUSY, BUSY, QUIET)[n % 3], f"job-{n}", 60 - n)
    with ThreadPoolExecutor(6) as many:
        taken = [x for x in many.map(lambda _: take(), range(12)) if x]
    assert len(taken) == len(set(taken))
    while job := take():  # Whoever found the last job already held comes back for the rest.
        assert job not in taken
        taken.append(job)
    assert sorted(taken) == sorted(f"job-{n}" for n in range(12))


def test_only_service_role_may_still_claim_for_named_workspaces(pg):
    result = pg.psql(f"SET ROLE authenticated; SELECT * FROM public.claim_rag_ingest_job_for_orgs('w', 300, ARRAY['{BUSY}']::uuid[]);",
                     check=False)
    assert result.returncode != 0 and "permission denied" in result.stderr


def test_a_stalled_job_is_still_taken_over_when_its_workspace_comes_round(pg):
    pg.psql("DELETE FROM public.rag_ingest_jobs;")
    pg.psql("INSERT INTO public.rag_ingest_jobs (org_id, external_id, status, created_at, started_at, updated_at, heartbeat_at) VALUES "
            f"('{BUSY}', 'stalled', 'running', now() - interval '3 hours', now() - interval '2 hours', now() - interval '2 hours', "
            "now() - interval '2 hours'), "
            f"('{BUSY}', 'still-running', 'running', now() - interval '3 hours', now() - interval '3 hours', now() - interval '3 hours', now()), "
            f"('{QUIET}', 'quiet-new', 'queued', now(), NULL, now(), NULL);")
    claim = QUEUES["rag_ingest_jobs"][1]
    assert [pg.value(claim) for _ in range(3)] == ["quiet-new", "stalled", ""]
