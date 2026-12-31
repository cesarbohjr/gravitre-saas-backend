"""Durable workflow run queue with Redis fallback (STA-94)."""
from __future__ import annotations

import asyncio
import contextvars
from contextlib import contextmanager
import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.workers.queue import is_queue_available

logger = logging.getLogger(__name__)

WORKFLOW_RUN_QUEUE = "gravitre:workflow-runs"
WORKFLOW_RUN_PROCESSING = "gravitre:workflow-runs:processing"
WORKFLOW_RUN_CLAIMS = "gravitre:workflow-runs:claims"
WORKFLOW_RUN_LEASES = "gravitre:workflow-runs:leases"
WORKFLOW_RUN_OWNERS = "gravitre:workflow-runs:owners"
# Each workspace waits in its own list and takes one turn per round.
WORKFLOW_RUN_WAITING = "gravitre:workflow-runs:org:"  # + workspace id
WORKFLOW_RUN_ROUND = "gravitre:workflow-runs:round"  # workspaces still to be served this round
WORKFLOW_RUN_NEXT_ROUND = "gravitre:workflow-runs:next-round"
WORKFLOW_RUN_ROUND_DONE = "gravitre:workflow-runs:round-done"  # served this round, nothing waiting
WORKFLOW_RUN_TURNS = "gravitre:workflow-runs:turns"
_TURN_KEYS = (WORKFLOW_RUN_WAITING, WORKFLOW_RUN_ROUND, WORKFLOW_RUN_NEXT_ROUND, WORKFLOW_RUN_ROUND_DONE, WORKFLOW_RUN_TURNS)
_current_claim: contextvars.ContextVar[str | None] = contextvars.ContextVar("workflow_queue_claim", default=None)
WORKFLOW_RUN_DEAD = "gravitre:workflow-runs:dead"
_local_queue: asyncio.Queue[str] = asyncio.Queue()
# A Redis that stops answering is an error here, handled like any other, and never a wait without end.
_ANSWERS_WITHIN = {"socket_connect_timeout": 5, "socket_timeout": 5}


class QueueAnswerUnknown(RuntimeError):
    """The queue may hold this run. Whoever asked must not also run it some other way."""


@dataclass
class WorkflowRunJob:
    run_id: str
    org_id: str
    workflow_id: str
    region: str = "us"
    idempotency_key: str | None = None
    delivery_attempt: int = 0
    enqueued_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def queue_fails_closed(settings: Any) -> bool:
    """Whether a run must not go into this process's own list. With the worker in a process of its own, or no jobs in this one, nobody reads that list."""
    from app.schedulers.startup_plan import jobs_run_here

    return (not jobs_run_here()
            or getattr(settings, "workflow_queue_fail_closed", False) is True
            or getattr(settings, "workflow_worker_process_isolation_enabled", False) is True)


async def enqueue_workflow_run(job: WorkflowRunJob | str) -> None:
    payload = job if isinstance(job, str) else json.dumps(asdict(job))
    settings = get_settings()
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if redis_url and is_queue_available():
        try:
            from redis.asyncio import from_url
            from redis.exceptions import ConnectionError as RedisConnectionError, TimeoutError as RedisTimeoutError

            async with from_url(redis_url, decode_responses=True, **_ANSWERS_WITHIN) as client:
                await client.ping()  # Not reached yet, or no longer: nothing was queued.
                try:
                    await client.eval(_ENQUEUE, 6, *_TURN_KEYS, WORKFLOW_RUN_QUEUE, payload)
                except (RedisConnectionError, RedisTimeoutError):  # It may be there already: add it only if it isn't.
                    try:
                        await client.eval(_ENQUEUE_ONCE, 7, *_TURN_KEYS, WORKFLOW_RUN_QUEUE, WORKFLOW_RUN_CLAIMS, payload)
                    except (RedisConnectionError, RedisTimeoutError) as exc:
                        raise QueueAnswerUnknown("workflow queue enqueue not confirmed; fail-closed") from exc
            return
        except QueueAnswerUnknown:
            logger.warning("workflow_queue_enqueue_unknown")
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("workflow_queue_enqueue_failed error=%s", str(exc))
            if queue_fails_closed(settings):
                raise RuntimeError("workflow queue enqueue failed; fail-closed") from exc
    if queue_fails_closed(settings):
        raise RuntimeError("workflow queue unavailable; fail-closed")
    await _local_queue.put(payload)


