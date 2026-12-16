"""Real PostgreSQL transactional wake-up acceptance; isolated ephemeral database."""
import asyncio
import os
import time
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest
from app.schedulers import cache_erasure_scheduler as scheduler

pytestmark = pytest.mark.skipif(
    not (os.environ.get("DEC011_TEST_POSTGRES_DSN") and os.environ.get("DEC011_TEST_REDIS_URL")),
    reason="requires explicitly configured disposable PostgreSQL and Redis",
)


@pytest.mark.asyncio
async def test_real_commit_wakes_scheduler_and_rollback_does_not(monkeypatch):
    dsn = os.environ["DEC011_TEST_POSTGRES_DSN"]
    admin = await asyncpg.connect(dsn)
    table = "dec011_hint_" + uuid4().hex
    await admin.execute(f'CREATE TABLE "{table}" (id integer PRIMARY KEY)')
    # A permanent trigger function in this disposable database models the
    # migration's post-commit NOTIFY behavior, including rollback suppression.
    function = "dec011_emit_" + uuid4().hex
    await admin.execute(f'''CREATE FUNCTION {function}() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN PERFORM pg_notify('memory_cache_erasure_committed', ''); RETURN NEW; END $$''')
    await admin.execute(f'CREATE TRIGGER erasure_hint AFTER INSERT ON "{table}" '
                        f'FOR EACH ROW EXECUTE FUNCTION {function}()')
    sweeps = asyncio.Queue()
    loop = asyncio.get_running_loop()
    def sweep(*_args):
        loop.call_soon_threadsafe(sweeps.put_nowait, time.perf_counter())
        return {"next_cursor": 0, "local_removed": 0, "redis_removed": 0}
    monkeypatch.setattr(scheduler, "get_supabase_client", lambda _: object())
    monkeypatch.setattr(scheduler, "sweep_cache_erasure_page", sweep)
    monkeypatch.setattr(scheduler, "reconcile_cache_erasure_page",
                        lambda *_: {"next_cursor": 0, "scan_cursor": 0})
    task = asyncio.create_task(scheduler._loop(SimpleNamespace(database_url=dsn)))
    try:
        await asyncio.wait_for(sweeps.get(), 5)  # initial durable replay
        await asyncio.sleep(.05)
        async with admin.transaction():
            await admin.execute(f'INSERT INTO "{table}" VALUES (1)')
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(sweeps.get(), .15)  # no precommit wake
        commit_at = time.perf_counter()
        woke_at = await asyncio.wait_for(sweeps.get(), 5)
        elapsed_ms = (woke_at - commit_at) * 1000
        assert elapsed_ms < 1000, f'postcommit_wakeup_ms={elapsed_ms:.1f}'
        transaction = admin.transaction()
        await transaction.start()
        await admin.execute(f'INSERT INTO "{table}" VALUES (3)')
        await transaction.rollback()
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(sweeps.get(), .25)
        print(f'DEC011_REAL_POSTCOMMIT_WAKEUP_MS={elapsed_ms:.3f}')
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await admin.execute(f'DROP TABLE IF EXISTS "{table}"')
        await admin.execute(f'DROP FUNCTION IF EXISTS {function}()')
        await admin.close()


