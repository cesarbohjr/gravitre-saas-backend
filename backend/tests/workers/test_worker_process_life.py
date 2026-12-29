"""The real worker process beside a stand-in for the API: replaced when it is killed, gone when the API is."""
from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("redis-server"), reason="needs redis-server")
API = """
import asyncio
from app.workers.isolated_workflow_supervisor import supervise_workflow_worker
asyncio.run(supervise_workflow_worker(restart_delay=1, on_started=lambda child: print("WORKER", child.pid, flush=True)))
"""


def alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def gone(pid: int, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not alive(pid)


@pytest.fixture()
def api(request):
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]
    stores = []

    def store():
        stores.append(subprocess.Popen(["redis-server", "--port", str(port), "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL))

    if getattr(request, "param", "redis up") == "redis up":
        store()
    env = {**os.environ, "APP_ENV": "test", "SUPABASE_URL": "http://127.0.0.1:9", "SUPABASE_ANON_KEY": "x", "SUPABASE_SERVICE_ROLE_KEY": "x",
           "SUPABASE_JWT_SECRET": "x", "REDIS_URL": f"redis://127.0.0.1:{port}/0", "WORKFLOW_WORKER_PROCESS_ISOLATION_ENABLED": "true"}
    one = subprocess.Popen([sys.executable, "-c", API], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def until(word: str) -> str:
        for line in one.stdout:
            if word in line:
                return line
        raise AssertionError(f"ended before {word}")

    one.until, one.store, one.redis = until, store, env["REDIS_URL"]
    try:
        yield one
    finally:
        one.kill()
        one.wait()
        for each in stores:
            each.terminate()
            each.wait()


def test_a_killed_worker_is_replaced_and_no_worker_outlives_the_api(api):
    first = int(api.until("WORKER").split()[1])
    api.until("child_ready")
    os.kill(first, signal.SIGKILL)
    second = int(api.until("WORKER").split()[1])
    api.until("child_ready")
    assert gone(first, 1) and alive(second) and api.poll() is None
    api.kill()
    assert gone(second, 3)


def test_a_worker_asked_to_stop_ends_by_itself(api):
    worker = int(api.until("WORKER").split()[1])
    api.until("child_ready")
    time.sleep(0.5)
    os.kill(worker, signal.SIGTERM)
    api.until("isolated_workflow_worker_stopped")
    assert gone(worker, 3)


@pytest.mark.parametrize("api", ["redis down"], indirect=True)
def test_a_worker_that_started_without_redis_takes_runs_once_it_is_back(api):
    import redis

    from app.workers import workflow_queue as wq

    api.until("agent execution queue unavailable")
    api.store()
    with redis.from_url(api.redis, decode_responses=True) as line:
        end = time.monotonic() + 25
        while time.monotonic() < end:
            try:
                if line.ping():
                    break
            except redis.ConnectionError:
                time.sleep(0.1)
        line.eval(wq._ENQUEUE, 6, *wq._TURN_KEYS, wq.WORKFLOW_RUN_QUEUE, '{"run_id": "r", "org_id": "o", "workflow_id": "w"}')
        while not line.hlen(wq.WORKFLOW_RUN_CLAIMS) and time.monotonic() < end:
            time.sleep(0.1)
        assert line.hlen(wq.WORKFLOW_RUN_CLAIMS) == 1


def test_a_stored_run_whose_answer_was_lost_is_not_also_run_here(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app.workers import workflow_dispatch, workflow_queue

    kept = []

    async def lost(job):
        kept.append(job)
        raise RuntimeError("the connection dropped before the answer")

    monkeypatch.setattr(workflow_dispatch, "enqueue_workflow_run", lost)
    monkeypatch.setattr(workflow_dispatch, "is_queue_available", lambda: True)
    monkeypatch.setattr(workflow_dispatch, "load_org_settings_and_region", lambda *_: ({}, "us"))
    settings = SimpleNamespace(workflow_queue_enabled=True, workflow_queue_fail_closed=False, workflow_worker_process_isolation_enabled=True)
    with pytest.raises(RuntimeError):
        asyncio.run(workflow_dispatch.try_enqueue_workflow_run(settings, None, org_id="o", workflow_id="w", run_id="r"))
    assert len(kept) == 1 and workflow_queue.queue_fails_closed(settings)


@pytest.mark.parametrize(("takes", "finishes"), [(2, True), (30, False)])
def test_a_stopping_worker_finishes_its_run_if_there_is_time(tmp_path, takes, finishes):
    """The real process and loop with a stand-in run. Asked to stop, it takes no other run; the parent waits ten seconds."""
    begun, done = tmp_path / "begun", tmp_path / "done"
    code = f"""
import time
from app.workers import workflow_worker as w, workflow_worker_process as p, workflow_queue as q
async def take(timeout_seconds): return q._receipt("t", "{{}}")
def run(_settings, _raw):
    open({str(begun)!r}, "a").write("x"); time.sleep({takes}); open({str(done)!r}, "a").write("x"); return True
w.dequeue_workflow_run, w.process_workflow_run_job = take, run
p.main()
"""
    parent = f"""
import asyncio, os, sys
from app.workers.isolated_workflow_supervisor import supervise_workflow_worker, stop_isolated_workflow_worker
async def main():
    task = asyncio.create_task(supervise_workflow_worker(command=(sys.executable, "-c", {code!r})))
    for _ in range(600):
        if os.path.exists({str(begun)!r}): break
        await asyncio.sleep(.05)
    await stop_isolated_workflow_worker(task)
asyncio.run(main())
"""
    env = {**os.environ, "APP_ENV": "test", "SUPABASE_URL": "http://127.0.0.1:9", "SUPABASE_ANON_KEY": "x", "SUPABASE_SERVICE_ROLE_KEY": "x",
           "SUPABASE_JWT_SECRET": "x", "REDIS_URL": "", "WORKFLOW_WORKER_PROCESS_ISOLATION_ENABLED": "true"}
    said = subprocess.run([sys.executable, "-c", parent], env=env, text=True, capture_output=True, timeout=60)
    assert said.returncode == 0 and begun.read_text() == "x" and done.exists() is finishes, said.stdout + said.stderr


def test_a_run_never_goes_into_a_list_that_only_the_api_can_see(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app.workers import workflow_queue as wq

    monkeypatch.setattr(wq, "get_settings", lambda: SimpleNamespace(redis_url="", workflow_worker_process_isolation_enabled=True))
    with pytest.raises(RuntimeError):
        asyncio.run(wq.enqueue_workflow_run("{}"))