# Atomic movement is essential: separate pop/push loses work on process death.
# Workspaces take turns, so one with a long queue can't hold up the others: each gets one job per round, and one
# that starts waiting joins the round in progress unless it already had its turn. So each waits for at most one
# job from every other. Runs in progress deliberately don't count: preferring idle workspaces could starve one
# whose run is long. Order inside a workspace is kept. A job whose run already has an owner stays where it is.
# Long runs in one workspace can still occupy every worker; that is a question of worker count.
# Redis runs one script at a time for every client, so a claim must not read the whole queue or remember
# workspaces that aren't waiting. It touches one job, plus any that have to wait for their run's owner.
_PLACE = """
local function place(payload)
  local ok, job = pcall(cjson.decode, payload)
  local org = ok and type(job) == 'table' and type(job.org_id) == 'string' and job.org_id or ''
  redis.call('RPUSH', KEYS[1] .. org, payload)
  if redis.call('ZSCORE', KEYS[2], org) or redis.call('ZSCORE', KEYS[3], org) then return end
  local round = redis.call('SISMEMBER', KEYS[4], org) == 1 and KEYS[3] or KEYS[2]
  redis.call('ZADD', round, redis.call('INCR', KEYS[5]), org)
end
"""
# KEYS[6] takes requeued jobs, and any from a build that keeps every workspace in that one list. While it holds
# anything, new jobs join it, so they can't overtake their own workspace. A claim moves over up to 200 at a time,
# so after such a build turns start once its backlog has moved.
_ENQUEUE = _PLACE + "if redis.call('EXISTS', KEYS[6]) == 1 then redis.call('RPUSH', KEYS[6], ARGV[1]) else place(ARGV[1]) end"
# The same job again, after an answer was lost: only if it isn't waiting or claimed. (Finished already, the worker skips it.)
_ENQUEUE_ONCE = """
local ok, sent = pcall(cjson.decode, ARGV[1])
local its = ok and type(sent) == 'table' and type(sent.org_id) == 'string' and sent.org_id or ''
for _, held in ipairs({redis.call('LRANGE', KEYS[1] .. its, 0, -1), redis.call('LRANGE', KEYS[6], 0, -1), redis.call('HVALS', KEYS[7])}) do
  for _, one in ipairs(held) do
    if one == ARGV[1] then return 0 end
  end
end
""" + _ENQUEUE
_CLAIM = _PLACE + """
for _ = 1, 200 do
  local payload = redis.call('LPOP', KEYS[6])
  if not payload then break end
  place(payload)
end
if redis.call('ZCARD', KEYS[2]) == 0 then
  redis.call('UNLINK', KEYS[4])
  if redis.call('EXISTS', KEYS[3]) == 1 then redis.call('RENAME', KEYS[3], KEYS[2]) end
end
local function pick(round)
  for turn = 0, redis.call('ZCARD', round) - 1 do
    local org = redis.call('ZRANGE', round, turn, turn)[1]
    for place_in_line = 0, redis.call('LLEN', KEYS[1] .. org) - 1 do
      local candidate = redis.call('LINDEX', KEYS[1] .. org, place_in_line)
      local ok, job = pcall(cjson.decode, candidate)
      local key = ok and type(job) == 'table' and type(job.org_id) == 'string' and type(job.run_id) == 'string' and (job.org_id .. ':' .. job.run_id) or nil
      if not (key and redis.call('HGET', KEYS[9], key)) then return candidate, key, org, round end
    end
  end
end
local payload, runkey, org, round = pick(KEYS[2])
if not payload then payload, runkey, org, round = pick(KEYS[3]) end
if not payload then return false end
redis.call('LREM', KEYS[1] .. org, 1, payload)
redis.call('ZREM', round, org)
if redis.call('EXISTS', KEYS[1] .. org) == 1 then
  redis.call('ZADD', KEYS[3], redis.call('INCR', KEYS[5]), org)
else
  redis.call('SADD', KEYS[4], org)
end
if runkey then redis.call('HSET', KEYS[9], runkey, ARGV[1]) end
redis.call('HSET', KEYS[7], ARGV[1], payload)
local clock = redis.call('TIME')
local now = tonumber(clock[1]) + tonumber(clock[2]) / 1000000
redis.call('ZADD', KEYS[8], now + tonumber(ARGV[2]), ARGV[1])
return payload
"""
# Before going back to a build that reads only the one list. Taken from the back and put in front of what is
# already there, so order inside each workspace is kept.
_TO_ONE_LIST = """
for moved = 0, 499 do
  local round = redis.call('ZCARD', KEYS[2]) > 0 and KEYS[2] or KEYS[3]
  local org = redis.call('ZRANGE', round, 0, 0)[1]
  if not org then return moved end
  redis.call('LPUSH', KEYS[6], redis.call('RPOP', KEYS[1] .. org))
  redis.call('ZREM', round, org)
  if redis.call('EXISTS', KEYS[1] .. org) == 1 then redis.call('ZADD', KEYS[3], redis.call('INCR', KEYS[5]), org) end
end
return 500
"""
_ACK = """
if redis.call('HGET', KEYS[1], ARGV[1]) ~= ARGV[2] then return 0 end
local ok, job = pcall(cjson.decode, ARGV[2])
local runkey = ok and type(job) == 'table' and type(job.org_id) == 'string' and type(job.run_id) == 'string' and (job.org_id .. ':' .. job.run_id) or nil
if runkey and redis.call('HGET', KEYS[3], runkey) == ARGV[1] then redis.call('HDEL', KEYS[3], runkey) end
redis.call('HDEL', KEYS[1], ARGV[1])
redis.call('ZREM', KEYS[2], ARGV[1])
return 1
"""
_REQUEUE = """
if redis.call('HGET', KEYS[1], ARGV[1]) ~= ARGV[2] then return 0 end
if ARGV[4] ~= '' then
  local deadline = redis.call('ZSCORE', KEYS[2], ARGV[1])
  if not deadline or tonumber(deadline) > tonumber(ARGV[4]) then return 0 end
end
local ok, job = pcall(cjson.decode, ARGV[2])
local runkey = ok and type(job) == 'table' and type(job.org_id) == 'string' and type(job.run_id) == 'string' and (job.org_id .. ':' .. job.run_id) or nil
if runkey and redis.call('HGET', KEYS[4], runkey) == ARGV[1] then redis.call('HDEL', KEYS[4], runkey) end
redis.call('HDEL', KEYS[1], ARGV[1])
redis.call('ZREM', KEYS[2], ARGV[1])
redis.call('RPUSH', KEYS[3], ARGV[3])
return 1
"""
_RENEW = """
local deadline = redis.call('ZSCORE', KEYS[1], ARGV[1])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) + tonumber(clock[2]) / 1000000
if not deadline or tonumber(deadline) <= now then return 0 end
redis.call('ZADD', KEYS[1], now + tonumber(ARGV[2]), ARGV[1])
return 1
"""


