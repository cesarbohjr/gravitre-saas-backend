"""Disposable PostgreSQL contract; not a production migration or activation."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
from threading import Barrier

import pytest

from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_nexus_versioned_strategy_learning_pg import BOOTSTRAP, ORG, OTHER

pytestmark = requires_pg
FIXTURE = Path(__file__).with_name("fixtures") / "nexus_environment_scope_proof.sql"


@pytest.fixture
def database():
    seed = f"""
    INSERT INTO scope_proof.environment VALUES
      ('{ORG}','sandbox'), ('{ORG}','pilot'), ('{OTHER}','sandbox');
    """
    with pg_cluster(BOOTSTRAP, FIXTURE.read_text(), seed) as db:
        yield db


def sql_value(str_or_null):
    return "NULL" if str_or_null is None else "'" + str_or_null.replace("'", "''") + "'"


def run(db, fn, *args):
    call = ",".join(sql_value(a) for a in args)
    return db.value(f"SET ROLE service_role; SELECT scope_proof.{fn}({call});")


def apply(db, env, evidence="verified:1", polarity="positive", org=ORG,
          segment="sales:objective_review", strategy="llm:fast", consumer="model-selector", policy="v2"):
    return json.loads(run(db, "apply_preference", org, env, consumer, policy, segment, strategy, evidence, polarity))


def read(db, env, org=ORG, segment="sales:objective_review", strategy="llm:fast", consumer="model-selector", policy="v2"):
    raw = run(db, "read_preference", org, env, consumer, policy, segment, strategy)
    return json.loads(raw) if raw else None


def rollback(db, env, hid, expected="1", org=ORG, segment="sales:objective_review", strategy="llm:fast", consumer="model-selector", policy="v2"):
    return run(db, "rollback_preference", org, env, consumer, policy, segment, strategy, hid, expected)


def test_same_tenant_two_environments_keep_independent_weights_and_dedup(database):
    a = apply(database, "sandbox")
    assert read(database, "pilot") is None
    b = apply(database, "pilot", polarity="negative")
    assert a["status"] == b["status"] == "applied"
    assert a["history_id"] != b["history_id"]
    assert read(database, "sandbox") == {"version": 1, "weight": 1.05}
    assert read(database, "pilot") == {"version": 1, "weight": 0.95}
    assert apply(database, "sandbox") == {"status": "duplicate", "history_id": a["history_id"]}
    assert apply(database, "pilot", polarity="negative")["history_id"] == b["history_id"]
    assert apply(database, "sandbox", polarity="negative") == {"status": "conflict"}
    assert apply(database, "sandbox", strategy="llm:standard") == {"status": "conflict"}
    assert read(database, "sandbox", strategy="llm:standard") is None
    assert read(database, "sandbox", segment="sales") is None
    assert read(database, "sandbox", org=OTHER) is None


def test_rollback_is_exact_scope_versioned_and_does_not_release_evidence(database):
    a = apply(database, "sandbox")
    b = apply(database, "pilot", polarity="negative")
    assert rollback(database, "pilot", a["history_id"]) == "not_found"
    assert rollback(database, "sandbox", a["history_id"], org=OTHER) == "not_found"
    assert rollback(database, "sandbox", a["history_id"], segment="sales") == "not_found"
    assert rollback(database, "sandbox", a["history_id"], expected="2") == "version_conflict"
    assert rollback(database, "sandbox", a["history_id"]) == "rolled_back"
    assert rollback(database, "sandbox", a["history_id"]) == "duplicate"
    assert apply(database, "sandbox")["status"] == "duplicate"
    assert read(database, "sandbox") == {"version": 2, "weight": 1}
    assert read(database, "pilot") == {"version": 1, "weight": 0.95}
    assert rollback(database, "pilot", b["history_id"]) == "rolled_back"


@pytest.mark.parametrize("env", [None, "", " sandbox", "SANDBOX", "unknown"])
def test_environment_is_never_defaulted_or_normalized(database, env):
    for attempt in (lambda: apply(database, env), lambda: read(database, env),
                    lambda: rollback(database, env, ORG)):
        with pytest.raises(subprocess.CalledProcessError) as exc:
            attempt()
        assert "invalid exact scope" in exc.value.stderr
    assert read(database, "sandbox") is None and read(database, "pilot") is None


def test_concurrent_retry_is_exactly_once_per_environment(database):
    barrier = Barrier(8)

    def worker(i):
        barrier.wait(timeout=15)
        env = "sandbox" if i % 2 else "pilot"
        return env, apply(database, env)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, range(8)))
    for env in ("sandbox", "pilot"):
        entries = [r for name, r in results if name == env]
        assert sorted(r["status"] for r in entries) == ["applied", "duplicate", "duplicate", "duplicate"]
        assert len({r["history_id"] for r in entries}) == 1
        assert read(database, env) == {"version": 1, "weight": 1.05}


def test_only_scoped_service_functions_are_available(database):
    for role in ("anon", "authenticated", "service_role"):
        attempted = database.psql(f"SET ROLE {role}; SELECT * FROM scope_proof.preference;", check=False)
        assert attempted.returncode != 0 and "permission denied" in attempted.stderr
    for role in ("anon", "authenticated"):
        attempted = database.psql(
            f"SET ROLE {role}; SELECT scope_proof.read_preference('{ORG}','sandbox','model-selector','v2','sales','llm:fast');", check=False
        )
        assert attempted.returncode != 0 and "permission denied" in attempted.stderr

def test_consumer_and_policy_are_exact_and_replay_does_not_switch_them(database):
    a = apply(database, "sandbox")
    assert read(database, "sandbox", consumer="route-selector") is None
    assert read(database, "sandbox", policy="v3") is None
    assert apply(database, "sandbox", consumer="route-selector") == {"status": "conflict"}
    assert apply(database, "sandbox", policy="v3") == {"status": "conflict"}
    assert rollback(database, "sandbox", a["history_id"], consumer="route-selector") == "not_found"
    assert rollback(database, "sandbox", a["history_id"], policy="v3") == "not_found"
    other = apply(database, "sandbox", evidence="verified:2", policy="v3", polarity="negative")
    assert other["status"] == "applied"
    assert read(database, "sandbox", policy="v3") == {"version": 1, "weight": 0.95}
    assert read(database, "sandbox") == {"version": 1, "weight": 1.05}
    with pytest.raises(subprocess.CalledProcessError, match="non-zero exit status"):
        read(database, "sandbox", consumer="")
