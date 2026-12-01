"""Real PostgreSQL transactional wake-up acceptance; isolated ephemeral database."""
import asyncio
import os
import time
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest
from app.schedulers import cache_erasure_scheduler as scheduler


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
    def sweep(*_args):
        sweeps.put_nowait(time.perf_counter())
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