def _receipt(token: str, payload: str) -> str:
    return json.dumps({"_queue_claim": token, "_queue_payload": payload})


def _unpack_receipt(raw: str) -> tuple[str | None, str]:
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("_queue_payload"), str):
            return data.get("_queue_claim"), data["_queue_payload"]
    except (ValueError, TypeError):
        pass
    return None, raw


def workflow_queue_lease_seconds() -> float:
    return max(3.0, float(getattr(get_settings(), "workflow_queue_lease_seconds", 60) or 60))


async def dequeue_workflow_run(timeout_seconds: int = 5) -> str | None:
    settings = get_settings()
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    if redis_url and is_queue_available():
        try:
            from redis.asyncio import from_url
            async with from_url(redis_url, decode_responses=True, **_ANSWERS_WITHIN) as client:
                stop = time.monotonic() + max(0, timeout_seconds)
                while True:
                    await _recover_expired_claims(client)
                    token = uuid.uuid4().hex
                    payload = await client.eval(_CLAIM, 9, *_TURN_KEYS, WORKFLOW_RUN_QUEUE, WORKFLOW_RUN_CLAIMS,
                                                WORKFLOW_RUN_LEASES, WORKFLOW_RUN_OWNERS,
                                                token, workflow_queue_lease_seconds())
                    if payload is not None:
                        return _receipt(token, str(payload))
                    if time.monotonic() >= stop:
                        return None
                    await asyncio.sleep(min(0.1, max(0, stop - time.monotonic())))
        except Exception as exc:  # noqa: BLE001
            logger.warning("workflow_queue_dequeue_failed error=%s", str(exc))
            if queue_fails_closed(settings):
                return None
    if queue_fails_closed(settings):
        return None
    try:
        return await asyncio.wait_for(_local_queue.get(), timeout=max(0.01, timeout_seconds))
    except TimeoutError:
        return None


