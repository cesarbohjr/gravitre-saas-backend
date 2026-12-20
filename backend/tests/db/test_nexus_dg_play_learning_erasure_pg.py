"""NEXUS-DG-001 adversarial matrix, case D on real PostgreSQL: erasure of Play-learning inputs (CH-33).

Companion to ``tests/services/test_nexus_dg_learning_adversarial_matrix.py`` (same production code over
the in-memory store). Here the three learning tables and the outcome ledger are the real tables from
the migrations, with the ledger's real partial unique indexes, so this proves at the database that the
erasure marker is accepted by the outcome ledger, that the deletes remove exactly the organization's
delivered rows, and that re-measurement does not re-create them.

Real: ``erase_play_learning_inputs``, ``deliver_verified_play_learning``, ``measure_actioned_row``, the
strategy ledger ranking and the planner's ``strategy_evidence``/``recommend_plan``, through the ``World``
harness of ``test_nexus_decision_genome_chain_pg`` (synthetic scope; the provider re-read is a fixture
reader). The PostgREST-shaped test client is extended here with ``delete`` and nested JSON paths only.
No migration is added or needed: the marker is a row of the existing outcome ledger.
"""
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB
from app.services.verified_play_learning import (
    ERASURE_EVENT, EVENT_TABLE, SIGNAL_TABLE, SOURCE, STRATEGY_TABLE,
    deliver_verified_play_learning, erase_play_learning_inputs,
)
from tests.db.pg_harness import requires_pg
from tests.db.test_nexus_decision_genome_chain_pg import (  # noqa: F401
    METRIC, NOW, ORG, OTHER_ORG, PLAY, RIVAL_BEFORE, world,
)
from tests.db.test_objective_receipt_outcome_pg import _Query

LEARNING_TABLES = (EVENT_TABLE, SIGNAL_TABLE, STRATEGY_TABLE)


class _ErasingQuery(_Query):
    """The shared test query plus DELETE ... RETURNING and ``a->b->>c`` paths."""

    deleting = False

    def delete(self):
        self.deleting = True
        return self

    @staticmethod
    def _col(col):
        if "->" not in col:
            return _Query._col(col)
        base, *path = col.replace("->>", "->").split("->")
        return sql.SQL("({} #>> {})").format(sql.Identifier(base), sql.Literal("{" + ",".join(path) + "}"))

    def execute(self):
        if not self.deleting:
            return super().execute()
        assert self.filters, "an unfiltered delete is never sent"
        stmt = sql.SQL("DELETE FROM {} t WHERE ").format(sql.Identifier(self.table)) + sql.SQL(" AND ").join(
            self._col(c) + sql.SQL(f" {op} %s") for c, op, _ in self.filters) + sql.SQL(" RETURNING to_jsonb(t.*)")
        return SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, [str(v) for _, _, v in self.filters]).fetchall()])


@pytest.fixture()
def erasing(world):  # noqa: F811
    world.client.table = lambda name: _ErasingQuery(world.db, name)
    return world


def _delivered(world, org):  # noqa: F811
    return {table: world.rows(table, "org_id=%s AND metadata->>'learning_source'=%s", (org, SOURCE))
            for table in LEARNING_TABLES}


