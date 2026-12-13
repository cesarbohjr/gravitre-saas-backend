"""Nexus N4 finding: a cancel that lands after the last approval read is not fenced at dispatch commit.

``agent_interrupt_service`` cancels a run by setting ``workflow_runs.status='cancelled'`` and leaves
``approval_status`` as it was. ``commit_run_write_dispatch`` (20261128150000) re-checks only
``approval_status`` under its row lock, so a cancellation committed between the worker's last
approval read and the dispatch commit still sends the write. Same real worker, RPCs and independent
receiver as the revocation proof in test_autonomous_full_dispatcher_pg.

Marked strict xfail: it documents the gap. When the commit fence also refuses cancelled runs this
test passes and the marker must be removed.
"""
from __future__ import annotations

import pytest

from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_autonomous_full_dispatcher_pg import (
    ATOMIC, AUTH_ROLE_SQL, BOOT, CONTEXT, DISPATCH, GRANTS, MIGRATION, RUN, IndependentFixture, _start,
)

pytestmark = requires_pg


@pytest.mark.xfail(strict=True, reason="N4 gap: commit_run_write_dispatch does not refuse a cancelled run")
def test_cancel_after_last_approval_read_never_dispatches(tmp_path):
    with pg_cluster(BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text(),
                    AUTH_ROLE_SQL, CONTEXT.read_text(), DISPATCH.read_text(),
                    "ALTER TABLE public.workflow_runs ADD COLUMN status text NOT NULL DEFAULT 'running';") as pg:
        receiver = IndependentFixture(tmp_path / "cancel-after-read.sqlite3", b"<h1>isolated</h1>",
                                      capability="autonomous-full-dispatcher")
        marker = tmp_path / "cancel-after-read-marker"
        worker = _start(pg, receiver.origin, "cancel_after_read", marker)
        try:
            _, stderr = worker.communicate(timeout=20)
            assert marker.exists(), "did not reach the prepared claim interleaving: " + stderr[-1500:]
            assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{RUN}'") == "cancelled"
            assert receiver.writes == 0, "a cancelled run's write reached the independent provider receiver"
            assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency "
                            "WHERE dispatch_committed_at IS NOT NULL") == "0"
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate(timeout=5)
            receiver.close()
