"""The proposed partial unique index settles concurrent consenting creates (proposal, unapplied)."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.services.objective_continuation import CONTINUATION_UNIQUE_INDEX
from tests.db.pg_harness import pg_cluster, requires_pg

PROPOSAL = Path(__file__).resolve().parents[3] / "docs/delivery/proposals/core_objective_continuation_unique_active.sql"
DDL = "CREATE TABLE public.goals(id uuid primary key, org_id uuid, category text, success_metrics jsonb, status text);"
ORG, ENV, OTHER = (str(uuid4()) for _ in range(3))


def _metrics(env=ENV, period="month", consent=True):
    contract = {"environmentId": env, "metricKey": "won_revenue", "target": {"period": period}}
    return Jsonb({"contract": contract, **({"continuation": {"mode": "unattended_with_approval"}} if consent else {})})


def _statements():
    """The proposal's two steps, as an operator would run them (outside a transaction)."""
    body = "\n".join(line for line in PROPOSAL.read_text().splitlines() if not line.lstrip().startswith("--"))
    precheck, create = (part.strip() for part in body.split(";") if part.strip())
    assert precheck.startswith("SELECT") and create.startswith("CREATE UNIQUE INDEX CONCURRENTLY")
    return precheck, create


@requires_pg
def test_precheck_reports_existing_duplicates_that_would_fail_the_build():
    precheck, create = _statements()
    with pg_cluster(DDL) as pg, psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres",
                                                autocommit=True) as db:
        for _ in range(2):
            db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')", (uuid4(), ORG, _metrics()))
        assert [row[-1] for row in db.execute(precheck).fetchall()] == [2]
        with pytest.raises(psycopg.errors.UniqueViolation):
            db.execute(create)
        # The failed concurrent build leaves an INVALID index; the rollback drops it.
        db.execute("DROP INDEX CONCURRENTLY IF EXISTS public.goals_one_active_continuation_uidx")


@requires_pg
def test_one_consenting_active_objective_per_workspace_metric_and_period():
    assert CONTINUATION_UNIQUE_INDEX in PROPOSAL.read_text()
    precheck, create = _statements()
    with pg_cluster(DDL) as pg:
        def connect():
            return psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True)

        with connect() as db:
            assert db.execute(precheck).fetchall() == []
            db.execute(create)  # CONCURRENTLY: runs only outside a transaction block

        barrier = Barrier(2)

        def create(_):
            with connect() as db:
                barrier.wait()
                try:
                    db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')", (uuid4(), ORG, _metrics()))
                    return "saved"
                except psycopg.errors.UniqueViolation as exc:
                    assert CONTINUATION_UNIQUE_INDEX in str(exc)
                    return "conflict"
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(create, range(2))) == ["conflict", "saved"]

        with connect() as db:
            insert = "INSERT INTO goals VALUES (%s,%s,'objective',%s,%s)"
            # Unaffected: no consent, drafts, another period or workspace, another category.
            db.execute(insert, (uuid4(), ORG, _metrics(consent=False), "active"))
            db.execute(insert, (uuid4(), ORG, _metrics(), "draft"))
            db.execute(insert, (uuid4(), ORG, _metrics(period="quarter"), "active"))
            db.execute(insert, (uuid4(), ORG, _metrics(env=OTHER), "active"))
            db.execute("INSERT INTO goals VALUES (%s,%s,'other',%s,'active')", (uuid4(), ORG, _metrics()))
            assert db.execute("SELECT count(*) FROM goals").fetchone() == (6,)
            # Rollback is the one statement the proposal names.
            db.execute("DROP INDEX CONCURRENTLY IF EXISTS public.goals_one_active_continuation_uidx")
            db.execute(insert, (uuid4(), ORG, _metrics(), "active"))
