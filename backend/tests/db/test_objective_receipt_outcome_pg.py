"""Objective M1: authorized write -> durable receipt -> independent measurement, on the same run.

Synthetic only, over a disposable PostgreSQL with the real receipt ledger
(``write_invoke_idempotency`` plus its dispatch-commit columns) and the real
outcome ledger with its claim/decision unique indexes. The registered code
paths run unchanged: the ACTIONED bridge (``_record_play_actioned_result``),
the Outcome Pack measurement engine (``measure_actioned_row`` with the
Freshservice ticket recipe) and ``objective_progress``. Only the provider
re-read is a fixture reader, and receipt rows are written in the state the
governed dispatch commit leaves them (this test does not exercise dispatch).
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.services import execution_outcome as eo
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services.execution_outcome import ExecutionOutcomeEvent
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ENV, GOAL, ORG, PLAN, WF

RUN, OTHER_RUN, RECEIPT = (str(UUID(int=i)) for i in (201, 202, 203))
ACTION = "freshservice.tickets.update_status"
TICKET = 42


def _ledger_sql() -> list[str]:
    claims = (MIGRATIONS / "20261007090000_outcome_pack_ledger_claims.sql").read_text()
    unique = [part.strip() + ";" for part in claims.split(";") if "CREATE UNIQUE INDEX" in part]
    dispatch = (MIGRATIONS / "20261128150000_run_write_dispatch_commit.sql").read_text()
    columns = dispatch.split("ALTER TABLE public.write_invoke_idempotency", 1)[1].split(";", 1)[0]
    return [
        (MIGRATIONS / "20260701170000_intelligence_outcome_events.sql").read_text(),
        *unique,
        (MIGRATIONS / "20261212090000_objective_actioned_receipt_unique.sql").read_text(),
        (MIGRATIONS / "20261016032018_write_invoke_idempotency.sql").read_text(),
        "ALTER TABLE public.write_invoke_idempotency" + columns + ";",
    ]


class Client:
    """Minimal PostgREST-shaped client over psycopg (select/insert, eq/gte/order/limit, ->> paths)."""

    def __init__(self, db):
        self.db = db

    def table(self, name):
        return _Query(self.db, name)


class _Query:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.row, self.ordering, self.cap = db, table, [], None, None, None

    def select(self, *_):
        return self

    def insert(self, row):
        self.row = row
        return self

    def eq(self, col, val):
        self.filters.append((col, "=", val))
        return self

    def gte(self, col, val):
        self.filters.append((col, ">=", val))
        return self

    def order(self, col, desc=False):
        self.ordering = (col, desc)
        return self

    def limit(self, n):
        self.cap = n
        return self

    @staticmethod
    def _col(col):
        if "->>" in col:
            base, key = col.split("->>", 1)
            return sql.SQL("({}->>{})").format(sql.Identifier(base), sql.Literal(key))
        return sql.SQL("{}::text").format(sql.Identifier(col))

    def execute(self):
        table = sql.Identifier(self.table)
        if self.row is not None:
            keys = list(self.row)
            values = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in self.row.values()]
            stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING to_jsonb({}.*)").format(
                table, sql.SQL(",").join(map(sql.Identifier, keys)),
                sql.SQL(",").join(sql.Placeholder() for _ in keys), table)
            try:
                return SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, values).fetchall()])
            except psycopg.errors.UniqueViolation as exc:
                raise RuntimeError(f"23505 duplicate key: {exc}") from exc
        stmt = sql.SQL("SELECT to_jsonb(t.*) FROM {} t").format(table)
        params = []
        if self.filters:
            stmt += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(
                self._col(c) + sql.SQL(f" {op} %s") for c, op, _ in self.filters)
            params = [str(v) for _, _, v in self.filters]
        if self.ordering:
            stmt += sql.SQL(" ORDER BY {} {}").format(sql.Identifier(self.ordering[0]),
                                                      sql.SQL("DESC" if self.ordering[1] else "ASC"))
        if self.cap:
            stmt += sql.SQL(" LIMIT {}").format(sql.Literal(int(self.cap)))
        return SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, params).fetchall()])


def _resolved_ticket(_recipe, record_id, _windows):
    # Independent source-of-record re-read: resolved two hours before its SLA deadline.
    assert record_id == str(TICKET)
    return {"current": {"ticket": {"id": TICKET, "created_at": "2026-12-08T08:00:00Z",
                                   "due_by": "2026-12-08T14:00:00Z",
                                   "stats": {"resolved_at": "2026-12-08T12:00:00Z"}}}, "baseline": None}


RECEIPT_STATES = {
    # case: (status, claim_generation, dispatch_claim_generation, dispatch_committed_at, authority run)
    "receipted": ("completed", 1, 1, "2026-12-08T10:00:00Z", RUN),
    "dispatch_not_committed": ("completed", 1, 1, None, RUN),
    "reclaimed_generation": ("completed", 2, 1, "2026-12-08T10:00:00Z", RUN),
    "not_completed": ("in_progress", 1, 1, "2026-12-08T10:00:00Z", RUN),
    "other_run_receipt": ("completed", 1, 1, "2026-12-08T10:00:00Z", OTHER_RUN),
    "bound_record_mismatch": ("completed", 1, 1, "2026-12-08T10:00:00Z", RUN),
}


@requires_pg
@pytest.mark.parametrize("case", [*RECEIPT_STATES, "no_receipt"])
def test_objective_credit_requires_same_run_durable_receipt(case, monkeypatch):
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);", *_ledger_sql()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO organizations VALUES (%s)", (ORG,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')",
                   (GOAL, ORG, Jsonb({"contract": {"environmentId": ENV, "metricKey": "tickets_resolved_within_sla"}})))
        db.execute("ALTER TABLE goals ADD COLUMN created_at timestamptz DEFAULT '2026-12-01'")
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,'[]')",
                   (PLAN, ORG, GOAL, Jsonb({"revision": 1, "environmentId": ENV})))
        bound = TICKET + 1 if case == "bound_record_mismatch" else TICKET
        definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}],
                      "_core_objective_binding": {"version": 1, "action": ACTION,
                                                  "arguments": {"ticket_id": bound, "status": 4}}}
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,definition_snapshot,parameters,environment)
                      VALUES (%s,%s,%s,'execute','completed','approved',%s,%s,'synthetic')""",
                   (RUN, ORG, WF, Jsonb(definition), Jsonb({
                       "_core_objective_environment": ENV,
                       "play": {"key": "sla-rescue", "version": "1", "objective_id": GOAL}})))
        if case != "no_receipt":
            state, generation, dispatched, committed_at, authority = RECEIPT_STATES[case]
            db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,claim_generation,
                              authority_run_id,dispatch_claim_generation,dispatch_committed_at)
                          VALUES (%s,%s,'invoke:fixture',%s,%s,%s,%s,%s,%s)""",
                       (RECEIPT, ORG, ACTION, state, generation, authority, dispatched, committed_at))

        client = Client(db)
        monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})
        event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="api", run_id=RUN, workflow_id=WF,
                                      metadata={"connector_output_refs": [
                                          {"success": True, "invoke_action": ACTION, "ticket_id": TICKET}]})

        def actioned():
            assert eo._record_play_actioned_result(client, event, "completed", "2026-12-08T10:00:01Z") is True
            rows = db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
                                 WHERE metadata->>'verification_state'='ACTIONED' ORDER BY created_at""").fetchall()
            return [r[0] for r in rows]

        def measure(row):
            now = datetime(2026, 12, 9, tzinfo=timezone.utc)
            row = {**row, "created_at": (now - timedelta(hours=12)).isoformat()}
            return measurement.measure_actioned_row(client, ORG, row, reader=_resolved_ticket, now=now)

        def progress():
            return composer.objective_progress(client, ORG, GOAL)

        first, = actioned()
        meta = first["metadata"]
        assert meta["objective_id"] == GOAL and first["workflow_run_id"] == RUN
        # Dispatch is not an outcome: before measurement nothing is credited.
        before = progress()
        assert before["attributedToObjective"] == {} and before["actionsAwaitingVerification"] == 1

        summary = measure(first)
        assert summary.verified >= 1, summary.as_dict()
        verified = [r[0] for r in db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
            WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""").fetchall()]
        assert verified and all(v["workflow_run_id"] == RUN for v in verified)
        after = progress()

        if case == "receipted":
            receipt = meta["governed_receipt"]
            assert meta["objective_credit_basis"] == "durable_receipt"
            assert (receipt["receiptId"], receipt["runId"], receipt["action"]) == (RECEIPT, RUN, ACTION)
            assert all(v["metadata"]["governed_receipt"] == receipt for v in verified)
            credited = after["attributedToObjective"]
            assert credited.get("tickets_resolved_within_sla") == 1.0 and credited.get("tickets_rescued") == 1.0
            assert after["verifiedWithoutReceipt"] == 0

            # Replay: the measurement rerun and a duplicate ACTIONED bridge for the same
            # run add no credit. The receipt credits each metric once.
            assert measure(first).verified == 0
            second = actioned()[-1]
            measure(second)
            assert progress()["attributedToObjective"] == credited

            # Concurrent bridges: both pass the application check before either inserts.
            # The partial unique index admits one ACTIONED row and the loser counts it as recorded.
            monkeypatch.setattr(eo, "_receipted_action_recorded", lambda *_a, **_k: False)
            raced = actioned()
            assert [r["id"] for r in raced] == [first["id"]]
            assert progress()["attributedToObjective"] == credited
            return

        expected_basis = "bound_record_mismatch" if case == "bound_record_mismatch" else "no_durable_receipt"
        assert meta["governed_receipt"] is None and meta["objective_credit_basis"] == expected_basis
        # The source re-read still happened and is visible, but it earns the Objective nothing.
        assert after["attributedToObjective"] == {}
        assert after["verifiedWithoutReceipt"] == len([v for v in verified if v["metadata"].get("counted_in_total")])


def test_receipt_reference_copied_to_another_run_earns_nothing():
    from app.services.objective_outcome_receipts import credit_objective_results

    receipt = {"receiptId": RECEIPT, "runId": RUN, "action": ACTION}
    action = {"id": "act-1", "workflow_run_id": RUN,
              "metadata": {"objective_id": GOAL, "verification_state": "ACTIONED", "governed_receipt": receipt}}
    meta = {"objective_id": GOAL, "verification_state": "VERIFIED SUCCESS", "counted_in_total": True,
            "metric_key": "tickets_rescued", "delta_value": 1, "governed_receipt": receipt,
            "verified_from_actioned_outcome_id": "act-1", "decision_key": "act-1|tickets_rescued"}
    own = credit_objective_results([action, {"id": "v-1", "workflow_run_id": RUN, "metadata": meta}], GOAL)
    copied = credit_objective_results([action, {"id": "v-2", "workflow_run_id": OTHER_RUN, "metadata": meta}], GOAL)
    assert own["attributedToObjective"] == {"tickets_rescued": 1.0}
    assert copied["attributedToObjective"] == {} and copied["verifiedWithoutReceipt"] == 1
    # A verified row with no ACTIONED action of this Objective behind it earns nothing.
    orphan = credit_objective_results([{"id": "v-3", "workflow_run_id": RUN, "metadata": meta}], GOAL)
    assert orphan["attributedToObjective"] == {} and orphan["verifiedWithoutReceipt"] == 0