@pytest.mark.asyncio
async def test_committed_hint_removes_real_redis_payload_and_preserves_other_tenant(monkeypatch):
    """End-to-end scheduler -> actual erasure service -> Redis DEL."""
    import redis
    from uuid import UUID
    from app.services.cache_service import tier0_generation_prefix
    from app.services import cache_erasure_service

    dsn = os.environ["DEC011_TEST_POSTGRES_DSN"]
    url = os.environ["DEC011_TEST_REDIS_URL"]
    admin = await asyncpg.connect(dsn)
    shared = redis.Redis.from_url(url, decode_responses=True)
    table = "dec011_live_" + uuid4().hex
    function = "dec011_live_emit_" + uuid4().hex
    org, other = str(UUID(int=101)), str(UUID(int=102))
    prefix = tier0_generation_prefix(org, "initial-v1")
    other_prefix = tier0_generation_prefix(other, "initial-v1")
    victim, control = prefix + "late-payload", other_prefix + "control-payload"
    await admin.execute(f'CREATE TABLE "{table}" (id integer PRIMARY KEY)')
    await admin.execute(f'''CREATE FUNCTION {function}() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN PERFORM pg_notify('memory_cache_erasure_committed', ''); RETURN NEW; END $$''')
    await admin.execute(f'CREATE TRIGGER erasure_hint AFTER INSERT ON "{table}" '
                        f'FOR EACH ROW EXECUTE FUNCTION {function}()')
    class Ledger:
        def rpc(self, name, args):
            assert name == "list_memory_cache_erasure_obligations"
            class Result:
                def execute(self):
                    return SimpleNamespace(data=[{"id": 1, "org_id": org,
                        "retired_generation": "initial-v1"}] if args["p_after"] == 0 else [])
            return Result()
    monkeypatch.setattr(scheduler, "get_supabase_client", lambda _: Ledger())
    # Seed *after* the initial sweep to simulate a late unindexed write.
    settings = SimpleNamespace(database_url=dsn, redis_url=url)
    task = asyncio.create_task(scheduler._loop(settings))
    try:
        await asyncio.sleep(.4)
        shared.set(victim, "synthetic-retired-payload", ex=120)
        shared.set(control, "synthetic-other-tenant", ex=120)
        assert shared.exists(victim) and shared.exists(control)
        async with admin.transaction():
            await admin.execute(f'INSERT INTO "{table}" VALUES (1)')
            assert shared.exists(victim), "precommit notification deleted payload"
        committed = time.perf_counter()
        while shared.exists(victim) and time.perf_counter() - committed < 5:
            await asyncio.sleep(.01)
        latency_ms = (time.perf_counter() - committed) * 1000
        assert not shared.exists(victim), f"redis_erasure_timeout_ms={latency_ms:.1f}"
        assert shared.get(control) == "synthetic-other-tenant"
        assert latency_ms < 1000, f"redis_erasure_latency_ms={latency_ms:.1f}"
        print(f"DEC011_REAL_REDIS_ERASURE_MS={latency_ms:.3f}")
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        shared.delete(victim, control)
        shared.close()
        await admin.execute(f'DROP TABLE IF EXISTS "{table}"')
        await admin.execute(f'DROP FUNCTION IF EXISTS {function}()')
        await admin.close()


@pytest.mark.asyncio
async def test_lost_hint_periodic_replay_and_restart_recover_retired_redis(monkeypatch):
    """Real Redis erasure after a missed notification, then after a scheduler restart."""
    import redis
    from uuid import UUID
    from app.services.cache_service import tier0_generation_prefix

    url = os.environ["DEC011_TEST_REDIS_URL"]
    shared = redis.Redis.from_url(url, decode_responses=True)
    org, other = str(UUID(int=201)), str(UUID(int=202))
    prefix = tier0_generation_prefix(org, "initial-v1")
    other_prefix = tier0_generation_prefix(other, "initial-v1")
    victim = prefix + "missed-notification"
    restart_victim = prefix + "restart-recovery"
    control = other_prefix + "untouched"
    class Ledger:
        def rpc(self, name, args):
            assert name == "list_memory_cache_erasure_obligations"
            class Result:
                def execute(self):
                    return SimpleNamespace(data=[{"id": 1, "org_id": org,
                        "retired_generation": "initial-v1"}] if args["p_after"] == 0 else [])
            return Result()
    monkeypatch.setattr(scheduler, "get_supabase_client", lambda _: Ledger())
    settings = SimpleNamespace(database_url="", redis_url=url)
    # Preserve the 30-second production interval. Accelerate only the wait
    # inside this deterministic test, and assert that the fallback requested 30.
    actual_wait_for = asyncio.wait_for
    delays = []
    async def accelerated_wait_for(awaitable, timeout):
        if timeout == 30:
            delays.append(timeout)
            return await actual_wait_for(awaitable, .1)
        return await actual_wait_for(awaitable, timeout)
    monkeypatch.setattr(scheduler.asyncio, "wait_for", accelerated_wait_for)
    shared.set(control, "other-tenant", ex=120)
    task = asyncio.create_task(scheduler._loop(settings))
    try:
        await asyncio.sleep(.05)
        shared.set(victim, "retired", ex=120)
        assert shared.exists(victim)
        for _ in range(100):
            if not shared.exists(victim): break
            await asyncio.sleep(.02)
        assert not shared.exists(victim), "missed hint not recovered by replay"
        assert 30 in delays, "scheduler did not retain 30-second fallback"
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        shared.set(restart_victim, "retired-after-stop", ex=120)
        assert shared.exists(restart_victim)
        task = asyncio.create_task(scheduler._loop(settings))
        for _ in range(100):
            if not shared.exists(restart_victim): break
            await asyncio.sleep(.02)
        assert not shared.exists(restart_victim), "startup replay failed"
        assert shared.get(control) == "other-tenant"
        print("DEC011_MISSED_HINT_AND_RESTART_REPLAY=passed")
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        shared.delete(victim, restart_victim, control)
        shared.close()


