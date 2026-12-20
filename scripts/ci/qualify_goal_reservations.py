"""Development-only red test of an exclusion prerequisite. No single-action API is installed.

Capture the two canonical pre-insert payloads from the signed, installed CRM
fixture. Test the matching storage boundary separately on a fully migrated
disposable stack. No approvals, provider effects, outcome evaluation or learning.
"""
import json
import os
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from app.services import objective_execution_scope as scope
from app.services.objective_decision_lineage import plan_decision_id


def test_signed_bulk_and_unsupported_single(monkeypatch):
    from qualify_crm_deal_preflight import ORG, PLAYS, fx, install, signed_goal

    with signed_goal(monkeypatch) as case:
        db, client, _, http, member, reviewer, _, route, goal, plan = case
        workflows = {key: install(db, client, http, member, key, goal) for key in PLAYS}
        assert len(set(workflows.values())) == 2
        url = f"{route}/{goal}"
        revision = plan["id"]
        with psycopg.connect(db.info.dsn, autocommit=True) as fresh:
            (saved, steps), = fresh.execute(
                "SELECT id::text,proposed_steps FROM goal_plans WHERE org_id=%s AND goal_id=%s",
                (ORG, goal)).fetchall()
            assert saved == revision and steps == plan["proposed_steps"]
            ordered = [s["playKey"] for s in steps if s["playKey"] in PLAYS]
            assert len(ordered) == 2 and set(ordered) == set(PLAYS)
            decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=revision, step_key=ordered[1])
            body = {"revisionId": revision, "decisionId": decision}
            headers = {**member, "Idempotency-Key": "bulk-start"}

            def counts():
                return fresh.execute("""SELECT (SELECT count(*) FROM play_runs),
                    (SELECT count(*) FROM workflow_runs), (SELECT count(*) FROM run_approvals),
                    (SELECT count(*) FROM write_invoke_idempotency),
                    (SELECT count(*) FROM intelligence_outcome_events), (SELECT writes FROM fixture_deal)""").fetchone()

            # A separate route is required. Unknown fields on /execute are unsafe.
            assert http.post(url + "/execute-one", headers=headers, json=body).status_code == 404
            assert http.post(url + "/execute", headers=headers,
                             json={**body, "revisionId": str(uuid4())}).status_code == 409
            assert http.post(url + "/execute", headers=headers,
                             json={**body, "decisionId": str(uuid4())}).status_code == 422
            assert counts() == (0, 0, 0, 0, 0, 0)

            # Observe exact production inputs, then delegate without altering the request or response.
            vector, inserts = {}, []
            build, reserve = scope.objective_claims, scope.reserve_objective_play

            def trace_build(**kwargs):
                claims = build(**kwargs)
                if not vector:
                    vector.update(plan={"id": revision, "proposed_steps": steps,
                                        "estimated_impact": plan.get("estimated_impact") or {}},
                                  requests=deepcopy(kwargs["requests"]))
                return claims

            def trace_insert(store, row, claim):
                inserts.append({"row": deepcopy(row), "claim": asdict(claim)})
                return reserve(store, row, claim)

            monkeypatch.setattr(scope, "objective_claims", trace_build)
            monkeypatch.setattr(fx.plays, "reserve_objective_play", trace_insert)
            result = http.post(url + "/execute", headers=headers, json=body)
            assert result.status_code == 200, result.status_code
            assert result.json()["started"] == ordered
            assert len(inserts) == 2 and len(vector["requests"]) == 2
            assert counts() == (2, 2, 0, 0, 0, 0)
            assert fresh.execute("SELECT status,count(*) FROM workflow_runs GROUP BY status").fetchall() == [
                ("pending_approval", 2)]
            for i, captured in enumerate(inserts):
                row, claim = captured["row"], scope.ObjectivePlayClaim(**captured["claim"])
                assert claim.index == i and not claim.intervention_slot
                assert row["id"] == claim.run_id and row["metadata"]["objective_execution"] == claim.marker()
                assert row["play_key"] == ordered[i] and row["workflow_run_ids"] == []
                assert row["metadata"]["plan_revision_id"] == saved
                assert row["metadata"]["decision_id"] == plan_decision_id(
                    org_id=ORG, objective_id=goal, revision_id=saved, step_key=ordered[i])
            replay = http.post(url + "/execute", headers=headers, json=body)
            assert replay.status_code == 200 and replay.json()["started"] == []
            assert any(s["state"] == "existing_execution" for s in replay.json()["steps"])
            assert http.post(url + "/execute", headers={**headers, "Idempotency-Key": "different"},
                             json=body).status_code == 409
            assert counts() == (2, 2, 0, 0, 0, 0) and len(inserts) == 2
            # Only synthetic claim fields. Never persist HTTP headers, credentials or provider records.
            Path(os.environ["RESERVATION_CAPTURE"]).write_text(json.dumps({
                **vector, "inserts": inserts, "second_actor": fx.REVIEWER}))
            print("signed: unsupported route 404, stale 409, wrong ID 422, named bulk two pending,"
                  " exact replay stable, changed key 409, no approvals, effects, receipts or outcomes")


