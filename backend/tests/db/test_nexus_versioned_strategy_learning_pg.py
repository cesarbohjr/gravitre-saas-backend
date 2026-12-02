"""Real PostgreSQL acceptance for Nexus transactional strategy learning."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json

import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
ORG = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
BOOTSTRAP = f"""
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE TABLE public.organizations(id uuid PRIMARY KEY);
INSERT INTO public.organizations VALUES ('{ORG}'), ('{OTHER}');
"""
MIGRATION = MIGRATIONS / "20261202091000_nexus_versioned_strategy_learning.sql"
LEDGER = MIGRATIONS / "20260703120000_intelligence_learning_signals.sql"


@pytest.fixture
def pg():
    with pg_cluster(BOOTSTRAP, LEDGER.read_text(), MIGRATION.read_text()) as server:
        yield server


def apply(pg, source, org=ORG, strategy="route-a", polarity="positive"):
    return json.loads(pg.value(
        f"SET ROLE service_role; SELECT public.nexus_apply_verified_strategy("
        f"'{org}', 'sales', '{strategy}', '{source}', '{polarity}');"
    ))


def rollback(pg, history, version, org=ORG):
    return json.loads(pg.value(
        f"SET ROLE service_role; SELECT public.nexus_rollback_verified_strategy("
        f"'{org}', '{history}', {version}, 'acceptance rollback');"
    ))


def state(pg, org=ORG):
    return json.loads(pg.value(
        f"SELECT jsonb_build_object('version',version,'weight',weight) "
        f"FROM public.nexus_strategy_learning_state WHERE org_id='{org}' AND strategy_key='route-a';"
    ))


def concurrent_apply(pg, sources):
    barrier = Barrier(len(sources))
    def worker(source):
        barrier.wait(timeout=15)
        return apply(pg, source)
    with ThreadPoolExecutor(max_workers=len(sources)) as executor:
        return list(executor.map(worker, sources))


def test_concurrent_replay_updates_exactly_once(pg):
    results = concurrent_apply(pg, ["play:same"] * 8)
    assert sum(r["status"] == "applied" for r in results) == 1
    assert sum(r["status"] == "duplicate" for r in results) == 7
    assert state(pg) == {"version": 1, "weight": 1.05}
    assert pg.value("SELECT count(*) FROM public.strategy_performance_records;") == "1"
    assert pg.value("SELECT count(*) FROM public.nexus_strategy_learning_history;") == "1"
    assert apply(pg, "play:same", strategy="route-other")["status"] == "duplicate"
    assert pg.value("SELECT count(*) FROM public.nexus_strategy_learning_state;") == "1"


def test_independent_concurrent_evidence_increments_versions(pg):
    results = concurrent_apply(pg, [f"play:{i}" for i in range(8)])
    assert sorted(r["version"] for r in results) == list(range(1, 9))
    assert state(pg) == {"version": 8, "weight": 1.4}
    assert pg.value("SELECT count(*) FROM public.strategy_performance_records;") == "8"
    assert apply(pg, "play:0", org=OTHER)["status"] == "applied"
    assert state(pg, OTHER) == {"version": 1, "weight": 1.05}


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_unprivileged_roles_cannot_mutate_or_call_rpc(pg, role):
    first = apply(pg, "play:first")
    statements = [
        f"SELECT public.nexus_apply_verified_strategy('{ORG}','sales','route-a','forged','positive')",
        f"SELECT public.nexus_rollback_verified_strategy('{ORG}','{first['history_id']}',1,'forged')",
        "UPDATE public.nexus_strategy_learning_state SET weight=2",
        "DELETE FROM public.nexus_strategy_learning_history",
    ]
    for sql in statements:
        result = pg.psql(f"SET ROLE {role}; {sql};", check=False)
        assert result.returncode != 0
        assert "permission denied" in result.stderr.lower()
    assert state(pg) == {"version": 1, "weight": 1.05}


def test_rollback_is_tenant_scoped_version_checked_and_replay_safe(pg):
    first = apply(pg, "play:first")
    second = apply(pg, "play:second")
    hid = second["history_id"]
    assert rollback(pg, hid, 2, org=OTHER)["status"] == "not_found"
    assert rollback(pg, hid, 1)["status"] == "version_conflict"
    assert rollback(pg, first["history_id"], 2)["status"] == "version_conflict"
    assert state(pg) == {"version": 2, "weight": 1.1}
    result = rollback(pg, hid, 2)
    assert result == {"status": "rolled_back", "version": 3, "weight": 1.05}
    assert state(pg) == {"version": 3, "weight": 1.05}
    assert rollback(pg, hid, 3)["status"] == "duplicate"
    assert apply(pg, "play:second")["status"] == "duplicate"
    assert pg.value(f"SELECT outcome_polarity FROM public.strategy_performance_records WHERE id='{hid}';") == "neutral"
    assert pg.value(f"SELECT count(*) FROM public.nexus_strategy_learning_history WHERE reverses='{hid}';") == "1"
    assert state(pg) == {"version": 3, "weight": 1.05}


def test_failed_transaction_leaves_no_learning_state(pg):
    pg.psql("ALTER TABLE public.strategy_performance_records ADD CHECK (outcome_polarity <> 'win');")
    with pytest.raises(Exception):
        apply(pg, "play:failed")
    for table in ("nexus_strategy_learning_state", "nexus_strategy_learning_history", "strategy_performance_records"):
        assert pg.value(f"SELECT count(*) FROM public.{table};") == "0"
