from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb
from postgrest.exceptions import APIError

from app.services import objective_execution_scope as scope
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

ORG, ENV, ACTOR, OBJECTIVE, REVISION, RUN, PLAY, APPROVAL = (
    str(UUID(int=i)) for i in range(1, 9)
)


def claims(key=None, **overrides):
    values = dict(org_id=ORG, environment_id=ENV, actor_id=ACTOR, objective_id=OBJECTIVE,
                  plan={"id": REVISION, "proposed_steps": []}, requests=[{"playKey": "safe"}], key=key)
    return scope.objective_claims(**(values | overrides))


class Rows:
    def __init__(self, source):
        self.source = source

    def execute(self):
        return SimpleNamespace(data=self.source)

    def __getattr__(self, _):
        return lambda *args, **kwargs: self


def connect(pg):
    return psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres")


@requires_pg
def test_play_primary_key_arbitrates_concurrent_claim_and_restart():
    ddl = "CREATE TABLE play_runs(id uuid PRIMARY KEY, org_id uuid, created_by uuid, metadata jsonb, row_data jsonb)"
    fence_sql = (MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text()
    with pg_cluster(ddl, fence_sql) as pg:
        class Query(Rows):
            def __init__(self):
                super().__init__([])
                self.payload = None
                self.filters = {}

            def insert(self, payload):
                self.payload = payload
                return self

            def eq(self, key, value):
                self.filters[key] = value
                return self

            def execute(self):
                try:
                    with connect(pg) as db:
                        if self.payload is not None:
                            row = db.execute("INSERT INTO play_runs VALUES (%s,%s,%s,%s,%s) RETURNING row_data",
                                             (self.payload["id"], self.payload["org_id"], self.payload["created_by"],
                                              Jsonb(self.payload["metadata"]), Jsonb(self.payload))).fetchone()
                        else:
                            # PostgREST-style filters on the stored row: id, or a->b->>c paths.
                            where, params = [], []
                            for col, val in self.filters.items():
                                if col == "id":
                                    where.append("id=%s")
                                else:
                                    path = col.replace("->>", "->").split("->")
                                    where.append("row_data #>> %s = %s")
                                    params.append(path)
                                params.append(val)
                            row = db.execute("SELECT row_data FROM play_runs WHERE " + " AND ".join(where),
                                             params).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise APIError({"code": "23505", "message": "duplicate"}) from exc
                return SimpleNamespace(data=[row[0]] if row else [])

        def reserve(key, **kwargs):
            claim = claims(key, **kwargs)[0]
            row = {"id": claim.run_id, "org_id": claim.org_id, "created_by": claim.actor_id, "play_key": "safe",
                   "status": "running", "workflow_run_ids": [],
                   "metadata": {"objective_id": OBJECTIVE, "objective_execution": claim.marker()}}
            return scope.reserve_objective_play(SimpleNamespace(table=lambda _: Query()), row, claim)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(reserve, ["same-tab-key", "same-tab-key"]))
        assert sum(row is None for row in results) == 1
        winning_id = claims("same-tab-key")[0].run_id
        # A restarted worker or timed-out client only sees the original claim.
        assert reserve("same-tab-key")["id"] == winning_id
        assert reserve(None)["workflow_run_ids"] == []
        with pytest.raises(scope.ObjectiveClaimConflict):
            reserve("different-tab-key")
        with pytest.raises(scope.ObjectiveClaimConflict):
            reserve("same-tab-key", plan={"id": PLAY})
        assert reserve("new-revision-key", plan={"id": PLAY}) is None
        # One slot per revision across members: another member's implicit
        # request replays the run; their explicit key cannot alias it.
        assert reserve(None, actor_id=PLAY)["id"] == winning_id
        with pytest.raises(scope.ObjectiveClaimConflict):
            reserve("same-tab-key", actor_id=PLAY)
        assert reserve("same-tab-key", environment_id=PLAY) is None
        changed = claims("same-tab-key", requests=[{"playKey": "changed"}])[0]
        with pytest.raises(scope.ObjectiveClaimConflict):
            scope.existing_objective_claim(SimpleNamespace(table=lambda _: Query()), changed, play_key="safe")


def test_run_slot_is_per_revision_and_a_pre_change_run_is_replayed_for_any_member():
    from uuid import NAMESPACE_URL, uuid5

    first, = claims()
    other, = claims(actor_id=PLAY)
    assert first.run_id == other.run_id
    assert first.run_id != claims(plan={"id": PLAY, "proposed_steps": []})[0].run_id

    # A v1 run (its id included the actor) started by ACTOR before the change.
    legacy_row = {"id": str(uuid5(NAMESPACE_URL, "v1-by-actor")), "org_id": ORG, "created_by": ACTOR,
                  "play_key": "safe", "status": "awaiting_approval",
                  "metadata": {"objective_id": OBJECTIVE, "objective_execution": first.marker()}}

    def path(row, col):
        node = row
        for part in col.replace("->>", "->").split("->"):
            node = node.get(part) if isinstance(node, dict) else None
        return node if not isinstance(node, int) else str(node)

    class Filtered(Rows):
        def __init__(self):
            super().__init__([])
            self.filters = {}

        def eq(self, key, value):
            self.filters[key] = value
            return self

        def execute(self):
            ok = all(path(legacy_row, k) == v for k, v in self.filters.items())
            return SimpleNamespace(data=[legacy_row] if ok else [])

    client = SimpleNamespace(table=lambda _: Filtered())
    # Another member's implicit Execute replays it rather than starting a second run.
    assert scope.existing_objective_claim(client, other, play_key="safe")["id"] == legacy_row["id"]
    assert scope.existing_objective_claim(client, first, play_key="safe")["id"] == legacy_row["id"]
    # Another revision is not that run.
    assert scope.existing_objective_claim(
        client, claims(plan={"id": PLAY, "proposed_steps": []})[0], play_key="safe") is None
    # An explicit key from another member cannot alias it.
    with pytest.raises(scope.ObjectiveClaimConflict):
        scope.existing_objective_claim(client, claims("their-key", actor_id=PLAY)[0], play_key="safe")