@requires_pg
@pytest.mark.parametrize("scope", ["org", "receipt"])
def test_erasure_removes_only_this_organizations_inputs_and_they_stay_removed(erasing, scope):
    """After erasure the next plan is not influenced, re-measurement re-creates nothing, another org is untouched."""
    world = erasing  # noqa: F811
    actions = [world.act(i) for i in range(MIN_SAMPLES_FOR_UCB)]
    for action in actions:
        assert world.measure(action, in_sla=True).verified >= 1
    neutral = sorted([PLAY, RIVAL_BEFORE])
    order, used, evidence = world.plan(rivals=(RIVAL_BEFORE,))
    assert (order, used) == (neutral[::-1], True) and evidence[PLAY]["decidedSamples"] == MIN_SAMPLES_FOR_UCB
    mine = _delivered(world, ORG)
    assert all(len(rows) >= MIN_SAMPLES_FOR_UCB for rows in mine.values())
    # Another tenant holds delivered rows with the very same receipt ids.
    for table, rows in mine.items():
        for row in rows:
            copy = {k: v for k, v in row.items() if k != "id" and v is not None}
            copy["org_id"] = OTHER_ORG
            world.db.execute(
                sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier, copy)),
                    sql.SQL(",").join(sql.Placeholder() for _ in copy)),
                [Jsonb(v) if isinstance(v, (dict, list)) else v for v in copy.values()])
    foreign = _delivered(world, OTHER_ORG)
    assert {table: len(rows) for table, rows in foreign.items()} == {table: len(rows) for table, rows in mine.items()}

    def kept():
        return (world.rows(EVENT_TABLE, "outcome_event='play_business_result' ORDER BY id"),
                world.rows("write_invoke_idempotency", "true ORDER BY id"),
                world.rows("workflow_runs", "true ORDER BY id"))
    before = kept()
    receipt = actions[-1]["metadata"]["governed_receipt"]["receiptId"] if scope == "receipt" else None

    def of_scope(row):
        return receipt is None or row["metadata"].get("governed_receipt_id") == receipt

    result = erase_play_learning_inputs(world.client, ORG, receipt_id=receipt, now=NOW)

    assert result["marker_created"] is True
    assert result["removed"] == {table: sum(of_scope(r) for r in rows) for table, rows in mine.items()}
    assert result["removed_total"] >= len(LEARNING_TABLES)
    assert _delivered(world, ORG) == {table: [r for r in rows if not of_scope(r)] for table, rows in mine.items()}
    assert _delivered(world, OTHER_ORG) == foreign                       # another organization is untouched
    assert kept() == before                                               # decisions, receipts and runs are untouched
    marker, = world.rows(EVENT_TABLE, "outcome_event=%s", (ERASURE_EVENT,))
    assert marker["org_id"] == ORG and marker["metadata"]["erasure_scope"] == scope

    # The next plan is not influenced by what was erased.
    order, used, evidence = world.plan(rivals=(RIVAL_BEFORE,))
    remaining = 0 if scope == "org" else MIN_SAMPLES_FOR_UCB - 1
    assert (order, used) == (neutral, False) and evidence[PLAY]["decidedSamples"] == remaining

    # Neither re-measurement nor a replay of the stored decisions re-creates the erased rows.
    after = _delivered(world, ORG)
    for action in actions:
        again = world.measure(action, in_sla=True)
        assert (again.verified, again.failed, again.errors, again.learning_pending) == (0, 0, 0, 0), again.as_dict()
    decisions = world.rows(EVENT_TABLE, "org_id=%s AND metadata->>'source_of_record_verified'='true'"
                                        " AND metadata->>'metric_key'=%s", (ORG, METRIC))
    assert len(decisions) == MIN_SAMPLES_FOR_UCB
    outcomes = sorted(deliver_verified_play_learning(world.client, ORG, row["id"], delivered_at=NOW) for row in decisions)
    assert outcomes == (["ineligible"] * MIN_SAMPLES_FOR_UCB if scope == "org"
                        else ["complete"] * (MIN_SAMPLES_FOR_UCB - 1) + ["ineligible"])
    assert _delivered(world, ORG) == after and _delivered(world, OTHER_ORG) == foreign
    assert world.plan(rivals=(RIVAL_BEFORE,))[:2] == (neutral, False)

    # A second call is a no-op: nothing removed, no second marker, no row changed.
    second = erase_play_learning_inputs(world.client, ORG, receipt_id=receipt, now=NOW)
    assert second["removed_total"] == 0 and second["marker_created"] is False
    assert second["removed"] == {table: 0 for table in LEARNING_TABLES}
    assert world.rows(EVENT_TABLE, "outcome_event=%s", (ERASURE_EVENT,)) == [marker]
    assert _delivered(world, ORG) == after and _delivered(world, OTHER_ORG) == foreign and kept() == before