@pytest.mark.asyncio
async def test_real_listener_reconnect_and_missed_hint_replay(monkeypatch):
    """Terminate the actual LISTEN connection and prove a fresh notification wakes it."""
    dsn = os.environ["DEC011_TEST_POSTGRES_DSN"]
    admin = await asyncpg.connect(dsn)
    real_connect = asyncpg.connect
    connections = []
    sweeps = asyncio.Queue()
    loop = asyncio.get_running_loop()
    async def tracked_connect(*args, **kwargs):
        conn = await real_connect(*args, **kwargs)
        connections.append(conn)
        return conn
    def sweep(*_args):
        loop.call_soon_threadsafe(sweeps.put_nowait, time.perf_counter())
        return {"next_cursor": 0, "local_removed": 0, "redis_removed": 0}
    monkeypatch.setattr(asyncpg, "connect", tracked_connect)
    monkeypatch.setattr(scheduler, "get_supabase_client", lambda _: object())
    monkeypatch.setattr(scheduler, "sweep_cache_erasure_page", sweep)
    monkeypatch.setattr(scheduler, "reconcile_cache_erasure_page",
                        lambda *_: {"next_cursor": 0, "scan_cursor": 0})
    task = asyncio.create_task(scheduler._loop(SimpleNamespace(database_url=dsn)))
    try:
        await asyncio.wait_for(sweeps.get(), 5)
        assert len(connections) == 1
        old = connections[0]
        await admin.execute("SELECT pg_terminate_backend($1)", old.get_server_pid())
        await asyncio.wait_for(sweeps.get(), 5)
        assert old.is_closed()
        assert len(connections) >= 2
        assert not connections[-1].is_closed()
        # Exclude a queued recovery sweep from satisfying the next assertion.
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(sweeps.get(), .2)
        started = time.perf_counter()
        await admin.execute("SELECT pg_notify($1, '')", scheduler.CHANNEL)
        woke = await asyncio.wait_for(sweeps.get(), 2)
        assert 0 <= woke - started < 1
        print(f"DEC011_RECONNECTED_WAKEUP_MS={(woke-started)*1000:.3f}")
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await admin.close()