class SqlRuns:
    """SQL transport for the production reservation helper, no change to constraints."""
    def __init__(self, db):
        self.db, self.filters = db, {}

    def table(self, name):
        assert name == "play_runs"
        return self

    def insert(self, row):
        self.row = row
        return self

    def select(self, columns):
        return self

    def eq(self, key, value):
        assert key in {"id", "org_id"}
        self.filters[key] = value
        return self

    def limit(self, count):
        assert count == 2
        return self

    def execute(self):
        from types import SimpleNamespace

        if self.filters:
            rows = self.db.execute("SELECT to_jsonb(r) FROM public.play_runs r WHERE id=%s AND org_id=%s LIMIT 2",
                                   (self.filters["id"], self.filters["org_id"])).fetchall()
        else:
            assert self.row["workflow_run_ids"] == [] and self.row["status"] == "running"
            statement = sql.SQL("INSERT INTO public.play_runs AS r ({}) VALUES ({}) RETURNING to_jsonb(r)").format(
                sql.SQL(",").join(map(sql.Identifier, self.row)),
                sql.SQL(",").join(sql.Placeholder() for _ in self.row))
            args = [Jsonb(v) if isinstance(v, dict) else v for v in self.row.values()]
            rows = self.db.execute(statement, args).fetchall()
        return SimpleNamespace(data=[r[0] for r in rows])


def inventory(db):
    indexes = db.execute("""SELECT indexname,indexdef FROM pg_indexes
        WHERE schemaname='public' AND tablename='play_runs' ORDER BY 1""").fetchall()
    constraints = db.execute("""SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid='public.play_runs'::regclass ORDER BY 1""").fetchall()
    triggers = db.execute("""SELECT tgname,tgenabled FROM pg_trigger
        WHERE tgrelid='public.play_runs'::regclass AND NOT tgisinternal ORDER BY 1""").fetchall()
    print("play_runs catalogs", json.dumps(dict(indexes=indexes, constraints=constraints, triggers=triggers)))
    assert "play_runs_objective_start_key_uidx" in dict(indexes)
    assert any(definition == "PRIMARY KEY (id)" for _, definition in constraints)


