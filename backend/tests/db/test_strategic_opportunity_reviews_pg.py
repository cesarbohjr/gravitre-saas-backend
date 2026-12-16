"""Disposable database proof of immutable, scoped review receipts and concurrency."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import psycopg

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

MIGRATION = (MIGRATIONS / "20261216040000_strategic_opportunity_reviews.sql").read_text()
DDL = """
CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;
CREATE TABLE organizations (id uuid PRIMARY KEY);
CREATE TABLE environments (id uuid PRIMARY KEY, org_id uuid NOT NULL REFERENCES organizations(id), is_active boolean NOT NULL);
GRANT SELECT, UPDATE ON environments TO service_role;
"""


def uid(n):
    return str(UUID(int=n))


OP = "strategy:" + "a" * 64


def insert(n, *, org=1, env=2, decision="defer", authorized="false"):
    return f"""INSERT INTO strategic_opportunity_reviews
        (id, org_id, environment_id, actor_id, opportunity_id, decision, snapshot, page_limit)
        VALUES ('{uid(n)}', '{uid(org)}', '{uid(env)}', '{uid(3)}', '{OP}', '{decision}',
                '{{"opportunityId":"{OP}","executionAuthorized":{authorized}}}', 20);"""


@requires_pg
def test_service_role_only_and_active_workspace_fence():
    with pg_cluster(DDL, MIGRATION) as pg:
        pg.psql(f"INSERT INTO organizations VALUES ('{uid(1)}'), ('{uid(4)}'); "
                f"INSERT INTO environments VALUES ('{uid(2)}','{uid(1)}',true), ('{uid(5)}','{uid(1)}',false);")
        assert pg.psql("SET ROLE authenticated; " + insert(10), check=False).returncode != 0
        assert pg.psql("SET ROLE service_role; " + insert(10, org=4), check=False).returncode != 0
        assert pg.psql("SET ROLE service_role; " + insert(10, env=5), check=False).returncode != 0
        assert pg.psql("SET ROLE service_role; " + insert(10, authorized="true"), check=False).returncode != 0
        pg.psql("SET ROLE service_role; " + insert(10))
        assert pg.psql("SET ROLE authenticated; SELECT * FROM strategic_opportunity_reviews;", check=False).returncode != 0
        assert pg.psql("SET ROLE service_role; UPDATE strategic_opportunity_reviews SET decision='dismiss';", check=False).returncode != 0
        assert pg.value("SELECT decision FROM strategic_opportunity_reviews") == "defer"


@requires_pg
def test_two_reviewers_cannot_overwrite_one_evidence_snapshot():
    with pg_cluster(DDL, MIGRATION) as pg:
        pg.psql(f"INSERT INTO organizations VALUES ('{uid(1)}'); INSERT INTO environments VALUES ('{uid(2)}','{uid(1)}',true);")
        barrier = Barrier(2)

        def write(n, decision):
            with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
                db.execute("SET ROLE service_role")
                barrier.wait(timeout=10)
                try:
                    db.execute(insert(n, decision=decision))
                    return "saved"
                except psycopg.errors.UniqueViolation:
                    return "conflict"

        with ThreadPoolExecutor(max_workers=2) as workers:
            a = workers.submit(write, 10, "defer")
            b = workers.submit(write, 11, "dismiss")
            assert sorted([a.result(), b.result()]) == ["conflict", "saved"]
        assert pg.value("SELECT count(*) FROM strategic_opportunity_reviews") == "1"
