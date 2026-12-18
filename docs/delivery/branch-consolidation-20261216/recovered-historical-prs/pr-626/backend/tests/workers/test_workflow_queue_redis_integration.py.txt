"""Workflow queue Redis integration (crash recovery, poison bounds, duplicate delivery)."""
from __future__ import annotations

import json
import os
import uuid

import pytest

pytest.importorskip("redis")

from app.workers import workflow_queue as wq

REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/15")
requires_redis = pytest.mark.skipif(
    os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1" and not os.environ.get("REDIS_URL"),
    reason="GRAVITRE_REQUIRE_REDIS without REDIS_URL",
)


def _job(run_id: str | None = None, *, attempt: int = 0) -> str:
    rid = run_id or str(uuid.uuid4())
    return json.dumps(
        {
            "run_id": rid,
            "org_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            "workflow_id": "wf-1",
            "delivery_attempt": attempt,
        }
    )


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    settings = type(
        "S",
        (),
        {
            "redis_url": REDIS_URL,
            "workflow_queue_fail_closed": True,
            "write_invoke_idempotency_enabled": True,
            "workflow_queue_max_delivery_attempts": 3,
        },
    )()
    monkeypatch.setattr(wq, "get_settings", lambda: settings)
    monkeypatch.setattr(wq, "is_queue_available", lambda: True)


@pytest.fixture(autouse=True)
async def _flush_redis():
    from redis.asyncio import from_url

    client = from_url(REDIS_URL, decode_responses=True)
    await client.delete(wq.WORKFLOW_RUN_QUEUE, wq.WORKFLOW_RUN_PROCESSING, wq.WORKFLOW_RUN_DEAD, wq.WORKFLOW_RUN_CLAIMS, wq.WORKFLOW_RUN_LEASES, wq.WORKFLOW_RUN_OWNERS)
    await client.aclose()
    yield


@pytest.mark.asyncio
@requires_redis
async def test_enqueue_dequeue_ack_removes_processing():
    raw = _job()
    await wq.enqueue_workflow_run(raw)
    dequeued = await wq.dequeue_workflow_run(timeout_seconds=1)
    assert wq._unpack_receipt(dequeued)[1] == raw
    from redis.asyncio import from_url

    client = from_url(REDIS_URL, decode_responses=True)
    assert await client.hlen(wq.WORKFLOW_RUN_CLAIMS) == 1
    await wq.acknowledge_workflow_run(dequeued)
    assert await client.hlen(wq.WORKFLOW_RUN_CLAIMS) == 0
    await client.aclose()


@pytest.mark.asyncio
@requires_redis
async def test_worker_death_leaves_processing_until_requeue():
    raw = _job()
    await wq.enqueue_workflow_run(raw)
    dequeued = await wq.dequeue_workflow_run(timeout_seconds=1)
    assert wq._unpack_receipt(dequeued)[1] == raw
    await wq.requeue_workflow_run(dequeued)
    from redis.asyncio import from_url

    client = from_url(REDIS_URL, decode_responses=True)
    assert await client.hlen(wq.WORKFLOW_RUN_CLAIMS) == 0
    assert await client.llen(wq.WORKFLOW_RUN_QUEUE) == 1
    await client.aclose()


@pytest.mark.asyncio
@requires_redis
async def test_duplicate_enqueue_delivers_twice():
    run_id = str(uuid.uuid4())
    raw = _job(run_id)
    await wq.enqueue_workflow_run(raw)
    await wq.enqueue_workflow_run(raw)
    first = await wq.dequeue_workflow_run(timeout_seconds=1)
    assert await wq.dequeue_workflow_run(timeout_seconds=0) is None
    await wq.acknowledge_workflow_run(first)
    second = await wq.dequeue_workflow_run(timeout_seconds=1)
    assert wq._unpack_receipt(first)[1] == raw
    assert wq._unpack_receipt(second)[1] == raw
    assert first != second


@pytest.mark.asyncio
@requires_redis
async def test_poison_job_moves_to_dead_after_max_attempts():
    raw = _job(attempt=2)
    from redis.asyncio import from_url

    client = from_url(REDIS_URL, decode_responses=True)
    await wq.enqueue_workflow_run(raw)
    receipt = await wq.dequeue_workflow_run(timeout_seconds=1)
    await wq.requeue_workflow_run(receipt)
    assert await client.llen(wq.WORKFLOW_RUN_DEAD) == 1
    assert await client.llen(wq.WORKFLOW_RUN_QUEUE) == 0
    dead_raw = await client.lindex(wq.WORKFLOW_RUN_DEAD, 0)
    payload = json.loads(dead_raw)
    assert payload["delivery_attempt"] == 3
    await client.aclose()


@pytest.mark.asyncio
@requires_redis
async def test_lost_ack_can_requeue_without_duplicating_main_queue():
    raw = _job()
    await wq.enqueue_workflow_run(raw)
    dequeued = await wq.dequeue_workflow_run(timeout_seconds=1)
    assert wq._unpack_receipt(dequeued)[1] == raw
    await wq.requeue_workflow_run(dequeued)
    again = await wq.dequeue_workflow_run(timeout_seconds=1)
    assert again is not None
    payload = json.loads(wq._unpack_receipt(again)[1])
    assert payload["delivery_attempt"] == 1


@pytest.mark.asyncio
async def test_expired_claim_recovered_and_stale_ack_cannot_remove_new_owner():
    import time
    from redis.asyncio import from_url
    raw = _job()
    await wq.enqueue_workflow_run(raw)
    abandoned = await wq.dequeue_workflow_run(timeout_seconds=1)
    old_token, _ = wq._unpack_receipt(abandoned)
    async with from_url(REDIS_URL, decode_responses=True) as client:
        await client.zadd(wq.WORKFLOW_RUN_LEASES, {old_token: time.time() - 1})
    recovered = await wq.dequeue_workflow_run(timeout_seconds=1)
    new_token, payload = wq._unpack_receipt(recovered)
    assert old_token != new_token
    assert json.loads(payload)["delivery_attempt"] == 1
    await wq.acknowledge_workflow_run(abandoned)
    await wq.requeue_workflow_run(abandoned)
    async with from_url(REDIS_URL, decode_responses=True) as client:
        assert await client.hget(wq.WORKFLOW_RUN_CLAIMS, new_token) == payload
        assert await client.llen(wq.WORKFLOW_RUN_QUEUE) == 0


