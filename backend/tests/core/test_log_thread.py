"""Writing the log must not hold whoever logs, and no line may be lost, doubled or changed."""
import io
import json
import logging
import os
import subprocess
import sys
import threading
import time

import pytest

from app.core.logging import JSONFormatter, write_logs_from_their_own_thread


class SlowDisk(io.StringIO):
    def __init__(self, seconds: float) -> None:
        super().__init__()
        self.seconds, self.by = seconds, set()

    def write(self, text: str) -> int:
        time.sleep(self.seconds)
        self.by.add(threading.current_thread())
        return super().write(text)


@pytest.fixture()
def log_to():
    root, before = logging.getLogger(), list(logging.getLogger().handlers)

    def use(disk):
        handler = logging.StreamHandler(disk)
        handler.setFormatter(JSONFormatter())
        root.handlers = [handler]
        return logging.getLogger("t")
    yield use
    root.handlers = before


def lines(disk) -> list[dict]:
    return [json.loads(line) for line in disk.getvalue().splitlines()]


def test_a_slow_disk_does_not_hold_the_caller_and_loses_nothing(log_to):
    disk = SlowDisk(0.02)
    log = log_to(disk)
    stop = write_logs_from_their_own_thread()
    began = time.perf_counter()
    for i in range(20):
        log.warning("line %s", i, extra={"org_id": f"o{i}"})
    took = time.perf_counter() - began
    stop()
    assert took < 0.1  # Written here it takes at least 0.4 s.
    assert [(x["message"], x["org_id"]) for x in lines(disk)] == [(f"line {i}", f"o{i}") for i in range(20)]
    assert threading.main_thread() not in disk.by
    log.warning("after")  # Straight to the disk again.
    assert lines(disk)[-1]["message"] == "after" and threading.main_thread() in disk.by


def test_values_are_those_of_the_moment_and_the_exception_is_kept(log_to):
    disk = SlowDisk(0.01)
    log = log_to(disk)
    stop, state = write_logs_from_their_own_thread(), {"n": 1}
    try:
        raise ValueError("why")
    except ValueError:
        log.exception("state %s", state)
    state["n"] = 2
    stop()
    [line] = lines(disk)
    assert line["message"] == "state {'n': 1}" and "ValueError: why" in line["exception"]


def test_a_full_queue_writes_directly_instead_of_dropping(log_to):
    disk = SlowDisk(0.005)
    log = log_to(disk)
    stop = write_logs_from_their_own_thread(waiting=2)
    for i in range(30):
        log.warning("%s", i)
    stop()
    assert sorted(int(x["message"]) for x in lines(disk)) == list(range(30))


def test_an_exit_without_shutdown_still_writes_the_last_lines():
    code = ("import logging,sys;from app.core.logging import *;setup_logging('INFO');write_logs_from_their_own_thread();"
            "[logging.getLogger('t').info('line %s', i) for i in range(500)];sys.exit(3)")
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 3 and ran.stdout.count(" line ") == 500


def test_the_api_starts_and_stops_it():
    import inspect

    from app import main
    source = inspect.getsource(main.lifespan)
    assert source.index("write_logs_from_their_own_thread()") < source.index("            yield\n") < source.index("stop_log_thread()")


@pytest.mark.parametrize("waiting", [10_000, 1])
def test_memory_cleanup_that_logs_never_locks_the_process(waiting):
    """asyncio logs a failed task nobody awaited from its finalizer, which cleanup may run inside our own handover (review 98)."""
    code = f"""
import asyncio, gc, logging, threading, time
from app.core.logging import *
setup_logging("INFO"); stop = write_logs_from_their_own_thread({waiting}); log = logging.getLogger("t"); gc.set_threshold(20, 2, 2)
async def fail(): raise ValueError("x")
class Loud:
    def __init__(self): self.me = self
    def __del__(self): log.warning("from a finalizer")
async def main():
    until = time.time() + 4
    while time.time() < until:
        asyncio.create_task(fail()); Loud()
        for i in range(5): log.info("line %s", i)
        await asyncio.sleep(0)
def other():
    until = time.time() + 4
    while time.time() < until: Loud(); log.info("other")
t = threading.Thread(target=other); t.start(); asyncio.run(main()); t.join(); stop(); print("FINISHED", flush=True)
"""
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=45)
    assert ran.returncode == 0 and "FINISHED" in ran.stdout and "from a finalizer" in ran.stdout


def test_the_record_is_unchanged_for_whoever_reads_it_next(log_to):
    log, seen = log_to(SlowDisk(0)), []

    class ErrorReporting(logging.Handler):
        def emit(self, record):
            seen.append((record.msg, record.args))
    stop = write_logs_from_their_own_thread()
    logging.getLogger().addHandler(ErrorReporting())
    log.warning("line %s", 0)
    stop()
    assert seen == [("line %s", (0,))]


def test_a_line_carries_the_time_of_the_event(log_to):
    from datetime import datetime
    disk = SlowDisk(0.05)
    log = log_to(disk)
    stop, began = write_logs_from_their_own_thread(), time.time()
    for i in range(10):
        log.warning("%s", i)
    logged = time.time()
    stop()
    assert all(began - 0.01 <= datetime.fromisoformat(x["timestamp"]).timestamp() <= logged + 0.01 for x in lines(disk))


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork here")
def test_a_forked_child_still_logs():
    code = ("import logging,os;from app.core.logging import *;setup_logging('INFO');write_logs_from_their_own_thread();pid=os.fork();"
            "logging.getLogger('t').info('from the %s','parent' if pid else 'child');"
            "os.waitpid(pid,0) if pid else os._exit(0)")
    ran = subprocess.run([sys.executable, "-W", "ignore", "-c", code], capture_output=True, text=True, timeout=30)
    assert "from the child" in ran.stdout and "from the parent" in ran.stdout
