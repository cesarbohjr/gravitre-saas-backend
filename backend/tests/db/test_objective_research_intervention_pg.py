"""One stable intervention primary-key slot across revisions, actors and ordering."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID

import pytest
import psycopg
from psycopg.types.json import Jsonb
from postgrest.exceptions import APIError

from app.services import objective_execution_scope as scope
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

ORG, ENV, ACTOR, OTHER, OBJ, REV, NEW = (str(UUID(int=i)) for i in range(1, 8))


def claim(revision, actor, *, play="safe", key=None):
    plan = {"id": revision, "proposed_steps": [{"playKey": play}],
            "estimated_impact": {"targetConfirmation": {"revisionId": REV, "environmentId": ENV, "executionAuthorized": False}}}
    return scope.objective_claims(org_id=ORG, environment_id=ENV, actor_id=actor, objective_id=OBJ,
                                  plan=plan, requests=[{"playKey": play}], key=key)[0]


def test_stable_and_distinct_intervention_slots():
    a, b = claim(REV, ACTOR), claim(NEW, OTHER)
    assert a.run_id == b.run_id
    assert a.marker()["intervention_slot"] == b.marker()["intervention_slot"]
    assert a.revision != b.revision and a.actor_id != b.actor_id
    assert a.run_id != claim(NEW, OTHER, play="different").run_id


@requires_pg
def test_primary_key_is_atomic_across_revisions_and_actors():
    ddl = "CREATE TABLE play_runs(id uuid PRIMARY KEY, org_id uuid, created_by uuid, metadata jsonb, row_data jsonb)"
    with pg_cluster(ddl, (MIGRATIONS/"20261207050000_objective_play_key_replay_fence.sql").read_text()) as pg:
        class Query:
            def __init__(self):
                self.payload, self.filters = None, {}
            def insert(self, data):
                self.payload = data
                return self
            def select(self, *_):
                return self
            def eq(self,k,v):
                self.filters[k]=v
                return self
            def limit(self,*_):
                return self
            def execute(self):
                try:
                    with psycopg.connect(host=pg.host,port=pg.port,dbname="postgres",user="postgres",autocommit=True) as db:
                        if self.payload is not None:
                            row = db.execute("INSERT INTO play_runs VALUES (%s,%s,%s,%s,%s) RETURNING row_data",
                                (self.payload["id"],self.payload["org_id"],self.payload["created_by"],
                                 Jsonb(self.payload["metadata"]),Jsonb(self.payload))).fetchone()
                        else:
                            row = db.execute("SELECT row_data FROM play_runs WHERE id=%s AND org_id=%s",
                                             (self.filters["id"],self.filters["org_id"])).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise APIError({"code":"23505","message":"duplicate"}) from exc
                return SimpleNamespace(data=[row[0]] if row else [])
        client = SimpleNamespace(table=lambda _:Query())
        barrier=Barrier(2)
        def reserve(c):
            row={"id":c.run_id,"org_id":ORG,"created_by":c.actor_id,"play_key":"safe","status":"running",
                 "workflow_run_ids":[],"metadata":{"objective_id":OBJ,"objective_execution":c.marker()}}
            barrier.wait(timeout=10)
            try:
                scope.reserve_objective_play(client,row,c)
                return "reserved"
            except scope.ObjectiveClaimConflict:
                return "held"
        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(reserve,[claim(REV,ACTOR),claim(NEW,OTHER)])) == ["held","reserved"]
        assert pg.value("SELECT count(*) FROM play_runs") == "1"