@pytest.mark.asyncio
async def test_live_claim_renewal_and_competing_consumers():
    import asyncio
    from redis.asyncio import from_url
    await wq.enqueue_workflow_run(_job())
    claims = await asyncio.gather(*(wq.dequeue_workflow_run(timeout_seconds=0) for _ in range(8)))
    owners = [claim for claim in claims if claim is not None]
    assert len(owners) == 1
    assert await wq.renew_workflow_run_claim(owners[0])
    assert await wq.dequeue_workflow_run(timeout_seconds=0) is None


@pytest.mark.asyncio
async def test_actual_process_death_recovers_durable_claim():
    import asyncio
    import subprocess
    import sys
    import time
    from redis.asyncio import from_url
    await wq.enqueue_workflow_run(_job())
    code = f"""
import asyncio, time
from types import SimpleNamespace
from app.workers import workflow_queue as wq
wq.get_settings = lambda: SimpleNamespace(redis_url={REDIS_URL!r}, workflow_queue_fail_closed=True)
wq.is_queue_available = lambda: True
receipt = asyncio.run(wq.dequeue_workflow_run(1))
print(receipt, flush=True)
time.sleep(60)
"""
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        receipt = await asyncio.wait_for(asyncio.to_thread(child.stdout.readline), timeout=10)
        assert receipt.strip()
        child.kill()
        await asyncio.to_thread(child.wait)
        token, _ = wq._unpack_receipt(receipt)
        async with from_url(REDIS_URL, decode_responses=True) as client:
            assert await client.hlen(wq.WORKFLOW_RUN_CLAIMS) == 1
            await client.zadd(wq.WORKFLOW_RUN_LEASES, {token: time.time() - 1})
        recovered = await wq.dequeue_workflow_run(1)
        assert recovered is not None
        assert wq.parse_workflow_run_job(recovered).delivery_attempt == 1
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


@pytest.mark.asyncio
async def test_lease_loss_fences_new_provider_writes():
    import asyncio
    import time
    from redis.asyncio import from_url
    await wq.enqueue_workflow_run(_job())
    receipt = await wq.dequeue_workflow_run(1)
    token, _ = wq._unpack_receipt(receipt)
    with wq.workflow_run_claim(receipt):
        await asyncio.to_thread(wq.assert_current_workflow_claim_live)
        async with from_url(REDIS_URL, decode_responses=True) as client:
            await client.zadd(wq.WORKFLOW_RUN_LEASES, {token: time.time() - 1})
        with pytest.raises(RuntimeError, match="write refused"):
            await asyncio.to_thread(wq.assert_current_workflow_claim_live)


