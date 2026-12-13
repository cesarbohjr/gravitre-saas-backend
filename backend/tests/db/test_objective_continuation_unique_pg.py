"""The proposed partial unique index settles concurrent consenting creates (proposal, unapplied)."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.services.objective_continuation import CONTINUATION_UNIQUE_INDEX
from tests.db.pg_harness import pg_cluster, requires_pg

PROPOSAL = Path(__file__).resolve().parents[3] / "docs/delivery/proposals/core_objective_continuation_unique_active.sql"
DDL = "CREATE TABLE public.goals(id uuid primary key, org_id uuid, category text, success_metrics jsonb, status text);"
ORG, ENV, OTHER = (str(uuid4()) for _ in range(3))


def _metrics(env=ENV, period="month", consent=True):
    contract = {"environmentId": env, "metricKey": "won_revenue", "target": {"period": period}}
    return Jsonb({"contract": contract, **({"continuation": {"mode": "unattended_with_approval"}} if consent else {})})


@requires_pg
def test_one_consenting_active_objective_per_workspace_metric_and_period():
    assert CONTINUATION_UNIQUE_INDEX in PROPOSAL.read_text()
    with pg_cluster(DDL, PROPOSAL.read_text()) as pg:
        def connect():
            return psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True)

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
            db.execute("DROP INDEX IF EXISTS public.goals_one_active_continuation_uidx")
            db.execute(insert, (uuid4(), ORG, _metrics(), "active"))