@pytest.mark.asyncio
async def test_migration_backed_ledger_commit_rollback_and_restart(monkeypatch):
    """Actual migration trigger + service-role SQL RPC + real Redis.
    
    The Python RPC adapter replaces only PostgREST HTTP transport, not SQL
    results. This is a disposable CI database, never a deployed migration.
    """
    import psycopg
    import redis
    from pathlib import Path
    from psycopg.rows import dict_row
    from uuid import UUID
    from app.services.cache_service import tier0_generation_prefix

    dsn = os.environ["DEC011_TEST_POSTGRES_DSN"]
    url = os.environ["DEC011_TEST_REDIS_URL"]
    admin = await asyncpg.connect(dsn)
    shared = redis.Redis.from_url(url, decode_responses=True)
    org, other = UUID(int=301), UUID(int=302)
    victim = tier0_generation_prefix(str(org), "initial-v1") + "ledger-victim"
    late = tier0_generation_prefix(str(org), "initial-v1") + "ledger-late"
    control = tier0_generation_prefix(str(other), "initial-v1") + "ledger-control"
    migrations = Path(__file__).resolve().parents[3] / "supabase" / "migrations"
    task = None
    reads = asyncio.Queue()
    loop = asyncio.get_running_loop()
    try:
        assert await admin.fetchval("SELECT current_database()") == "dec011"
        # Minimal agent_memories schema required by the real migration; no
        # copied retirement, obligation or notification SQL.
        for role in ("anon", "authenticated"):
            await admin.execute(f"CREATE ROLE {role} NOLOGIN NOBYPASSRLS")
        # Supabase service_role bypasses RLS; a SELECT grant alone cannot
        # expose rows through the SECURITY INVOKER ledger RPC.
        await admin.execute("CREATE ROLE service_role NOLOGIN BYPASSRLS")
        assert await admin.fetchval("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'service_role'")
        assert not await admin.fetchval("SELECT bool_or(rolbypassrls) FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")
        await admin.execute("CREATE TABLE public.agent_memories (id uuid PRIMARY KEY, org_id uuid NOT NULL, content text NOT NULL, usage_count integer DEFAULT 0)")
        for filename in (
            "20261130180000_dec011_memory_generation.sql",
            "20261130190000_dec011_cache_erasure.sql",
            "20261201010000_dec011_erasure_commit_hint.sql",
        ):
            await admin.execute((migrations / filename).read_text())
        class SQLLedger:
            def rpc(self, name, args):
                assert name == "list_memory_cache_erasure_obligations"
                class Result:
                    def execute(self):
                        with psycopg.connect(dsn, row_factory=dict_row) as conn:
                            conn.execute("SET LOCAL ROLE service_role")
                            rows = conn.execute(
                                "SELECT id, org_id::text AS org_id, retired_generation FROM public.list_memory_cache_erasure_obligations(%s, %s)",
                                (args["p_after"], args["p_limit"]),
                            ).fetchall()
                        loop.call_soon_threadsafe(reads.put_nowait, len(rows))
                        return SimpleNamespace(data=rows)
                return Result()
        monkeypatch.setattr(scheduler, "get_supabase_client", lambda _: SQLLedger())
        settings = SimpleNamespace(database_url=dsn, redis_url=url)
        task = asyncio.create_task(scheduler._loop(settings))
        assert await asyncio.wait_for(reads.get(), 5) == 0
        assert await asyncio.wait_for(reads.get(), 5) == 0
        shared.set(victim, "retired", ex=120)
        shared.set(control, "other-tenant", ex=120)
        tx = admin.transaction()
        await tx.start()
        await admin.execute("INSERT INTO public.agent_memories VALUES ($1,$2,'rollback',0)", uuid4(), org)
        await tx.rollback()
        assert await admin.fetchval("SELECT count(*) FROM public.memory_cache_erasure_obligations") == 0
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(reads.get(), .2)
        assert shared.get(victim) == "retired"
        async with admin.transaction():
            await admin.execute("INSERT INTO public.agent_memories VALUES ($1,$2,'committed',0)", uuid4(), org)
            assert shared.exists(victim)
        committed = time.perf_counter()
        # Verify the committed obligation is visible to the actual RPC role,
        # independently of the scheduler, before attributing any failure to Redis.
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE service_role")
            visible = await admin.fetch("SELECT * FROM public.list_memory_cache_erasure_obligations(0, 100)")
            assert [(row["org_id"], row["retired_generation"]) for row in visible] == [(org, "initial-v1")]
            assert await admin.fetchval("SELECT count(*) FROM public.list_memory_cache_erasure_obligations($1, 100)", visible[0]["id"]) == 0
        for role in ("anon", "authenticated"):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with admin.transaction():
                    await admin.execute(f"SET LOCAL ROLE {role}")
                    await admin.fetch("SELECT * FROM public.list_memory_cache_erasure_obligations(0, 100)")
        while shared.exists(victim) and time.perf_counter() - committed < 5:
            await asyncio.sleep(.01)
        latency = (time.perf_counter() - committed) * 1000
        assert not shared.exists(victim)
        assert latency < 1000
        assert await admin.fetchval("SELECT count(*) FROM public.memory_cache_erasure_obligations WHERE org_id=$1 AND retired_generation='initial-v1'", org) == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        task = None
        shared.set(late, "late-after-stop", ex=120)
        task = asyncio.create_task(scheduler._loop(settings))
        deadline = time.perf_counter() + 5
        while shared.exists(late) and time.perf_counter() < deadline:
            await asyncio.sleep(.01)
        assert not shared.exists(late)
        assert shared.get(control) == "other-tenant"
        assert await admin.fetchval("SELECT count(*) FROM public.memory_cache_erasure_obligations") == 1
        print(f"DEC011_ACTUAL_SQL_LEDGER_ERASURE_MS={latency:.3f}")
        print("DEC011_ACTUAL_SQL_LEDGER_ROLLBACK_RESTART_ISOLATION=passed")
    finally:
        if task is not None:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        shared.delete(victim, late, control)
        shared.close()
        await admin.close()