def _dec011_replica(pipe, url, sock, port, erasure=False):
    """Independent process using actual cache and lifecycle, SQL-only fixture adapter."""
    import asyncio
    import psycopg
    from types import SimpleNamespace
    from unittest.mock import patch
    from psycopg.rows import dict_row
    from app.services import cache_service, tier0_cache, memory_lifecycle_service, agent_memory_service

    settings = SimpleNamespace(redis_url=url, memory_source_lineage_enabled=False)
    cache = cache_service.CacheService(settings)

    class Query:
        def __init__(self, table):
            self.table = table
            self.filters = {}
            self.payload = None
            self.deleting = False

        def select(self, *_):
            return self

        def eq(self, key, value):
            assert key in {"id", "org_id", "agent_id"}
            self.filters[key] = value
            return self

        def limit(self, *_):
            return self

        def update(self, payload):
            self.payload = payload
            return self

        def delete(self):
            self.deleting = True
            return self

        def execute(self):
            if self.table == "agents":
                assert erasure and set(self.filters) == {"id", "org_id"} and not self.deleting
                with psycopg.connect(host=sock, port=port, user="postgres", dbname="postgres", row_factory=dict_row) as conn:
                    return SimpleNamespace(data=conn.execute(
                        "SELECT * FROM agents WHERE id=%s AND org_id=%s",
                        (self.filters["id"], self.filters["org_id"])).fetchall())
            if erasure and "agent_id" in self.filters:
                assert set(self.filters) == {"id", "org_id", "agent_id"}
                args = (self.filters["id"], self.filters["org_id"], self.filters["agent_id"])
                with psycopg.connect(host=sock, port=port, user="postgres", dbname="postgres", row_factory=dict_row) as conn:
                    statement = ("DELETE FROM agent_memories WHERE id=%s AND org_id=%s AND agent_id=%s RETURNING *"
                                 if self.deleting else "SELECT * FROM agent_memories WHERE id=%s AND org_id=%s AND agent_id=%s")
                    return SimpleNamespace(data=conn.execute(statement, args).fetchall())
            assert not self.deleting and set(self.filters) == {"id", "org_id"}
            args = (self.filters["id"], self.filters["org_id"])
            with psycopg.connect(host=sock, port=port, user="postgres",
                                 dbname="postgres", row_factory=dict_row) as conn:
                if self.payload is None:
                    rows = conn.execute(
                        "SELECT id,org_id,is_active FROM agent_memories WHERE id=%s AND org_id=%s", args
                    ).fetchall()
                else:
                    assert set(self.payload) == {"is_active", "is_current", "valid_until", "updated_at"}
                    rows = conn.execute(
                        "UPDATE agent_memories SET is_active=%s,is_current=%s,valid_until=%s,updated_at=%s "
                        "WHERE id=%s AND org_id=%s RETURNING id,org_id,is_active",
                        (self.payload["is_active"], self.payload["is_current"],
                         self.payload["valid_until"], self.payload["updated_at"], *args),
                    ).fetchall()
            return SimpleNamespace(data=rows)

    class DB:
        def rpc(self, name, params):
            assert name in {"read_memory_cache_generation", "list_memory_cache_erasure_obligations"}
            class RPC:
                def execute(self):
                    with psycopg.connect(host=sock, port=port, user="postgres", dbname="postgres") as conn:
                        if name == "list_memory_cache_erasure_obligations":
                            with conn.cursor(row_factory=dict_row) as cur:
                                cur.execute("SELECT id,org_id::text,retired_generation FROM public.list_memory_cache_erasure_obligations(%s,%s)", (params["p_after"], params["p_limit"]))
                                value = cur.fetchall()
                        else:
                            value = conn.execute("SELECT public.read_memory_cache_generation(%s)", (params["p_org_id"],)).fetchone()[0]
                    return SimpleNamespace(data=value)
            return RPC()

        def table(self, name):
            assert name in ({"agent_memories", "agents"} if erasure else {"agent_memories"})
            return Query(name)

    captured = {}
    scheduler_task = None
    scheduler_metrics = []
    async def run(op, org):
        nonlocal scheduler_task
        if op == "scheduler_start":
            from app.schedulers import cache_erasure_scheduler as scheduler
            import time
            import os
            from app.services.cache_erasure_service import sweep_cache_erasure_page as original_sweep
            from app.services.cache_erasure_service import reconcile_cache_erasure_page as original_reconcile
            def instrument(kind, fn):
                def call(*args):
                    started = time.perf_counter()
                    cpu = time.thread_time()
                    try:
                        result = fn(*args)
                        scheduler_metrics.append({"kind": kind, "elapsed_ms": (time.perf_counter()-started)*1000,
                            "thread_cpu_ms": (time.thread_time()-cpu)*1000, "receipt": result})
                        return result
                    except Exception as exc:
                        scheduler_metrics.append({"kind": kind, "error": type(exc).__name__})
                        raise
                return call
            scheduler.get_supabase_client = lambda _: DB()
            scheduler.get_settings = lambda: settings
            scheduler.sweep_cache_erasure_page = instrument("indexed", original_sweep)
            scheduler.reconcile_cache_erasure_page = instrument("reconciliation", original_reconcile)
            assert scheduler_task is None
            scheduler_metrics.clear()
            scheduler_task = scheduler.start_cache_erasure_scheduler()
            return os.getpid()
        if op == "scheduler_metrics":
            assert scheduler_task is not None and not scheduler_task.done()
            return list(scheduler_metrics)
        if op == "scheduler_stop":
            from app.schedulers.cache_erasure_scheduler import stop_cache_erasure_scheduler
            await stop_cache_erasure_scheduler(scheduler_task)
            scheduler_task = None
            return True
        if op == "scheduler_local_seed":
            import time
            key = cache_service.tier0_generation_prefix(org, "initial-v1") + "scheduler-local"
            with cache_service._MEMORY_LOCK:
                cache_service._MEMORY[key] = (time.time()+600, "DEC011-ERASURE-CANARY-" + org)
            return True

        query = "Explain the synthetic support policy"
        marker = ("DEC011-ERASURE-CANARY-" + org) if erasure else "synthetic-old-policy"
        if op == "reconcile":
            from app.services.cache_erasure_service import reconcile_cache_erasure_page
            after = cursor = removed = scanned = steps = 0
            for _ in range(2000):
                result = reconcile_cache_erasure_page(DB(), settings, after, cursor)
                after, cursor = result["next_cursor"], result["scan_cursor"]
                removed += result["redis_removed"]
                scanned += result["scanned_keys"]
                steps += 1
                if after == 0 and cursor == 0:
                    return {"redis_removed": removed, "scanned_keys": scanned, "steps": steps}
            raise AssertionError("Reconciliation did not converge")
        if op == "sweep_cycle":
            from app.services.cache_erasure_service import sweep_cache_erasure_page
            totals = {"pages": 0, "obligations": 0, "redis_removed": 0,
                      "scanned_keys": 0, "local_removed": 0}
            cursor = 0
            for _ in range(20):
                receipt = sweep_cache_erasure_page(DB(), settings, cursor)
                totals["pages"] += 1
                for key in ("obligations", "redis_removed", "scanned_keys", "local_removed"):
                    totals[key] += receipt[key]
                cursor = receipt["next_cursor"]
                if cursor == 0:
                    return totals
            raise AssertionError("Erasure sweep did not converge within bounded pages")
        if op == "sweep":
            from app.services.cache_erasure_service import sweep_cache_erasure_page
            import redis
            try:
                return sweep_cache_erasure_page(DB(), settings)
            except redis.RedisError:
                return "retry"
        if op == "local_count":
            return sum(marker in value[1] for value in cache_service._MEMORY.values())
        if op == "seed_local":
            assert erasure
            await tier0_cache.set_tier0_answer(settings, org_id=org, query=query,
                answer=marker, source_document_ids=[], client=DB())
            return True
        if op in {"delete", "protected_delete"}:
            assert erasure
            from fastapi import HTTPException
            try:
                agent_memory_service.delete_agent_memory(DB(), org, "fixture-agent",
                    "fixture-protected" if op == "protected_delete" else "fixture-memory")
                return 200
            except HTTPException as exc:
                return exc.status_code
        if op == "capture":
            captured[org] = await tier0_cache.capture_tier0_epoch(settings, org, client=DB())
            return captured[org] is not None
        if op == "late_fill":
            await tier0_cache.set_tier0_answer(settings, org_id=org, query=query,
                answer="stale-in-flight", source_document_ids=[], source_epoch=captured[org], client=DB())
            return True
        if op == "seed":
            await tier0_cache.set_tier0_answer(settings, org_id=org, query=query,
                answer=marker, source_document_ids=[], client=DB())
            return True
        if op == "read":
            result = await tier0_cache.get_tier0_answer(settings, org_id=org, query=query, client=DB())
            return result["answer"] if result else None
        if op == "deactivate":
            return memory_lifecycle_service.deactivate_memory(DB(), org_id=org,
                memory_id="fixture-memory", reason="synthetic explicit forget")
        raise ValueError(op)

    with patch.object(cache_service, "get_cache_service", return_value=cache), \
         patch.object(tier0_cache, "get_cache_service", return_value=cache):
        async def serve():
            try:
                while True:
                    op, org = await asyncio.to_thread(pipe.recv)
                    if op == "stop":
                        break
                    try:
                        pipe.send(("ok", await run(op, org)))
                    except Exception as exc:
                        pipe.send(("error", repr(exc)))
            finally:
                if scheduler_task is not None:
                    from app.schedulers.cache_erasure_scheduler import stop_cache_erasure_scheduler
                    await stop_cache_erasure_scheduler(scheduler_task)
                pipe.close()
        asyncio.run(serve())


