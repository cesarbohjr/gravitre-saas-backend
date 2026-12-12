"""Read-only attempt disposition: only a replaced attempt in a finished run reads as interrupted."""
from __future__ import annotations

from app.services.run_observability_service import build_run_observability
from app.workflows.step_attempts import attempt_fields, interrupted_attempts


def _row(row_id, status, started, step_id="write-1"):
    return {"id": row_id, "step_id": step_id, "status": status, "started_at": started, "step_type": "invoke_tool"}


KILLED = _row("a", "running", "2026-12-12T20:00:00+00:00")
SETTLED = _row("b", "completed", "2026-12-12T20:05:00+00:00")


def test_replaced_attempt_in_a_finished_run_is_interrupted():
    assert interrupted_attempts("completed", [KILLED, SETTLED]) == {"a": "b"}
    assert attempt_fields("a", {"a": "b"}) == {"attemptDisposition": "interrupted", "supersededBy": "b"}
    assert attempt_fields("b", {"a": "b"}) == {"attemptDisposition": None, "supersededBy": None}


def test_latest_terminal_attempt_is_the_replacement():
    replay = _row("c", "completed", "2026-12-12T20:09:00+00:00")
    assert interrupted_attempts("completed", [KILLED, SETTLED, replay]) == {"a": "c"}
    failed_retry = _row("b", "failed", "2026-12-12T20:05:00+00:00")
    assert interrupted_attempts("failed", [KILLED, failed_retry]) == {"a": "b"}


def test_a_genuinely_running_step_is_never_relabeled():
    # The run is still going: its running step may really be running.
    assert interrupted_attempts("running", [KILLED, SETTLED]) == {}
    # No later attempt of the same step.
    assert interrupted_attempts("completed", [KILLED]) == {}
    assert interrupted_attempts("completed", [KILLED, _row("b", "completed", "2026-12-12T20:05:00+00:00",
                                                             step_id="other")]) == {}
    # The other attempt started earlier, or has not finished.
    assert interrupted_attempts("completed", [KILLED, _row("b", "completed", "2026-12-12T19:55:00+00:00")]) == {}
    assert interrupted_attempts("completed", [KILLED, _row("b", "running", "2026-12-12T20:05:00+00:00")]) == {}
    # Without a start time there is no ordering evidence.
    assert interrupted_attempts("completed", [_row("a", "running", None), SETTLED]) == {}
    assert interrupted_attempts("completed", [_row("a", "running", "not a time"), SETTLED]) == {}


def test_observability_replay_carries_the_disposition_without_changing_status():
    class Empty:
        def table(self, _name):
            raise RuntimeError("no stores in this test")

    run = {"id": "run-1", "status": "completed", "parameters": {}, "definition_snapshot": {}}
    replay = build_run_observability(Empty(), org_id="org", run_payload=run, steps=[KILLED, SETTLED])["replay"]
    steps = {r["id"]: r for r in replay if r["kind"] == "step"}
    assert (steps["a"]["status"], steps["a"]["attemptDisposition"], steps["a"]["supersededBy"]) == (
        "running", "interrupted", "b")
    assert (steps["b"]["status"], steps["b"]["attemptDisposition"], steps["b"]["supersededBy"]) == (
        "completed", None, None)
