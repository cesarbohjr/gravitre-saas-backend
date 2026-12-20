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

from psycopg.types.json import Jsonb
from qualify_goal_reservations import SqlRuns, inventory, plan_decision_id, scope
from msp_local_config import local_database_url


def prove(dsn, packet):
    captured = packet["inserts"]
    base = scope.ObjectivePlayClaim(**captured[0]["claim"])

    class TrustedStart(tuple):
        """Private harness capability passed separately from the insert payload."""

    @contextmanager
    def writer(item=None):
        with psycopg.connect(dsn) as db:
            if isinstance(item, TrustedStart):
                # Simulate private server context before switching to the same
                # role used by unmodified direct writers. No grants are added.
                claim, row = item
                marker = row["metadata"]["objective_execution"]
                db.execute("""INSERT INTO intent_fixture.trusted VALUES
                    (pg_current_xact_id(),%s,%s,%s,%s)""",
                    (claim.run_id, claim.actor_id, Jsonb(marker), item.authorized_mode))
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

    def publish_scope(goal, revision=base.revision):
        # Model a signed, pinned plan projection for the storage-only experiment.
        # This is not a second Goal store or an authorization source for production.
        proposals = vector(goal, revision=revision)
        steps = [{"index": c.index, "play": r["play_key"], "install": r["installation_id"],
                  "version": r["play_version"], "operating_mode": r["operating_mode"],
                  "trigger": r["trigger_type"], "decision": r["metadata"]["decision_id"]}
                 for c, r in proposals]
        with psycopg.connect(dsn) as owner:
            owner.execute("""INSERT INTO intent_fixture.current_plan VALUES
                (%s,%s,%s,%s,%s,ARRAY[%s::uuid,%s::uuid],%s)
                ON CONFLICT (org,workspace,goal) DO UPDATE SET revision=excluded.revision,
                    request_digest=excluded.request_digest,steps=excluded.steps""",
                (base.org_id, base.environment_id, goal, revision, proposals[0][0].request_digest,
                 base.actor_id, packet["second_actor"], Jsonb(steps)))

    def marked(item, mode):
        claim, row = deepcopy(item)
        row["metadata"]["objective_execution"]["mode"] = mode
        command = TrustedStart((claim, row))
        command.authorized_mode = mode
        return command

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
        with writer(item) as db:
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
        assert not setup.execute("SELECT has_schema_privilege('service_role','intent_fixture','USAGE')").fetchone()[0]
    publish_scope(old_goal)
    assert submit(marked(old[1], "single")) == "conflict"
    assert submit(old[1]) == "conflict"
    check(old_goal, None, [old[0]])
    print("pre-install unlinked bulk held, legacy and single siblings refused")

    def effects():
        with psycopg.connect(dsn) as reader:
            return reader.execute("""SELECT (SELECT count(*) FROM public.workflow_runs),
                (SELECT count(*) FROM public.domain_event_outbox),
                (SELECT count(*) FROM public.write_invoke_idempotency)""").fetchone()

    baseline = effects()

    def overlap(first, second, *, rollback=False):
        # Observe an actual PostgreSQL lock wait before releasing the winner.
        with ThreadPoolExecutor(max_workers=1) as pool, writer(first) as left, writer(second) as right:
            reserve(left, first)
            pid = right.info.backend_pid
            pending = pool.submit(attempt, right, second)
            until = time.monotonic() + 5
            while not left.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (pid,)).fetchone()[0]:
                assert not pending.done() and time.monotonic() < until, "contender did not wait for election"
                time.sleep(.01)
            assert effects() == baseline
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
                    publish_scope(goal)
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
        publish_scope(goal)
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
    publish_scope(goal)
    bulk = vector(goal)
    one = marked(bulk[1], "single")
    with writer() as legacy:
        assert attempt(legacy, one) == "conflict"  # caller-supplied marker lacks private context
    spoof = marked(bulk[1], "bulk")
    spoof[1]["metadata"]["objective_execution"]["mode"] = "single"
    assert submit(spoof) == "conflict"
    check(goal, None, [])
    # Drop a connection with an uncommitted election and Play reservation.
    with writer(one) as abandoned:
        reserve(abandoned, one)
        assert effects() == baseline
        abandoned.close()
    check(goal, None, [])
    print("untrusted marker refused, disconnect before commit released claim")
    assert submit(one) == "reserved"  # lose acknowledgement before workflow link
    assert submit(one) == "replay"
    assert submit(marked(bulk[0], "single")) == "conflict"
    # Simulate reverting to old direct inserts after the upgraded writer
    # disappeared. Keep database enforcement and the unlinked reservation.
    assert submit(bulk[0]) == "conflict"
    assert submit(vector(goal, actor=packet["second_actor"], key="legacy")[0]) == "conflict"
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
    print("disconnect before link retained exact reservation, rejected old writers, changed scope, key, digest and legacy alias")

    # New revision is an isolated storage scope. Its product authorization
    # and approval are separate prerequisites not conferred by this test.
    rev = str(uuid4())
    publish_scope(goal, revision=rev)
    assert submit(bulk[0]) == "conflict"
    assert submit(one) == "conflict"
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
    publish_scope(goal)
    bulk = vector(goal)
    invalid = marked(bulk[1], "single")
    invalid[1]["installation_id"] = str(uuid4())
    assert submit(invalid) == "conflict"
    check(goal, None, [])
    assert submit(bulk[0]) == submit(bulk[1]) == "reserved"
    check(goal, "bulk", bulk)
    assert effects() == baseline
    print("altered installation refused, later bulk admitted, no workflow, outbox or receipt delta")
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
