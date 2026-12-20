"""Gate 4 observer: read-only and no new client, in-process and across restarts.

Reruns the two signed-Goal deadline observer tests with ``deadline_observer_guard`` active,
including in every restart subprocess. Their behaviour is asserted by the original tests;
this file adds that, during any observer call, every statement is a SELECT and no client
factory or new database connection is used.
"""
import subprocess

from tests.db import deadline_observer_guard as guard
from tests.db import test_workflow_deadline_pg as base
from tests.db.pg_harness import requires_pg
from tests.db.test_installed_sla_rescue_pg import pack_definition  # noqa: F401  (autouse fixture)

pytestmark = requires_pg


def _guarded(monkeypatch, tmp_path):
    log = str(tmp_path / "observer-guard.jsonl")
    guard.install(log, monkeypatch.setattr)
    original_run = subprocess.run

    def run(args, *rest, **kwargs):
        args = list(args)
        if len(args) > 2 and args[1] == "-c" and "_observer" in args[2]:
            args[2] = guard.child_prelude(log) + args[2]
        return original_run(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    return log


def _assert_read_only(log, *, processes):
    events = guard.read(log)
    violations = [e for e in events if e["kind"] in {"write", "factory", "connection"}]
    assert not violations, violations[:5]
    entered = {e["pid"] for e in events if e["kind"] == "enter"}
    assert len(entered) >= processes, "guard did not observe every observer process"
    assert any(e["kind"] == "select" for e in events), "guard saw no observer reads"


def test_prestart_observer_only_reads(monkeypatch, tmp_path):
    log = _guarded(monkeypatch, tmp_path)
    base.test_signed_goal_prestart_abstention_and_terminal_timing(monkeypatch)
    _assert_read_only(log, processes=1)


def test_restarted_observer_only_reads(monkeypatch, tmp_path):
    log = _guarded(monkeypatch, tmp_path)
    base.test_signed_goal_observer_process_restart(monkeypatch)
    _assert_read_only(log, processes=4)


def test_select_shaped_writes_are_not_reads():
    from tests.db.deadline_observer_guard import is_read

    assert is_read('SELECT "id", "settings" FROM "organizations" WHERE "id" = %s')
    assert is_read("SELECT to_jsonb(e.*) FROM audit_events e WHERE action=%s")
    for text in (
        'SELECT to_jsonb(e) FROM public."claim_objective_run"(p_run_id => %s) e',
        'SELECT public."commit_run_write_dispatch"(p_id => %s)',
        "SELECT set_config('request.jwt.claim.role', 'service_role', true)",
        "SELECT nextval('audit_seq')",
        "SELECT pg_advisory_xact_lock(1)",
        'SELECT "id" FROM "workflow_runs" WHERE "id" = %s FOR UPDATE',
        "WITH x AS (DELETE FROM goals RETURNING id) SELECT * FROM x",
        "UPDATE organizations SET name=name",
    ):
        assert not is_read(text), text