async def waiting_runs() -> dict[str, Any] | None:
    """How many runs wait, how long the first of any workspace has, how many were given up and the last of those. None without
    Redis. It fails rather than wait for a Redis that doesn't answer."""
    redis_url = (getattr(get_settings(), "redis_url", "") or "").strip()
    if not redis_url:
        return None
    from redis.asyncio import from_url
    async with asyncio.timeout(20), from_url(redis_url, decode_responses=True, socket_connect_timeout=5, socket_timeout=5) as client:
        lists = [WORKFLOW_RUN_QUEUE] + [WORKFLOW_RUN_WAITING + org for round_ in (WORKFLOW_RUN_ROUND, WORKFLOW_RUN_NEXT_ROUND)
                                        for org in await client.zrange(round_, 0, -1)]
        async with client.pipeline(transaction=False) as pipe:
            pipe.llen(WORKFLOW_RUN_DEAD).lindex(WORKFLOW_RUN_DEAD, -1)
            for name in lists:
                pipe.llen(name).lindex(name, 0)
            given_up, last_given_up, *found = await pipe.execute()
    now, oldest = datetime.now(timezone.utc), 0.0
    for first in found[1::2]:
        job = parse_workflow_run_job(first) if first else None
        if job:
            oldest = max(oldest, (now - datetime.fromisoformat(job.enqueued_at)).total_seconds())
    return {"waiting": sum(found[::2]), "oldest_seconds": int(oldest), "given_up": given_up, "last_given_up": last_given_up}


async def return_waiting_runs_to_one_list() -> int:
    """Release rollback step: run once, after every process of this build has stopped and before the older one starts."""
    from redis.asyncio import from_url
    moved = 0
    async with from_url(get_settings().redis_url, decode_responses=True, **_ANSWERS_WITHIN) as client:
        while batch := int(await client.eval(_TO_ONE_LIST, 6, *_TURN_KEYS, WORKFLOW_RUN_QUEUE)):
            moved += batch
        await client.delete(WORKFLOW_RUN_ROUND_DONE)
    return moved


async def acknowledge_workflow_run(raw: str) -> None:
    token, payload = _unpack_receipt(raw)
    if not token:
        return  # local, explicitly non-durable development fallback
    from redis.asyncio import from_url
    async with from_url(get_settings().redis_url, decode_responses=True, **_ANSWERS_WITHIN) as client:
        await client.eval(_ACK, 3, WORKFLOW_RUN_CLAIMS, WORKFLOW_RUN_LEASES, WORKFLOW_RUN_OWNERS, token, payload)


async def renew_workflow_run_claim(raw: str) -> bool:
    token, _ = _unpack_receipt(raw)
    if not token:
        return True
    from redis.asyncio import from_url
    async with from_url(get_settings().redis_url, decode_responses=True, **_ANSWERS_WITHIN) as client:
        return bool(await client.eval(_RENEW, 1, WORKFLOW_RUN_LEASES, token, workflow_queue_lease_seconds()))


