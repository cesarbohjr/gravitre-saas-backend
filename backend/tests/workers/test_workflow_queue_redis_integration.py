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


def _dec011_replica(pipe, url, sock, port):
    """Independent process using actual cache and lifecycle, SQL-only fixture adapter."""
    import asyncio
    import psycopg
    from types import SimpleNamespace
    from unittest.mock import patch
    from psycopg.rows import dict_row
    from app.services import cache_service, tier0_cache, memory_lifecycle_service

    settings = SimpleNamespace(redis_url=url, memory_source_lineage_enabled=False)
    cache = cache_service.CacheService(settings)

    class Query:
        def __init__(self):
            self.filters = {}
            self.payload = None

        def select(self, *_):
            return self

        def eq(self, key, value):
            assert key in {"id", "org_id"}
            self.filters[key] = value
            return self

        def limit(self, *_):
            return self

        def update(self, payload):
            self.payload = payload
            return self

        def execute(self):
            assert set(self.filters) == {"id", "org_id"}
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
            assert name == "read_memory_cache_generation"
            class RPC:
                def execute(self):
                    with psycopg.connect(host=sock, port=port, user="postgres", dbname="postgres") as conn:
                        value = conn.execute("SELECT public.read_memory_cache_generation(%s)", (params["p_org_id"],)).fetchone()[0]
                    return SimpleNamespace(data=value)
            return RPC()

        def table(self, name):
            assert name == "agent_memories"
            return Query()

    captured = {}
    async def run(op, org):
        query = "Explain the synthetic support policy"
        if op == "capture":
            captured[org] = await tier0_cache.capture_tier0_epoch(settings, org, client=DB())
            return captured[org] is not None
        if op == "late_fill":
            await tier0_cache.set_tier0_answer(settings, org_id=org, query=query,
                answer="stale-in-flight", source_document_ids=[], source_epoch=captured[org], client=DB())
            return True
        if op == "seed":
            await tier0_cache.set_tier0_answer(settings, org_id=org, query=query,
                answer="synthetic-old-policy", source_document_ids=[], client=DB())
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
        try:
            while True:
                op, org = pipe.recv()
                if op == "stop":
                    break
                try:
                    pipe.send(("ok", asyncio.run(run(op, org))))
                except Exception as exc:
                    pipe.send(("error", repr(exc)))
        finally:
            pipe.close()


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
