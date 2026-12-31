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


def _job(run_id: str | None = None, *, attempt: int = 0, org: str = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa") -> str:
    rid = run_id or str(uuid.uuid4())
    return json.dumps(
        {
            "run_id": rid,
            "org_id": org,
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
    waiting = await client.keys(wq.WORKFLOW_RUN_WAITING + "*")
    await client.delete(*waiting, *wq._TURN_KEYS, wq.WORKFLOW_RUN_QUEUE, wq.WORKFLOW_RUN_PROCESSING, wq.WORKFLOW_RUN_DEAD, wq.WORKFLOW_RUN_CLAIMS, wq.WORKFLOW_RUN_LEASES, wq.WORKFLOW_RUN_OWNERS)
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
@pytest.mark.parametrize("kept,claimed", [(True, False), (True, True), (False, False)])
async def test_a_job_whose_answer_was_lost_is_queued_once(monkeypatch, kept, claimed):
    from redis.asyncio import Redis
    from redis.exceptions import TimeoutError as NoAnswer

    raw, held, asked, real = _job(), [], [], Redis.eval

    async def answer_lost(self, script, *args):
        if script != wq._ENQUEUE:
            asked.append(script)
            return await real(self, script, *args)
        if kept:
            await real(self, script, *args)
        if claimed:
            held.append(await wq.dequeue_workflow_run(timeout_seconds=1))
        raise NoAnswer("Timeout reading")

    monkeypatch.setattr(Redis, "eval", answer_lost)
    await wq.enqueue_workflow_run(raw)
    assert wq._ENQUEUE_ONCE in asked
    monkeypatch.setattr(Redis, "eval", real)
    receipt = held[0] if claimed else await wq.dequeue_workflow_run(timeout_seconds=1)
    assert wq._unpack_receipt(receipt)[1] == raw
    await wq.acknowledge_workflow_run(receipt)
    assert await wq.dequeue_workflow_run(timeout_seconds=0) is None and wq._local_queue.empty()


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


BUSY, QUIET, THIRD = (f"{n * 8}-aaaa-4aaa-8aaa-aaaaaaaaaaaa" for n in "bcd")


async def _take(count: int, *, finish: bool = True) -> list[tuple[str, str]]:
    """Claim jobs as one worker would; (workspace, run) in the order they were handed out."""
    taken = []
    for _ in range(count):
        receipt = await wq.dequeue_workflow_run(timeout_seconds=0)
        assert receipt is not None
        job = wq.parse_workflow_run_job(receipt)
        taken.append((job.org_id, job.run_id))
        if finish:
            await wq.acknowledge_workflow_run(receipt)
    return taken


@pytest.mark.asyncio
async def test_a_busy_workspace_cannot_hold_up_another():
    for n in range(200):
        await wq.enqueue_workflow_run(_job(f"busy-{n}", org=BUSY))
    await _take(5)
    await wq.enqueue_workflow_run(_job("quiet-0", org=QUIET))
    assert (QUIET, "quiet-0") in await _take(1)


@pytest.mark.asyncio
async def test_waiting_workspaces_take_turns_and_nothing_is_lost():
    for n in range(20):
        await wq.enqueue_workflow_run(_job(f"busy-{n}", org=BUSY))
    for n in range(3):
        await wq.enqueue_workflow_run(_job(f"quiet-{n}", org=QUIET))
        await wq.enqueue_workflow_run(_job(f"third-{n}", org=THIRD))
    order = await _take(26)
    # While all three wait, each gets one run in every three.
    assert all({org for org, _ in order[i:i + 3]} == {BUSY, QUIET, THIRD} for i in (0, 3, 6))
    # Every run handed out once, and in order inside each workspace.
    for org, name, count in ((BUSY, "busy", 20), (QUIET, "quiet", 3), (THIRD, "third", 3)):
        assert [run for o, run in order if o == org] == [f"{name}-{n}" for n in range(count)]
    assert await wq.dequeue_workflow_run(timeout_seconds=0) is None


@pytest.mark.asyncio
async def test_a_workspace_with_a_long_run_still_gets_its_turn():
    await wq.enqueue_workflow_run(_job("long", org=QUIET))
    await _take(1, finish=False)  # still running throughout
    for n in range(50):
        await wq.enqueue_workflow_run(_job(f"busy-{n}", org=BUSY))
        await wq.enqueue_workflow_run(_job(f"third-{n}", org=THIRD))
    await wq.enqueue_workflow_run(_job("quiet-0", org=QUIET))
    # The others always look idle, but it waits for at most one run from each.
    assert (QUIET, "quiet-0") in await _take(3)


@pytest.mark.asyncio
async def test_unreadable_jobs_take_one_turn_like_any_workspace():
    for n in range(50):
        await wq.enqueue_workflow_run(f"not json {n}")
    await wq.enqueue_workflow_run(_job("quiet-0", org=QUIET))
    receipts = [await wq.dequeue_workflow_run(timeout_seconds=0) for _ in range(2)]
    assert "quiet-0" in receipts[1]


@pytest.mark.asyncio
async def test_one_owner_per_run_even_without_a_workspace_id():
    for _ in range(2):
        await wq.enqueue_workflow_run(_job("x", org=""))
    assert await wq.dequeue_workflow_run(timeout_seconds=0) is not None
    assert await wq.dequeue_workflow_run(timeout_seconds=0) is None


@pytest.mark.asyncio
async def test_a_run_already_in_progress_does_not_block_or_repeat():
    await wq.enqueue_workflow_run(_job("busy-0", org=BUSY))
    first = await wq.dequeue_workflow_run(timeout_seconds=0)
    await wq.enqueue_workflow_run(_job("busy-0", org=BUSY))  # delivered again while it runs
    await wq.enqueue_workflow_run(_job("busy-1", org=BUSY))
    assert await _take(1) == [(BUSY, "busy-1")]
    assert await wq.dequeue_workflow_run(timeout_seconds=0) is None
    await wq.acknowledge_workflow_run(first)
    assert await _take(1) == [(BUSY, "busy-0")]


@pytest.mark.asyncio
async def test_an_unreadable_job_is_still_handed_out_so_it_can_be_discarded():
    await wq.enqueue_workflow_run("not json")
    await wq.enqueue_workflow_run(_job("quiet-0", org=QUIET))
    receipts = [await wq.dequeue_workflow_run(timeout_seconds=0) for _ in range(2)]
    assert sorted(wq._unpack_receipt(r)[1] == "not json" for r in receipts) == [False, True]


@pytest.mark.asyncio
async def test_a_workspace_sending_one_run_at_a_time_cannot_keep_going_first():
    for n in range(10):
        await wq.enqueue_workflow_run(_job(f"busy-{n}", org=BUSY))
    order = []
    for n in range(8):
        await wq.enqueue_workflow_run(_job(f"quiet-{n}", org=QUIET))
        order += await _take(1)
    assert 3 <= sum(org == BUSY for org, _ in order) <= 5


@pytest.mark.asyncio
async def test_a_claim_reads_neither_the_whole_queue_nor_past_workspaces():
    """Redis serves one script at a time, so a claim that reads everything holds up every other user of it."""
    from redis.asyncio import from_url

    async def commands_per_claim(client) -> int:
        before = (await client.info("commandstats"))
        await _take(1)
        after = await client.info("commandstats")
        assert "cmdstat_lrange" not in after or after["cmdstat_lrange"] == before.get("cmdstat_lrange")
        assert "cmdstat_hgetall" not in after or after["cmdstat_hgetall"] == before.get("cmdstat_hgetall")
        return sum(v["calls"] - before.get(k, {"calls": 0})["calls"] for k, v in after.items())

    async with from_url(REDIS_URL, decode_responses=True) as client:
        for n in range(3):
            await wq.enqueue_workflow_run(_job(f"busy-{n}", org=BUSY))
        await _take(1)
        small = await commands_per_claim(client)
        # 300 workspaces that ran something and left, then a long queue.
        for n in range(300):
            await wq.enqueue_workflow_run(_job("only", org=f"past-{n}"))
        for n in range(500):
            await wq.enqueue_workflow_run(_job(f"more-{n}", org=BUSY))
        await _take(302)
        large = await commands_per_claim(client)
        assert large <= small + 10
        # Nothing is remembered about workspaces once their round is over.
        assert await client.scard(wq.WORKFLOW_RUN_ROUND_DONE) == 0
        assert await client.keys(wq.WORKFLOW_RUN_WAITING + "past-*") == []


@pytest.mark.asyncio
async def test_runs_left_by_the_one_list_build_are_picked_up_and_can_be_handed_back():
    from redis.asyncio import from_url
    async with from_url(REDIS_URL, decode_responses=True) as client:
        old = [_job(f"busy-{n}", org=BUSY) for n in range(450)] + [_job("quiet-0", org=QUIET), "not json"]
        await client.rpush(wq.WORKFLOW_RUN_QUEUE, *old)
        # They move over a bounded number at a time; once the quiet one is reached it gets the next turn.
        assert await _take(3) == [(BUSY, "busy-0"), (BUSY, "busy-1"), (QUIET, "quiet-0")]
        assert await client.llen(wq.WORKFLOW_RUN_QUEUE) == 0
        # Going back to that build: everything is in its list again, once, in order inside each workspace.
        assert await wq.return_waiting_runs_to_one_list() == 449
        back = await client.lrange(wq.WORKFLOW_RUN_QUEUE, 0, -1)
        assert sorted(back) == sorted(old[2:450] + ["not json"])
        assert [r for r in back if BUSY in r] == old[2:450]
        assert not await client.exists(wq.WORKFLOW_RUN_ROUND, wq.WORKFLOW_RUN_NEXT_ROUND, wq.WORKFLOW_RUN_WAITING + BUSY)


@pytest.mark.asyncio
async def test_a_new_run_never_overtakes_an_older_one_of_its_workspace():
    from redis.asyncio import from_url
    async with from_url(REDIS_URL, decode_responses=True) as client:
        # The older build is still adding to the one list while this one runs.
        await client.rpush(wq.WORKFLOW_RUN_QUEUE, *[_job(f"busy-{n}", org=BUSY) for n in range(500)])
        await wq.enqueue_workflow_run(_job("busy-500", org=BUSY))
        assert await _take(1) == [(BUSY, "busy-0")]
        # Handed back with only part of the list moved over.
        assert await wq.return_waiting_runs_to_one_list() == 199
        await wq.enqueue_workflow_run(_job("busy-501", org=BUSY))
        assert await _take(501) == [(BUSY, f"busy-{n}") for n in range(1, 502)]
    # A run put back after a crash goes ahead of runs that arrive later.
    await wq.enqueue_workflow_run(_job("first", org=QUIET))
    await wq.requeue_workflow_run(await wq.dequeue_workflow_run(timeout_seconds=0))
    await wq.enqueue_workflow_run(_job("second", org=QUIET))
    assert await _take(2) == [(QUIET, "first"), (QUIET, "second")]