@requires_pg
@pytest.mark.parametrize("scope", ["org", "receipt"])
@pytest.mark.parametrize("interrupted", [False, True], ids=["ack", "crash"])
def test_erasure_overtakes_delivery_before_strategy_commit(erasing, scope, interrupted):
    """Interleave real autocommit sessions at SQL boundaries, without timing sleeps."""
    w = erasing
    actions = [w.act(i) for i in range(MIN_SAMPLES_FOR_UCB)]
    for action in actions:
        assert w.measure(action, in_sla=True).verified >= 1
    neutral = sorted([PLAY, RIVAL_BEFORE])
    assert w.plan(rivals=(RIVAL_BEFORE,))[:2] == (neutral[::-1], True)
    credit = w.credit()["attributedToObjective"]
    assert credit[METRIC] == MIN_SAMPLES_FOR_UCB
    receipt = actions[-1]["metadata"]["governed_receipt"]["receiptId"]
    target, = [r for r in w.ledger() if r["metadata"]["governed_receipt_id"] == receipt]
    result_id = target["metadata"]["verified_result_id"]
    # Reopen the real verified result at the last missing channel.
    w.db.execute(sql.SQL("DELETE FROM {} WHERE org_id=%s AND id=%s").format(
        sql.Identifier(STRATEGY_TABLE)), (ORG, target["id"]))
    assert w.plan(rivals=(RIVAL_BEFORE,))[:2] == (neutral, False)
    snapshots = []

    class WorkerStopped(BaseException):
        pass

    class InFlight(_ErasingQuery):
        def execute(self):
            if self.table != STRATEGY_TABLE or self.row is None:
                return super().execute()
            # The writer already checked eligibility. Erasure commits first.
            erased = erase_play_learning_inputs(w.client, ORG, now=NOW,
                                                 receipt_id=receipt if scope == "receipt" else None)
            assert erased["marker_created"]
            response = super().execute()
            # A separate reader can see the stale commit before any acknowledgement.
            assert any(r["id"] == target["id"] for r in w.ledger())
            snapshots.append(w.plan(rivals=(RIVAL_BEFORE,)))
            if interrupted:
                raise WorkerStopped
            return response

    with psycopg.connect(host=w.db.info.host, port=w.db.info.port, dbname="postgres",
                         user="postgres", autocommit=True) as writer:
        client = SimpleNamespace(table=lambda name: InFlight(writer, name))
        if interrupted:
            with pytest.raises(WorkerStopped):
                deliver_verified_play_learning(client, ORG, result_id, delivered_at=NOW)
        else:
            status = deliver_verified_play_learning(client, ORG, result_id, delivered_at=NOW)

    remaining = 0 if scope == "org" else MIN_SAMPLES_FOR_UCB - 1
    (order, used, evidence), = snapshots
    assert (order, used, evidence[PLAY]["decidedSamples"]) == (neutral, False, remaining)
    assert w.plan(rivals=(RIVAL_BEFORE,))[:2] == (neutral, False)
    if not interrupted:
        assert status == "ineligible"
        assert len(w.ledger()) == remaining
    for _ in range(2):
        assert deliver_verified_play_learning(w.client, ORG, result_id, delivered_at=NOW) == "ineligible"
        assert len(w.ledger()) == remaining
        assert all(r["metadata"]["verified_result_id"] != result_id
                   for rows in _delivered(w, ORG).values() for r in rows)
        assert w.measure(actions[-1], in_sla=True).verified == 0
        assert w.credit()["attributedToObjective"] == credit
    if scope == "receipt":
        assert w.measure(w.act(len(actions)), in_sla=True).verified >= 1
        assert w.plan(rivals=(RIVAL_BEFORE,))[:2] == (neutral[::-1], True)


@requires_pg
def test_unproven_marker_set_abstains_without_removing_votes(erasing):
    w = erasing
    for i in range(MIN_SAMPLES_FOR_UCB):
        assert w.measure(w.act(i), in_sla=True).verified >= 1
    neutral = sorted([PLAY, RIVAL_BEFORE])
    assert w.plan(rivals=(RIVAL_BEFORE,))[:2] == (neutral[::-1], True)
    before = _delivered(w, ORG)

    class MarkerRead(_ErasingQuery):
        def execute(self):
            result = super().execute()
            if self.table == EVENT_TABLE and ("outcome_event", "=", ERASURE_EVENT) in self.filters:
                if mode == "unreadable":
                    raise RuntimeError("marker read unavailable")
                if mode == "truncated":
                    result.count = 1
                else:
                    result.count = 1
                    result.data = [{"id": "bad", "org_id": ORG, "outcome_event": ERASURE_EVENT,
                                    "metadata": {"erasure_scope": "org", "erased_through": "unknown"}}]
            return result

    w.client.table = lambda name: MarkerRead(w.db, name)
    for mode in ("unreadable", "truncated", "malformed"):
        assert w.plan(rivals=(RIVAL_BEFORE,)) == (neutral, False, {}), mode
        assert _delivered(w, ORG) == before
    w.client.table = lambda name: _ErasingQuery(w.db, name)
    assert w.plan(rivals=(RIVAL_BEFORE,))[:2] == (neutral[::-1], True)