def exercise(dsn, packet):
    from contextlib import contextmanager

    captured = packet["inserts"]
    base = scope.ObjectivePlayClaim(**captured[0]["claim"])
    with psycopg.connect(dsn, autocommit=True) as setup:
        inventory(setup)
        setup.execute("INSERT INTO organizations(id,name,slug,status) VALUES (%s,'Isolated test','goal-reservation-ci','active')",
                      (base.org_id,))
        for entry in captured:
            row = entry["row"]
            setup.execute("""INSERT INTO play_installations
                (id,org_id,play_key,play_version,environment_name,operating_mode,status)
                VALUES (%s,%s,%s,%s,'staging',%s,'active')""",
                (row["installation_id"], row["org_id"], row["play_key"], row["play_version"], row["operating_mode"]))
        privileges = all(setup.execute("SELECT has_table_privilege('service_role','public.play_runs',%s)",
                                        (verb,)).fetchone()[0] for verb in ("INSERT", "SELECT"))
        print("reservation SQL role", "service_role" if privileges else "disposable schema owner only")

    @contextmanager
    def session():
        with psycopg.connect(dsn) as db:
            if privileges:
                db.execute("SET LOCAL ROLE service_role")
            db.execute("SET LOCAL lock_timeout='4s'")
            db.execute("SET LOCAL statement_timeout='8s'")
            yield db

    def proposal(index, actor, key, goal):
        requests = [{**r, "objectiveId": goal} for r in packet["requests"]]
        claim = scope.objective_claims(org_id=base.org_id, environment_id=base.environment_id, actor_id=actor,
                                       objective_id=goal, plan=packet["plan"], requests=requests, key=key)[index]
        row = deepcopy(captured[index]["row"])
        row.update(id=claim.run_id, created_by=actor)
        row["metadata"].update(objective_id=goal, objective_execution=claim.marker(),
                               decision_id=plan_decision_id(org_id=base.org_id, objective_id=goal,
                                                            revision_id=base.revision, step_key=row["play_key"]))
        if actor == base.actor_id and goal == base.objective_id and key == "bulk-start":
            assert row == captured[index]["row"] and asdict(claim) == captured[index]["claim"]
        return claim, row

    def reserve(db, item):
        claim, row = item
        assert scope.reserve_objective_play(SqlRuns(db), row, claim) is None

    def verify_replay(item):
        claim, row = item
        with session() as fresh:
            prior = scope.existing_objective_claim(SqlRuns(fresh), claim, play_key=row["play_key"])
            assert prior["id"] == row["id"] and prior["status"] == "running" and prior["workflow_run_ids"] == []

    # Model the proposed selected claim at its ORIGINAL index. A legacy bulk
    # request first attempts index 0. No decision, receipt or vote is inserted.
    # Use fresh synthetic scopes for additional interleavings. The first pair
    # exactly reproduces both signed pre-insert payloads.
    # Probe the identical original vector in reverse order too. Roll back
    # this pair so the same physical identities remain available for commit.
    breaches = []
    with session() as left:
        reserve(left, proposal(0, base.actor_id, "bulk-start", base.objective_id))
        try:
            with session() as right:
                assert left.info.backend_pid != right.info.backend_pid
                reserve(right, proposal(1, base.actor_id, "bulk-start", base.objective_id))
                right.rollback()
        except psycopg.errors.UniqueViolation:
            pass
        else:
            print("exact signed vector bulk-first both inserts returned before rollback")
            breaches.append("reverse-signed-vector")
        left.rollback()

    for same_actor, same_key in ((True, True), (True, False), (False, True), (False, False)):
        for first in ("selected", "bulk"):
            goal = base.objective_id if same_actor and same_key and first == "selected" else str(uuid4())
            bulk = proposal(0, base.actor_id, "bulk-start", goal)
            selected = proposal(1, base.actor_id if same_actor else packet["second_actor"],
                                "bulk-start" if same_key else "other-start", goal)
            a, b = (selected, bulk) if first == "selected" else (bulk, selected)
            # Two overlapping transactions. Keep the first reservation uncommitted
            # until the contender has attempted its insert. A timeout is not a pass.
            with session() as left:
                reserve(left, a)
                try:
                    with session() as right:
                        assert left.info.backend_pid != right.info.backend_pid
                        assert right.execute("SELECT count(*) FROM play_runs WHERE id=%s", (a[0].run_id,)).fetchone() == (0,)
                        reserve(right, b)
                except psycopg.errors.UniqueViolation:
                    pass
            with session() as reader:
                persisted = reader.execute("""SELECT id::text FROM play_runs WHERE org_id=%s
                    AND metadata->>'objective_id'=%s AND metadata->'objective_execution'->>'revision'=%s""",
                    (base.org_id, goal, base.revision)).fetchall()
            ids = {r[0] for r in persisted}
            assert a[0].run_id in ids and ids <= {a[0].run_id, b[0].run_id}
            verify_replay(a)
            print(f"overlap first={first} same_actor={same_actor} same_key={same_key} rows={len(ids)}")
            if len(ids) != 1:
                breaches.append((first, same_actor, same_key))

    # Committed reservation before workflow link. Drop the first session, then
    # verify the exact replay and a competing sibling through fresh connections.
    goal = str(uuid4())
    selected = proposal(1, base.actor_id, "selected", goal)
    with session() as prior:
        reserve(prior, selected)
    verify_replay(selected)
    try:
        with session() as duplicate:
            reserve(duplicate, selected)
    except psycopg.errors.UniqueViolation as err:
        print("same slot refused", err.diag.constraint_name)
    else:
        raise AssertionError("same slot inserted twice")
    try:
        with session() as later:
            reserve(later, proposal(0, base.actor_id, "bulk-start", goal))
    except psycopg.errors.UniqueViolation:
        pass
    else:
        breaches.append("committed-before-link")
    with session() as reader:
        n, = reader.execute("SELECT count(*) FROM play_runs WHERE metadata->>'objective_id'=%s", (goal,)).fetchone()
        print("after disconnect before link, committed rows", n)
    print("exclusion violations", len(breaches))
    assert not breaches, "Play reservation does not exclude sibling starts"


if __name__ == "__main__":
    import sys
    import traceback
    from msp_local_config import local_database_url

    if not __debug__ or not os.environ.get("MSP_LOCAL_CONFIG") or os.environ.get("APP_ENV") != "test":
        sys.exit("Disposable harness required")
    try:
        exercise(local_database_url(), json.loads(Path(os.environ["RESERVATION_CAPTURE"]).read_text()))
    except psycopg.Error as err:
        sys.exit(f"Disposable SQL error {err.sqlstate} at line {traceback.extract_tb(err.__traceback__)[0].lineno}")