async def _recover_expired_claims(client: Any) -> None:
    seconds, micros = await client.time()
    now = seconds + micros / 1_000_000
    for token in await client.zrangebyscore(WORKFLOW_RUN_LEASES, "-inf", now, start=0, num=100):
        payload = await client.hget(WORKFLOW_RUN_CLAIMS, token)
        if payload is not None:
            await _requeue_claim(client, token, payload, expired_before=now)


def _bump_delivery_attempt(raw: str, *, max_attempts: int) -> tuple[str, bool]:
    """Increment delivery_attempt; return (payload, poisoned)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw, True
    if not isinstance(data, dict):
        return raw, True
    try:
        attempt = int(data.get("delivery_attempt") or 0) + 1
    except (TypeError, ValueError):
        return raw, True
    data["delivery_attempt"] = attempt
    payload = json.dumps(data)
    return payload, attempt >= max(1, max_attempts)


async def _requeue_claim(client: Any, token: str, payload: str, *, expired_before: float | None = None) -> None:
    maximum = int(getattr(get_settings(), "workflow_queue_max_delivery_attempts", 5) or 5)
    next_payload, poisoned = _bump_delivery_attempt(payload, max_attempts=maximum)
    destination = WORKFLOW_RUN_DEAD if poisoned else WORKFLOW_RUN_QUEUE
    await client.eval(_REQUEUE, 4, WORKFLOW_RUN_CLAIMS, WORKFLOW_RUN_LEASES, destination, WORKFLOW_RUN_OWNERS,
                      token, payload, next_payload, "" if expired_before is None else expired_before)


async def requeue_workflow_run(raw: str) -> None:
    token, payload = _unpack_receipt(raw)
    if not token:
        return
    from redis.asyncio import from_url
    async with from_url(get_settings().redis_url, decode_responses=True, **_ANSWERS_WITHIN) as client:
        await _requeue_claim(client, token, payload)


def parse_workflow_run_job(raw: str) -> WorkflowRunJob | None:
    try:
        _, payload = _unpack_receipt(raw)
        data = json.loads(payload)
        if isinstance(data, dict) and data.get("run_id"):
            return WorkflowRunJob(**data)
    except Exception:  # noqa: BLE001
        return None
    return None


@contextmanager
def workflow_run_claim(raw: str):
    token = _current_claim.set(raw)
    try:
        yield
    finally:
        _current_claim.reset(token)


def assert_current_workflow_claim_live() -> None:
    """Fence subsequent writes from a worker that lost ownership.

    The provider call already in flight is reconciled by the write ledger;
    this check prevents that old worker starting any further provider effects.
    """
    raw = _current_claim.get()
    if raw is None:
        return
    token, payload = _unpack_receipt(raw)
    if not token:
        return
    import redis
    settings = get_settings()
    if not bool(getattr(settings, "write_invoke_idempotency_enabled", False)):
        raise RuntimeError("Queued writes require write idempotency; write refused")
    with redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2) as client:
        clock = client.time()
        now = clock[0] + clock[1] / 1_000_000
        saved, expires = client.pipeline().hget(WORKFLOW_RUN_CLAIMS, token).zscore(WORKFLOW_RUN_LEASES, token).execute()
        if saved != payload or expires is None or expires <= now:
            raise RuntimeError("workflow queue claim lost; write refused")

    # A live Redis heartbeat is not permission to send after SQL recovery
    # parked or took ownership of the run. Check the SQL lease as well as
    # status: the recovered run may already have moved back to running.
    if getattr(settings, "workflow_orphan_recovery_enabled", False) is True:
        job = parse_workflow_run_job(raw)
        if job is None:
            raise RuntimeError("unparseable workflow claim; write refused")
        from app.workflows.repository import get_supabase_client

        database = get_supabase_client(settings)
        rows = (database.table("workflow_runs").select("status")
                .eq("id", job.run_id).eq("org_id", job.org_id).limit(1).execute().data or [])
        if len(rows) != 1 or rows[0].get("status") != "running":
            raise RuntimeError("workflow was parked or completed; write refused")
        active = database.rpc("graph_recovery_lease_active", {"p_run_id": job.run_id}).execute().data
        if active is not False:
            raise RuntimeError("SQL recovery ownership active or unknown; write refused")
