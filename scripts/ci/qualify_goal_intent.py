"""Disposable storage experiment, never imported by product code.

Use the signed two-step payload as a template. Only the DB admission boundary
is under test. No single route, managed migration, grant or workflow dispatch.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import psycopg

from qualify_goal_reservations import SqlRuns, inventory, plan_decision_id, scope
from msp_local_config import local_database_url


def prove(dsn, packet):
    captured = packet["inserts"]
    base = scope.ObjectivePlayClaim(**captured[0]["claim"])

    @contextmanager
    def writer():
        with psycopg.connect(dsn) as db:
            db.execute("SET LOCAL ROLE service_role")
            db.execute("SET LOCAL lock_timeout='12s'")
            db.execute("SET LOCAL statement_timeout='15s'")
            yield db

    def vector(goal, *, actor=base.actor_id, key="bulk-start", revision=base.revision):
        plan = {**packet["plan"], "id": revision}
        requests = [{**r, "objectiveId": goal} for r in packet["requests"]]
        claims = scope.objective_claims(org_id=base.org_id, environment_id=base.environment_id,
            actor_id=actor, objective_id=goal, plan=plan, requests=requests, key=key)
        pairs = []
        for claim, entry in zip(claims, captured, strict=True):
            row = deepcopy(entry["row"])
            row.update(id=claim.run_id, created_by=actor)
            row["metadata"].update(objective_id=goal, objective_execution=claim.marker(),
                plan_revision_id=revision, decision_id=plan_decision_id(org_id=base.org_id, objective_id=goal,
                    revision_id=revision, step_key=row["play_key"]))
            pairs.append((claim, row))
        return pairs

    def marked(item, mode):
        claim, row = deepcopy(item)
        row["metadata"]["objective_execution"]["mode"] = mode
        return claim, row

    def reserve(db, item):
        claim, row = item
        assert scope.reserve_objective_play(SqlRuns(db), row, claim) is None

    def attempt(db, item):
        try:
            reserve(db, item)
        except psycopg.Error as exc:
            db.rollback()
            if exc.sqlstate == "P7601":
                return "conflict"
            if exc.sqlstate == "23505" and exc.diag.constraint_name in {
                "play_runs_pkey", "play_runs_objective_start_key_uidx"
            }:
                # A real PK collision alone is not a replay. Check the immutable
                # request via a fresh connection, excluding generated timestamps.
                claim, row = item
                with writer() as fresh:
                    prior = fresh.execute("SELECT to_jsonb(r) FROM play_runs r WHERE org_id=%s AND id=%s",
                                          (base.org_id, claim.run_id)).fetchone()
                if prior and all(prior[0][k] == row[k] for k in (
                        "id", "org_id", "installation_id", "created_by", "play_key", "play_version",
                        "operating_mode", "trigger_type", "metadata")):
                    return "replay"
                return "conflict"
            raise
        db.commit()
        return "reserved"

    def submit(item):
        with writer() as db:
            return attempt(db, item)

    def check(goal, mode, expected, revision=base.revision):
        with psycopg.connect(dsn) as reader:
            admissions = reader.execute("""SELECT mode FROM intent_fixture.execution
                WHERE org=%s AND workspace=%s AND goal=%s AND revision=%s""",
                (base.org_id, base.environment_id, goal, revision)).fetchall()
            assert admissions == ([(mode,)] if mode else [])
            rows = reader.execute("""SELECT id::text,play_key,status,workflow_run_ids FROM public.play_runs
                WHERE org_id=%s AND metadata->>'objective_id'=%s
                AND metadata#>>'{objective_execution,revision}'=%s""", (base.org_id, goal, revision)).fetchall()
            assert sorted(rows) == sorted((c.run_id, r["play_key"], "running", []) for c, r in expected)

    with psycopg.connect(dsn) as setup:
        inventory(setup)
        setup.execute("INSERT INTO organizations(id,name,slug,status) VALUES (%s,'Fixture','goal-intent-ci','active')",
                      (base.org_id,))
        for entry in captured:
            row = entry["row"]
            setup.execute("""INSERT INTO play_installations
                (id,org_id,play_key,play_version,environment_name,operating_mode,status)
                VALUES (%s,%s,%s,%s,'staging',%s,'active')""",
                (row["installation_id"], row["org_id"], row["play_key"], row["play_version"], row["operating_mode"]))

    # Pre-upgrade fixture. No contract trigger exists when this row arrives.
    old_goal = str(uuid4())
    old = vector(old_goal)
    assert submit(old[0]) == "reserved"
    with psycopg.connect(dsn) as setup:
        setup.execute(Path(__file__).with_name("goal_intent_prototype.sql").read_text())
    assert submit(marked(old[1], "single")) == "conflict"
    assert submit(old[1]) == "reserved"
    check(old_goal, "bulk", old)
    print("pre-install bulk protected, legacy second step retained")

    def overlap(first, second, *, rollback=False):
        # Observe an actual PostgreSQL lock wait before releasing the winner.
        with ThreadPoolExecutor(max_workers=1) as pool, writer() as left, writer() as right:
            reserve(left, first)
            pid = right.info.backend_pid
            pending = pool.submit(attempt, right, second)
            until = time.monotonic() + 5
            while not left.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (pid,)).fetchone()[0]:
                assert not pending.done() and time.monotonic() < until, "contender did not wait for election"
                time.sleep(.01)
            if rollback:
                left.rollback()
            else:
                left.commit()
            result = pending.result(timeout=10)
            assert result == ("reserved" if rollback else "conflict"), result

    n = 0
    for legacy in (True, False):
        for single_first in (True, False):
            for same_actor in (True, False):
                for same_key in (True, False):
                    goal = base.objective_id if n == 0 else str(uuid4())
                    bulk = vector(goal)
                    if not n:
                        assert [row for _, row in bulk] == [item["row"] for item in captured]
                    if not legacy:
                        bulk = [marked(item, "bulk") for item in bulk]
                    one = marked(vector(goal, actor=base.actor_id if same_actor else packet["second_actor"],
                                        key="bulk-start" if same_key else "other")[1], "single")
                    if single_first:
                        overlap(one, bulk[0])
                        assert submit(one) == "replay"
                        assert submit(bulk[1]) == "conflict"
                        check(goal, "single", [one])
                    else:
                        overlap(bulk[0], one)
                        assert submit(bulk[1]) == "reserved"
                        assert submit(bulk[0]) == submit(bulk[1]) == "replay"
                        check(goal, "bulk", bulk)
                    n += 1
    assert n == 16
    print("16 blocked contenders verified across arrival order, actor, key and legacy/current bulk")

    for single_first in (True, False):
        goal = str(uuid4())
        bulk = vector(goal)
        one = marked(bulk[1], "single")
        if single_first:
            overlap(one, bulk[0], rollback=True)
            assert submit(bulk[1]) == "reserved"
            check(goal, "bulk", bulk)
        else:
            overlap(bulk[0], one, rollback=True)
            check(goal, "single", [one])
    print("both rollback orders released election to waiting contender")

    goal = str(uuid4())
    bulk = vector(goal)
    one = marked(bulk[1], "single")
    assert submit(one) == "reserved"  # lose acknowledgement before workflow link
    assert submit(one) == "replay"
    assert submit(marked(bulk[0], "single")) == "conflict"
    assert submit(bulk[0]) == "conflict"
    for field, value in (("play_version", "different"), ("installation_id", bulk[0][1]["installation_id"])):
        changed = deepcopy(one)
        changed[1][field] = value
        assert submit(changed) == "conflict"
    changed = deepcopy(one)
    changed[1]["metadata"]["objective_execution"]["request_digest"] = "f" * 64
    assert submit(changed) == "conflict"
    assert submit(marked(vector(goal, key="changed")[1], "single")) == "conflict"
    # The old handler must not mistake a new-mode row for its own replay.
    with writer() as db:
        try:
            scope.existing_objective_claim(SqlRuns(db), bulk[1][0], play_key=bulk[1][1]["play_key"])
        except scope.ObjectiveClaimConflict:
            pass
        else:
            raise AssertionError("legacy replay alias")
    check(goal, "single", [one])
    print("disconnect before link retained exact reservation, rejected changed scope, key, digest and legacy alias")

    # New revision is an isolated storage scope. Its product authorization
    # and approval are separate prerequisites not conferred by this test.
    rev = str(uuid4())
    try:
        submit(marked(vector(goal, revision=rev)[1], "single"))
    except psycopg.errors.UniqueViolation as exc:
        assert exc.diag.table_name == "execution"
    else:
        raise AssertionError("old key reused on another revision")
    check(goal, None, [], rev)
    later = vector(goal, key="new-revision", revision=rev)
    assert submit(later[0]) == submit(later[1]) == "reserved"
    check(goal, "bulk", later, rev)
    check(goal, "single", [one])
    print("distinct revision and new key allowed, original choice retained")

    # A failed Play insert must not commit an orphaned intent.
    goal = str(uuid4())
    bulk = vector(goal)
    invalid = marked(bulk[1], "single")
    invalid[1]["installation_id"] = str(uuid4())
    try:
        submit(invalid)
    except psycopg.errors.ForeignKeyViolation:
        pass
    else:
        raise AssertionError("missing installation accepted")
    check(goal, None, [])
    assert submit(bulk[0]) == submit(bulk[1]) == "reserved"
    check(goal, "bulk", bulk)
    print("failed insert rolled back intent, later bulk admitted")
    print("storage prototype only: no endpoint, release, approval or outcome claim")


if __name__ == "__main__":
    if not __debug__ or not os.environ.get("MSP_LOCAL_CONFIG") or os.environ.get("APP_ENV") != "test":
        sys.exit("Disposable harness required")
    try:
        prove(local_database_url(), json.loads(Path(os.environ["RESERVATION_CAPTURE"]).read_text()))
    except psycopg.Error as error:
        import traceback
        frames = traceback.extract_tb(error.__traceback__)
        sys.exit(f"Disposable intent SQL error {error.sqlstate} at {[f.lineno for f in frames if f.filename == __file__]}")