def test_dec011_durable_generation_rejects_stale_answer_after_redis_outage(tmp_path):
    """Verify the repaired invariant with retained Redis data.

    Own Redis process, retained keys via explicit RDB snapshot and restart, two spawned OS
    processes and committed disposable PG rows. No network provider or external DB.
    The SQL adapter is deliberately narrow; this is not deployed PostgREST proof.
    """
    import multiprocessing as mp
    import shutil
    import socket
    import subprocess
    import time
    import redis
    from tests.db.pg_harness import PG_BIN, pg_cluster, MIGRATIONS

    if PG_BIN is None or not shutil.which("redis-server"):
        if os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1":
            pytest.fail("DEC-011 diagnostic requires disposable Redis and PostgreSQL binaries")
        pytest.skip("Disposable Redis and PostgreSQL binaries required")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    url = f"redis://127.0.0.1:{port}/0"
    def start_redis():
        return subprocess.Popen(
            ["redis-server", "--bind", "127.0.0.1", "--port", str(port),
             "--save", "", "--appendonly", "no", "--dir", str(tmp_path),
             "--dbfilename", "dec011.rdb"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def wait_ready(server, probe):
        for _ in range(100):
            assert server.poll() is None
            try:
                if probe.ping():
                    return
            except redis.RedisError:
                time.sleep(.05)
        pytest.fail("Private Redis did not become ready")

    server = start_redis()
    processes = []
    try:
        with redis.Redis.from_url(url, socket_timeout=.2, socket_connect_timeout=.2) as probe:
            wait_ready(server, probe)

            with pg_cluster("""
                CREATE TABLE agent_memories (
                    id text, org_id uuid, is_active boolean, is_current boolean,
                    valid_until timestamptz, updated_at timestamptz,
                    PRIMARY KEY(id,org_id));
                INSERT INTO agent_memories VALUES
                    ('fixture-memory','00000000-0000-4000-8000-000000000011',true,true,NULL,now()),
                    ('fixture-memory','00000000-0000-4000-8000-000000000012',true,true,NULL,now());
            """, "CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;",
                (MIGRATIONS / "20261130180000_dec011_memory_generation.sql").read_text()) as pg:
                ctx = mp.get_context("spawn")
                for _ in range(2):
                    parent, child = ctx.Pipe()
                    worker = ctx.Process(target=_dec011_replica,
                        args=(child, url, str(pg.sock), pg.port))
                    worker.start()
                    child.close()
                    processes.append((worker, parent))

                def ask(index, op, org):
                    worker, pipe = processes[index]
                    pipe.send((op, org))
                    assert pipe.poll(45), f"Replica {worker.pid} timed out: {op}"
                    status, result = pipe.recv()
                    assert status == "ok", result
                    return result

                assert processes[0][0].pid != processes[1][0].pid
                for org in ("00000000-0000-4000-8000-000000000011", "00000000-0000-4000-8000-000000000012"):
                    assert ask(0, "seed", org)
                    assert ask(1, "read", org) == "synthetic-old-policy"
                assert ask(1, "capture", "00000000-0000-4000-8000-000000000011")
                original_keys = set(probe.scan_iter("gie:tier0_answer:*"))
                assert len(original_keys) == 2
                # Persist the old shared cache, then remove the listener entirely.
                # A paused server could execute buffered SETEX on resume, masking
                # the missed invalidation this diagnostic is intended to exercise.
                assert probe.save()
                server.terminate()
                server.wait(timeout=10)
                with pytest.raises(redis.RedisError):
                    probe.ping()
                assert ask(0, "deactivate", "00000000-0000-4000-8000-000000000011") is True
                assert pg.value("SELECT is_active FROM agent_memories WHERE org_id='00000000-0000-4000-8000-000000000011'") == "f"
                assert pg.value("SELECT is_active FROM agent_memories WHERE org_id='00000000-0000-4000-8000-000000000012'") == "t"
                server = start_redis()
                wait_ready(server, probe)
                assert original_keys <= set(probe.scan_iter("gie:tier0_answer:*"))
                assert ask(1, "late_fill", "00000000-0000-4000-8000-000000000011")
                observed = ask(1, "read", "00000000-0000-4000-8000-000000000011")
                other = ask(1, "read", "00000000-0000-4000-8000-000000000012")
                print(json.dumps({"finding": "DEC-011", "classification": "DURABLE_GENERATION_REGRESSION",
                    "replica_pids": [w.pid for w, _ in processes],
                    "mutation_committed": True, "stale_answer_after_recovery": observed is not None,
                    "other_tenant_unchanged": other == "synthetic-old-policy",
                    "certifies_whole_finding": False}))
                assert other == "synthetic-old-policy"
                assert observed is None, "Stale cached answer survived durable invalidation"
                for worker, pipe in processes:
                    pipe.send(("stop", ""))
                    worker.join(10)
                    assert worker.exitcode == 0
    finally:
        for worker, pipe in processes:
            if worker.is_alive():
                worker.terminate()
                worker.join(5)
            pipe.close()
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


@pytest.mark.parametrize("cleanup", [False, True], ids=["baseline", "durable_cleanup"])
def test_dec011_physical_payload_retention_diagnostic(tmp_path, cleanup):
    """Diagnostic, not erasure certification: retain known copies for readback.

    Uses the actual editable-memory deletion service and durable migration.
    Fixture history mirrors the production ON DELETE CASCADE relationship;
    no claim about complete production schema, WAL, backups or disk sanitization.
    """
    import hashlib
    import multiprocessing as mp
    import shutil
    import socket
    import subprocess
    import time
    from pathlib import Path
    import redis
    from tests.db.pg_harness import PG_BIN, pg_cluster, MIGRATIONS

    if PG_BIN is None or not shutil.which("redis-server"):
        if os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1":
            pytest.fail("Physical diagnostic requires disposable PostgreSQL and Redis")
        pytest.skip("Physical diagnostic requires disposable PostgreSQL and Redis")
    target = "00000000-0000-4000-8000-000000000021"
    other = "00000000-0000-4000-8000-000000000022"
    marker = "DEC011-ERASURE-CANARY-" + target
    control = "DEC011-ERASURE-CANARY-" + other
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    url = f"redis://127.0.0.1:{port}/0"
    snapshot = tmp_path / "erasure.rdb"
    # Both Core and QA04 execute the same mandatory assertions. Only QA04
    # pre-creates this artifact directory; Core must also be able to write it.
    evidence_root = Path("../autonomous-write-evidence")
    if os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1":
        evidence_root.mkdir(parents=True, exist_ok=True)

    def start():
        return subprocess.Popen(
            ["redis-server", "--bind", "127.0.0.1", "--port", str(port),
             "--save", "", "--appendonly", "no", "--rdbcompression", "no",
             "--dir", str(tmp_path), "--dbfilename", snapshot.name],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def ready(server, probe):
        for _ in range(100):
            assert server.poll() is None
            try:
                if probe.ping():
                    return
            except redis.RedisError:
                time.sleep(.05)
        pytest.fail("Private erasure Redis did not start")

    server = start()
    processes = []
    try:
        with redis.Redis.from_url(url, socket_timeout=.2, socket_connect_timeout=.2) as probe:
            ready(server, probe)
            with pg_cluster(f"""
                CREATE TABLE agents (id text, org_id uuid, PRIMARY KEY(id,org_id));
                CREATE TABLE agent_memories (
                    id text, org_id uuid, agent_id text, content text, editable boolean,
                    is_active boolean, is_current boolean, valid_until timestamptz,
                    updated_at timestamptz, PRIMARY KEY(id,org_id));
                CREATE TABLE agent_memory_history (
                    memory_id text, org_id uuid, content text,
                    FOREIGN KEY(memory_id,org_id) REFERENCES agent_memories(id,org_id) ON DELETE CASCADE);
                INSERT INTO agents VALUES ('fixture-agent','{target}'),('fixture-agent','{other}');
                INSERT INTO agent_memories VALUES
                    ('fixture-memory','{target}','fixture-agent','{marker}',true,true,true,NULL,now()),
                    ('fixture-memory','{other}','fixture-agent','{control}',true,true,true,NULL,now()),
                    ('fixture-protected','{target}','fixture-agent','protected-control',false,true,true,NULL,now());
                INSERT INTO agent_memory_history VALUES
                    ('fixture-memory','{target}','{marker}'),('fixture-memory','{other}','{control}');
            """, "CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;",
                (MIGRATIONS / "20261130180000_dec011_memory_generation.sql").read_text(),
                *(((MIGRATIONS / "20261130190000_dec011_cache_erasure.sql").read_text(),) if cleanup else ())) as pg:
                ctx = mp.get_context("spawn")

                def spawn():
                    parent, child = ctx.Pipe()
                    worker = ctx.Process(target=_dec011_replica,
                        args=(child, url, str(pg.sock), pg.port, True))
                    worker.start()
                    child.close()
                    processes.append((worker, parent))
                    return len(processes)-1

                def ask(index, op, org):
                    worker, pipe = processes[index]
                    pipe.send((op, org))
                    assert pipe.poll(45), f"Replica {worker.pid} timed out: {op}"
                    status, result = pipe.recv()
                    assert status == "ok", result
                    return result

                def raw_count(value):
                    return sum(value.encode() in (probe.get(key) or b"")
                               for key in probe.scan_iter("gie:tier0_answer:*"))

                def sql_count(table, org, value):
                    assert table in {"agent_memories", "agent_memory_history"}
                    return int(pg.value(f"SELECT count(*) FROM {table} WHERE org_id='{org}' AND content='{value}'"))

                first, second = spawn(), spawn()
                assert processes[first][0].pid != processes[second][0].pid
                for org, value in ((target, marker), (other, control)):
                    assert ask(first, "seed", org)
                    assert ask(second, "read", org) == value
                    assert raw_count(value) == 1
                    assert sql_count("agent_memories", org, value) == 1
                    assert sql_count("agent_memory_history", org, value) == 1

                if cleanup:
                    import psycopg
                    with psycopg.connect(host=pg.sock, port=pg.port, user="postgres", dbname="postgres") as tx:
                        tx.execute("DELETE FROM agent_memories WHERE org_id=%s AND id=%s", (target, "fixture-memory"))
                        assert tx.execute("SELECT count(*) FROM memory_cache_erasure_obligations").fetchone()[0] == 1
                        tx.rollback()
                    assert pg.value("SELECT count(*) FROM memory_cache_erasure_obligations") == "0"
                assert ask(first, "protected_delete", target) == 403
                assert pg.value(f"SELECT count(*) FROM agent_memories WHERE org_id='{target}' AND id='fixture-protected'") == "1"
                assert probe.save()
                snapshot_before = hashlib.sha256(snapshot.read_bytes()).hexdigest()
                assert marker.encode() in snapshot.read_bytes()
                assert control.encode() in snapshot.read_bytes()
                server.terminate()
                server.wait(timeout=10)
                with pytest.raises(redis.RedisError):
                    probe.ping()

                # Force actual process-local fallback copies before deletion.
                for index in (first, second):
                    assert ask(index, "seed_local", target)
                    assert ask(index, "local_count", target) == 1
                assert ask(first, "delete", target) == 200
                assert sql_count("agent_memories", target, marker) == 0
                assert sql_count("agent_memory_history", target, marker) == 0
                assert sql_count("agent_memories", other, control) == 1
                assert sql_count("agent_memory_history", other, control) == 1
                local_after_delete = [ask(i, "local_count", target) for i in (first, second)]
                assert local_after_delete == [1, 1]
                assert ask(second, "read", target) is None
                if cleanup:
                    deletion_observed_at = time.perf_counter()
                    assert pg.value("SELECT count(*) FROM memory_cache_erasure_obligations") == "1"
                    outage_started = time.perf_counter()
                    assert ask(first, "sweep", target) == "retry"
                    outage_attempt_ms = (time.perf_counter() - outage_started) * 1000
                    assert ask(first, "local_count", target) == 0
                    assert ask(second, "local_count", target) == 1

                server = start()
                ready(server, probe)
                redis_after_restart = raw_count(marker)
                assert redis_after_restart == 1
                assert raw_count(control) == 1
                assert ask(second, "read", target) is None
                assert ask(second, "read", other) == control
                assert hashlib.sha256(snapshot.read_bytes()).hexdigest() == snapshot_before
                assert marker.encode() in snapshot.read_bytes()

                if cleanup:
                    recovery_started = time.perf_counter()
                    first_recovery_receipt = ask(second, "sweep", target)
                    assert first_recovery_receipt["local_removed"] == 1
                    assert ask(second, "local_count", target) == 0
                    assert raw_count(marker) == 0 and raw_count(control) == 1
                    convergence_ms = (time.perf_counter() - recovery_started) * 1000
                    deletion_to_convergence_ms = (time.perf_counter() - deletion_observed_at) * 1000
                    # Restore the old snapshot to exercise repeated cleanup on recovery.
                    server.terminate()
                    server.wait(timeout=10)
                    server = start()
                    ready(server, probe)
                    assert raw_count(marker) == 1

                # Shut down the second replica and start a fresh OS process.
                old_worker, old_pipe = processes[second]
                old_pipe.send(("stop", ""))
                old_worker.join(10)
                assert old_worker.exitcode == 0
                replacement = spawn()
                assert ask(replacement, "local_count", target) == 0
                assert ask(replacement, "read", target) is None
                assert ask(replacement, "read", other) == control
                assert raw_count(marker) == 1

                if cleanup:
                    # Replay the durable obligation after recovery, including on a separate
                    # replica. The original snapshot remains unchanged; replay after restore.
                    receipt = ask(first, "sweep", target)
                    assert receipt["redis_removed"] == 1
                    assert raw_count(marker) == 0 and raw_count(control) == 1
                    assert ask(replacement, "sweep", target)["redis_removed"] == 0
                    assert ask(replacement, "read", other) == control
                    assert pg.value("SELECT count(*) FROM memory_cache_erasure_obligations") == "1"
                    server.terminate()
                    server.wait(timeout=10)
                    server = start()
                    ready(server, probe)
                    assert raw_count(marker) == 1
                    assert ask(first, "sweep", target)["redis_removed"] == 1
                    assert raw_count(marker) == 0 and raw_count(control) == 1
                    assert ask(first, "read", target) is None
                    assert marker.encode() in snapshot.read_bytes()
                    # A corrupt index may not delete foreign keys; missing index
                    # membership must be recovered independently of the fast path.
                    from app.services.cache_service import tier0_generation_prefix, tier0_index_key, register_tier0_payload
                    retired_prefix = tier0_generation_prefix(target, "initial-v1")
                    foreign_key = tier0_generation_prefix(other, "initial-v1") + "foreign-control"
                    orphan = retired_prefix + "unindexed"
                    probe.setex(foreign_key, 120, control)
                    probe.setex(orphan, 120, marker)
                    probe.zadd(tier0_index_key(retired_prefix), {foreign_key: time.time() + 120})
                    assert ask(first, "sweep", target)["rejected_index_members"] == 1
                    assert probe.get(foreign_key) == control.encode()
                    assert probe.exists(orphan)
                    assert ask(first, "reconcile", target)["redis_removed"] == 1
                    assert not probe.exists(orphan) and probe.exists(foreign_key)
                    probe.delete(foreign_key)
                    # More than one bounded batch must converge on repeated replay.
                    for i in range(129):
                        register_tier0_payload(probe, retired_prefix + f"batch-{i}", marker, 120)
                    receipt = ask(first, "sweep", target)
                    assert receipt["redis_removed"] == 128 and receipt["remaining_index_members"] == 1
                    assert ask(first, "sweep", target)["redis_removed"] == 1
                    assert not list(probe.scan_iter(retired_prefix + "batch-*"))
                    # Actual scheduler acceptance: real production cadence, no
                    # direct sweep/reconcile calls during this phase.
                    from concurrent.futures import ThreadPoolExecutor
                    from threading import Event
                    from statistics import median
                    scheduler_samples = []
                    traffic_stop = Event()
                    traffic_ready = Event()
                    retired_key = retired_prefix + "scheduler-indexed"
                    orphan_key = retired_prefix + "scheduler-orphan"
                    control_key = tier0_generation_prefix(other, "initial-v1") + "scheduler-control"
                    for replica in (first, replacement):
                        assert ask(replica, "scheduler_local_seed", target)
                        assert ask(replica, "local_count", target) == 1
                        assert ask(replica, "scheduler_local_seed", other)
                    register_tier0_payload(probe, retired_key, marker, 600)
                    register_tier0_payload(probe, orphan_key, marker, 600)
                    # Deterministic index eviction fault (not maxmemory simulation).
                    assert probe.delete(tier0_index_key(retired_prefix)) == 1
                    assert probe.exists(orphan_key)
                    register_tier0_payload(probe, retired_key, marker, 600)
                    probe.setex(control_key, 600, control)
                    def traffic():
                        with redis.Redis.from_url(url, socket_timeout=2) as client:
                            while not traffic_stop.is_set():
                                started = time.perf_counter()
                                register_tier0_payload(client, control_key, control, 600)
                                assert client.get(control_key) == control.encode()
                                scheduler_samples.append((time.perf_counter()-started)*1000)
                                traffic_ready.set()
                                traffic_stop.wait(.05)
                    def await_convergence(keys, deadline):
                        started = time.perf_counter()
                        while time.perf_counter() < deadline:
                            if not probe.exists(*keys) and all(
                                ask(replica, "local_count", target) == 0
                                for replica in (first, replacement)):
                                return (time.perf_counter()-started)*1000
                            time.sleep(.1)
                        pytest.fail("Background scheduler did not converge within fixture deadline")
                    def network():
                        stats = probe.info("stats")
                        cpu = probe.info("cpu")
                        return {"input_bytes": stats["total_net_input_bytes"],
                                "output_bytes": stats["total_net_output_bytes"],
                                "commands": stats["total_commands_processed"],
                                "redis_cpu_seconds": cpu["used_cpu_sys"] + cpu["used_cpu_user"]}
                    before = network()
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        future = pool.submit(traffic)
                        try:
                            assert traffic_ready.wait(5)
                            pids = [ask(replica, "scheduler_start", target)
                                    for replica in (first, replacement)]
                            assert len(set(pids)) == 2
                            initial_ms = await_convergence([retired_key, orphan_key], time.perf_counter()+75)
                            # Late writes after verified convergence, while schedulers and
                            # unrelated tenant traffic remain active.
                            late_keys = [retired_prefix + f"scheduler-late-{i}" for i in range(20)]
                            for key in late_keys:
                                register_tier0_payload(probe, key, marker, 600)
                            assert probe.exists(*late_keys) > 0
                            late_ms = await_convergence(late_keys, time.perf_counter()+75)
                            assert probe.get(control_key) == control.encode()
                            for replica in (first, replacement):
                                assert ask(replica, "local_count", other) >= 1
                            metrics = [ask(replica, "scheduler_metrics", target)
                                       for replica in (first, replacement)]
                            assert all({row["kind"] for row in rows if "receipt" in row}
                                       == {"indexed", "reconciliation"} for rows in metrics)
                            assert not any("error" in row for rows in metrics for row in rows)
                            assert sum(row["receipt"]["redis_removed"] for rows in metrics for row in rows
                                       if row["kind"] == "reconciliation") >= 1
                        finally:
                            traffic_stop.set()
                            future.result(timeout=10)
                            for replica in (first, replacement):
                                ask(replica, "scheduler_stop", target)
                    after = network()
                    assert len(scheduler_samples) >= 30
                    assert probe.get(control_key) == control.encode()
                    probe.delete(control_key)
                    # Paired steady-state resource experiment, separate from fault
                    # convergence. Same traffic schedule, observers, seed set and
                    # duration; alternate order to mitigate runner drift.
                    paired = []
                    phase_seconds = 34
                    traffic_count = 680
                    interval = phase_seconds / traffic_count
                    paired_prefix = tier0_generation_prefix(other, "initial-v1") + "paired-"
                    paired_keys = [paired_prefix + str(i) for i in range(10000)]
                    def phase(enabled):
                        for offset in range(0, len(paired_keys), 500):
                            with probe.pipeline(transaction=False) as batch:
                                for key in paired_keys[offset:offset+500]:
                                    batch.setex(key, 600, control)
                                batch.execute()
                        # Start both schedulers only for treatment; 34 seconds
                        # includes a real 30-second scheduler startup interval.
                        started_replicas = []
                        records = []
                        pre = network()
                        start = time.perf_counter()
                        try:
                            if enabled:
                                for replica in (first, replacement):
                                    ask(replica, "scheduler_start", target)
                                    started_replicas.append(replica)
                            start_traffic = time.perf_counter()
                            for i in range(traffic_count):
                                due = start_traffic + i * interval
                                time.sleep(max(0, due-time.perf_counter()))
                                tick = time.perf_counter()
                                key = paired_keys[i % len(paired_keys)]
                                # Identical request mix, no retired writes in this
                                # steady-state experiment. Fault replay is tested above.
                                probe.setex(key, 600, control)
                                assert probe.get(key) == control.encode()
                                records.append({"latency_ms": (time.perf_counter()-tick)*1000,
                                                "schedule_lag_ms": max(0, (tick-due)*1000)})
                                if i % 20 == 0:
                                    assert probe.exists(key)
                                    for replica in (first, replacement):
                                        assert ask(replica, "local_count", target) == 0
                            time.sleep(max(0, start_traffic+phase_seconds-time.perf_counter()))
                            rows = ([ask(replica, "scheduler_metrics", target)
                                     for replica in started_replicas] if enabled else [])
                        finally:
                            for replica in started_replicas:
                                ask(replica, "scheduler_stop", target)
                        elapsed = time.perf_counter()-start
                        post = network()
                        assert len(records) == traffic_count
                        assert sum(1 for _ in probe.scan_iter(paired_prefix+"*")) == len(paired_keys)
                        if enabled:
                            assert all({"indexed", "reconciliation"} <= {row["kind"] for row in replica_rows
                                if "receipt" in row} for replica_rows in rows)
                            assert not any("error" in row for replica_rows in rows for row in replica_rows)
                        latencies = sorted(row["latency_ms"] for row in records)
                        return {"scheduler_enabled": enabled, "elapsed_seconds": elapsed,
                                "traffic_count": traffic_count, "control_keys": len(paired_keys),
                                "records": records, "p50_ms": median(latencies),
                                "p95_ms": latencies[(95*len(latencies)+99)//100-1],
                                "resource_before": pre, "resource_after": post,
                                "resource_deltas": {k: post[k]-pre[k] for k in pre},
                                "scheduler_records": rows}
                    for order in ((False, True), (True, False)):
                        phases = [phase(enabled) for enabled in order]
                        paired.append({"order": list(order), "phases": phases})
                    for offset in range(0, len(paired_keys), 500):
                        probe.delete(*paired_keys[offset:offset+500])
                    if os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1":
                        (evidence_root / "dec011-scheduler-matched-overhead.json").write_text(
                            json.dumps({"finding": "DEC-011", "scope": "paired steady-state diagnostic",
                                        "phase_seconds": phase_seconds, "pairs": paired,
                                        "certifies_whole_finding": False}, indent=2)+"\n")
                    scheduler_report = {"finding": "DEC-011", "scope": "isolated real scheduler",
                        "replica_pids": pids, "initial_convergence_ms": initial_ms,
                        "late_write_convergence_ms": late_ms, "late_write_count": len(late_keys),
                        "index_eviction_injected": True, "unaffected_tenant_preserved": True,
                        "replica_metrics": metrics, "control_traffic_samples_ms": scheduler_samples,
                        "control_traffic_p50_ms": median(scheduler_samples),
                        "control_traffic_p95_ms": sorted(scheduler_samples)[(95*len(scheduler_samples)+99)//100-1],
                        "combined_fixture_resource_deltas": {k: after[k]-before[k] for k in before},
                        "resource_scope": "scheduler plus traffic plus observer; not isolated incremental overhead",
                        "certifies_whole_finding": False}
                    if os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1":
                        (evidence_root / "dec011-scheduler-concurrency.json").write_text(
                            json.dumps(scheduler_report, indent=2)+"\n")
                    # Benchmark repeated empty-target sweeps with a realistic synthetic
                    # shared-cache population; retain actual timings, not an SLA.
                    from statistics import median
                    for i in range(1000):
                        probe.setex(f"gie:tier0_answer:v2:benchmark-control:{i}", 120, control)
                    samples = []
                    for _ in range(30):
                        started = time.perf_counter()
                        measured = ask(first, "sweep", target)
                        samples.append((time.perf_counter() - started) * 1000)
                        assert measured["redis_removed"] == 0 and measured["obligations"] == 1
                    assert sum(1 for _ in probe.scan_iter("gie:tier0_answer:v2:benchmark-control:*")) == 1000
                    ordered = sorted(samples)
                    timings = {"samples": len(samples), "raw_samples_ms": samples, "control_keys": 1000,
                               "p50_ms": median(samples), "p95_ms": ordered[28],
                               "max_ms": ordered[-1], "outage_attempt_ms": outage_attempt_ms,
                               "recovery_to_convergence_ms": convergence_ms,
                               "deletion_to_convergence_ms": deletion_to_convergence_ms,
                               "first_recovery_sweep": first_recovery_receipt}
                    # Same real PostgreSQL ledger and real Redis sweep, without
                    # scheduler sleeps. Retain raw per-cycle measurements.
                    from app.services.cache_service import tier0_generation_prefix
                    scale = []
                    existing_controls = 1000
                    for key_count, obligation_count in ((10000, 100), (100000, 100), (100000, 500)):
                        with psycopg.connect(host=pg.sock, port=pg.port, user="postgres", dbname="postgres") as tx:
                            for i in range(1, obligation_count):
                                tx.execute(
                                    "INSERT INTO memory_cache_erasure_obligations(org_id, retired_generation) "
                                    "VALUES (%s,%s) ON CONFLICT DO NOTHING",
                                    (target, str(uuid.UUID(int=i))))
                        # Use valid scoped prefixes for unrelated tenant controls.
                        control_prefix = tier0_generation_prefix(other, "initial-v1")
                        if existing_controls == 1000:
                            keys = list(probe.scan_iter("gie:tier0_answer:v2:benchmark-control:*"))
                            for offset in range(0, len(keys), 500):
                                probe.delete(*keys[offset:offset+500])
                            existing_controls = 0
                        for offset in range(existing_controls, key_count, 1000):
                            with probe.pipeline(transaction=False) as batch:
                                for i in range(offset, min(offset+1000, key_count)):
                                    batch.setex(control_prefix + f"scale-{i}", 1800, control)
                                batch.execute()
                        existing_controls = key_count
                        retired = [tier0_generation_prefix(target, "initial-v1")] + [
                            tier0_generation_prefix(target, str(uuid.UUID(int=i)))
                            for i in range(1, obligation_count)]
                        scale_samples = []
                        for trial in range(30):
                            with probe.pipeline(transaction=False) as batch:
                                for prefix in retired:
                                    register_tier0_payload(batch, prefix + "scale-retired", marker, 1800)
                                batch.execute()
                            started = time.perf_counter()
                            cycle = ask(first, "sweep_cycle", target)
                            elapsed = (time.perf_counter() - started) * 1000
                            assert cycle["obligations"] == obligation_count
                            assert cycle["redis_removed"] == obligation_count
                            assert cycle["pages"] == obligation_count // 100 + 1
                            with probe.pipeline(transaction=False) as batch:
                                for prefix in retired:
                                    batch.exists(prefix + "scale-retired")
                                assert sum(batch.execute()) == 0
                            scale_samples.append(dict(cycle, elapsed_ms=elapsed))
                        assert sum(1 for _ in probe.scan_iter(control_prefix + "scale-*")) == key_count
                        assert ask(replacement, "read", other) == control
                        sorted_ms = sorted(row["elapsed_ms"] for row in scale_samples)
                        scale.append({"control_keys": key_count, "obligations": obligation_count,
                                      "samples": scale_samples, "p50_ms": median(sorted_ms),
                                      "p95_ms": sorted_ms[28], "max_ms": sorted_ms[-1],
                                      "unintended_control_key_deletions": 0})
                    timings["scalability"] = scale
                    timings["algorithm"] = "generation_index"
                    timings["unindexed_reconciliation_verified"] = True
                    timings["foreign_index_member_rejected"] = True
                    timings["bounded_index_batch_replay_verified"] = True
                    if os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1":
                        (Path("../autonomous-write-evidence") / "dec011-cache-erasure.json").write_text(json.dumps({
                            "finding": "DEC-011", "classification": "ACTIVE_CACHE_CLEANUP_ONLY",
                            "rollback_obligation_count": 0, "committed_obligation_count": 1,
                            "outage_retry": True, "target_redis_after_sweep": 0,
                            "target_local_after_sweep": 0, "restored_snapshot_replay": True,
                            "other_tenant_preserved": True, "snapshot_retains_marker": True,
                            "timings": timings,
                            "certifies_physical_erasure": False, "certifies_whole_finding": False
                        }, indent=2) + "\n")
                    return
                report = {
                    "finding": "DEC-011", "classification": "PHYSICAL_RETENTION_DIAGNOSTIC_ONLY",
                    "target_marker_sha256": hashlib.sha256(marker.encode()).hexdigest(),
                    "authorized_editable_delete": True, "protected_delete_denied": True,
                    "target_sql_rows_after_delete": 0, "target_fixture_history_rows_after_delete": 0,
                    "local_payloads_after_delete": local_after_delete,
                    "redis_payloads_after_recovery": redis_after_restart,
                    "snapshot_retains_marker": True, "snapshot_unchanged": True,
                    "replacement_process_local_payloads": 0,
                    "target_logical_reads_after_delete_and_restart": 0,
                    "other_tenant_preserved": True,
                    "certifies_physical_erasure": False, "certifies_whole_finding": False,
                    "limitations": ["narrow SQL fixture adapter; no deployed route authorization proof",
                                    "history fixture cascade only", "no PostgreSQL WAL/MVCC or backup sanitization proof",
                                    "no embeddings or other derived memory stores tested"],
                }
                print(json.dumps(report, sort_keys=True))
                # Existing QA04 artifact root; no extra workflow or live credentials.
                evidence_root = Path("../autonomous-write-evidence")
                if os.environ.get("GRAVITRE_REQUIRE_REDIS") == "1":
                    assert evidence_root.is_dir()
                    (evidence_root / "dec011-physical-retention.json").write_text(
                        json.dumps(report, sort_keys=True, indent=2) + "\n")
    finally:
        for worker, pipe in processes:
            if worker.is_alive():
                pipe.send(("stop", ""))
                worker.join(5)
                if worker.is_alive():
                    worker.terminate()
                    worker.join(5)
            pipe.close()
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
