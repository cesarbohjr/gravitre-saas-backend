"""A second API process answers requests only: no background job, and no queue worker, starts in it."""
import ast
import inspect
from types import SimpleNamespace

import pytest

from app import main
from app.schedulers.startup_plan import jobs_run_here, refuse_unsafe_second_process
from app.workers.workflow_queue import queue_fails_closed


@pytest.mark.parametrize("said, here", [(None, True), ("on", True), ("", True), ("off", False), ("FALSE", False), ("0", False)])
def test_the_jobs_run_unless_told_otherwise(monkeypatch, said, here):
    monkeypatch.delenv("GRAVITRE_BACKGROUND_JOBS", raising=False)
    if said is not None:
        monkeypatch.setenv("GRAVITRE_BACKGROUND_JOBS", said)
    assert jobs_run_here() is here
    # A run queued by a process without a worker must not fall back to a list nobody reads.
    off = SimpleNamespace(workflow_queue_fail_closed=False, workflow_worker_process_isolation_enabled=False)
    assert queue_fails_closed(off) is not here


def test_a_misspelt_off_is_not_taken_for_on(monkeypatch):
    monkeypatch.setenv("GRAVITRE_BACKGROUND_JOBS", "of")
    with pytest.raises(ValueError):
        jobs_run_here()


@pytest.mark.parametrize("redis, atomic, missing", [("", True, "REDIS_URL"), ("redis://x", False, "USAGE_ATOMIC_ENABLED"),
                                                    ("", False, "REDIS_URL and USAGE_ATOMIC_ENABLED")])
def test_a_second_process_needs_what_two_must_share(redis, atomic, missing):
    with pytest.raises(RuntimeError, match=missing):
        refuse_unsafe_second_process(SimpleNamespace(redis_url=redis, usage_atomic_enabled=atomic))
    refuse_unsafe_second_process(SimpleNamespace(redis_url="redis://x", usage_atomic_enabled=True))


def test_no_job_starts_without_asking_whether_it_runs_here():
    tree = ast.parse(inspect.getsource(main.lifespan))
    guarded = {id(call) for test in ast.walk(tree) if isinstance(test, (ast.IfExp, ast.If)) and "here" in ast.unparse(test.test)
               for call in ast.walk(test) if isinstance(call, ast.Call)}
    starts = [c for c in ast.walk(tree) if isinstance(c, ast.Call) and getattr(c.func, "id", "").startswith("start_")]
    loose = {c.func.id for c in starts if id(c) not in guarded}
    assert len(starts) > 25
    assert loose == {"start_startup_schema_check", "start_access_news"}  # One look at the tables, and what every process must hear.
