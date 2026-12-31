"""A connector that is down or stops answering: the reason a person is told, and whose change a read-back shows."""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.services import managed_service_desk_tools as desk
from app.services.outcome_reconciliation import ReconciliationResult
from app.services.pipecat_voice.voice_goal_readback import _run_line
from app.services.run_stop_reason import CHANGE_MADE, CHANGE_UNCONFIRMED, CONNECTOR_UNAVAILABLE, PARTLY_DONE, stop_reasons
from app.services.tool_types import ToolAuthExpiredError, ToolError, ToolValidationError

SENT = "2026-12-27T05:00:00+00:00"
BEFORE = {"status": 2, "updated_at": "2026-12-27T04:00:00Z"}
SEALED = {"ticket_id": 4242, "status": 4}


class _Table:
    def __init__(self, rows):
        self.rows = rows

    def __getattr__(self, name):
        def step(*args, **_kw):
            if name in ("eq", "in_"):
                key, want = args
                keep = want if name == "in_" else [want]
                return _Table([r for r in self.rows if r.get(key) in keep])
            return self
        return step

    def execute(self):
        return SimpleNamespace(data=self.rows)


def _db(receipts=(), steps=()):
    tables = {"write_invoke_idempotency": list(receipts), "workflow_steps": list(steps)}
    return SimpleNamespace(table=lambda name: _Table(tables[name]))


def _receipt(status, sent=SENT, **more):
    return {"org_id": "o", "authority_run_id": "r", "status": status, "dispatch_committed_at": sent, **more}


def _step(code):
    return {"org_id": "o", "run_id": "r", "status": "failed", "error_code": code}


@pytest.mark.parametrize("status,receipts,steps,reason", [
    ("failed", [], [_step("connector_unavailable")], CONNECTOR_UNAVAILABLE),
    ("failed", [], [_step("connector_not_connected")], "connector_not_connected"),
    ("failed", [], [_step("connector_not_connected"), _step("connector_unavailable")], None),
    ("failed", [_receipt("completed")], [_step("connector_not_connected")], None),
    # A refusal just before sending leaves a claim that was never sent.
    ("failed", [_receipt("uncertain", None)], [_step("connector_unavailable")], CONNECTOR_UNAVAILABLE),
    ("verification_inconclusive", [_receipt("uncertain")], [_step("outcome_uncertain")], CHANGE_UNCONFIRMED),
    # A run flagged after a crash, its write never settled.
    ("flagged_for_review", [_receipt("in_progress")], [], CHANGE_UNCONFIRMED),
    # One change was made before the app went away: "before changing anything" would be false.
    ("failed", [_receipt("completed")], [_step("connector_unavailable")], None),
    ("failed", [_receipt("completed"), _receipt("uncertain")], [_step("outcome_uncertain")], CHANGE_UNCONFIRMED),
    ("failed", [], [_step("connector_unavailable"), _step("step_failed")], None),
    # An analysis the run may carry on without never ends it, so it isn't why this one stopped.
    ("failed", [], [_step("agent_analysis_optional"), _step("connector_unavailable")], CONNECTOR_UNAVAILABLE),
    ("failed", [], [_step("step_failed")], None),
    # Some changes were made before it stopped, with or without a receipt. An unsettled write still comes first.
    ("partial_success", [], [_step("connector_unavailable")], PARTLY_DONE),
    ("partial_success", [_receipt("completed")], [_step("connector_unavailable")], PARTLY_DONE),
    ("cancelled", [_receipt("completed")], [], CHANGE_MADE),
    ("cancelled", [_receipt("in_progress")], [], CHANGE_UNCONFIRMED),
    ("cancelled", [_receipt("failed")], [], None),
    ("cancelled", [], [], None),
    ("partial_success", [_receipt("completed"), _receipt("uncertain")], [_step("outcome_uncertain")], CHANGE_UNCONFIRMED),
    # Still running or finished: nothing to explain, whatever its receipts say.
    ("running", [_receipt("in_progress")], [], None),
    ("completed", [_receipt("uncertain")], [], None),
    # Another workspace's rows are never read.
    ("failed", [_receipt("uncertain", org_id="other")], [], None),
])
def test_a_stopped_run_has_one_reason_from_its_durable_rows(status, receipts, steps, reason):
    got = stop_reasons(_db(receipts, steps), "o", {"r": status})
    assert (got.get("r") or {}).get("reason") == reason


def test_a_failed_read_leaves_the_reason_out_and_the_run_in():
    def down(_name):
        raise RuntimeError("database away")

    assert stop_reasons(SimpleNamespace(table=down), "o", {"r": "failed"}) == {}


def test_a_step_that_could_not_run_says_nothing_about_other_steps():
    from app.services.run_stop_reason import STEP_NOT_CONNECTED, STEP_UNAVAILABLE

    for line in (STEP_UNAVAILABLE, STEP_NOT_CONNECTED):
        assert "chang" not in line and "nothing" not in line.lower()


@pytest.mark.parametrize("reason,code,said", [
    ("connector_unavailable", "connector_unavailable", "wasn't available"),
    ("auth_expired", "connector_not_connected", "Reconnect"),
    ("connector_not_connected", "connector_not_connected", "Reconnect"),
    ("rate_limited", None, None), (None, None, None),
])
def test_a_step_says_why_its_app_could_not_be_used(reason, code, said):
    from app.services.run_stop_reason import step_stop

    stop = step_stop(reason)
    assert stop is None if said is None else (stop[0] == code and said in stop[1])


def test_an_app_that_is_down_still_lets_a_read_use_another_app():
    from app.services.capability_availability import classify_failure

    assert classify_failure(ToolError("freshservice could not be reached", code="connector_unavailable")) == "unhealthy"
    assert classify_failure(ToolAuthExpiredError("refused")) == "auth_expired"


def test_voice_says_a_partly_done_run_was_partly_done():
    message = stop_reasons(_db([_receipt("completed")]), "o", {"r": "partial_success"})["r"]["message"]
    said = _run_line({"status": "partial_success", "approvalStatus": "approved", "stopReason": {"message": message}})
    assert said == f"Its latest run was approved but didn't finish. {message}" and "Part of this run was done" in said


def test_asking_for_failed_runs_includes_the_partly_done_ones(monkeypatch):
    from app.services import assistant_tools

    runs = [{"id": s, "org_id": "o", "status": s, "environment": "production"} for s in ("failed", "partial_success", "completed")]
    db = _db()
    table = db.table
    db.table = lambda name: _Table(runs) if name == "workflow_runs" else table(name)
    monkeypatch.setattr(assistant_tools, "get_supabase_client", lambda _settings: db)
    listed = assistant_tools.tool_workflow_runs("o", None, status_filter="failed")["runs"]
    assert [(r["status"], bool(r["stopReason"])) for r in listed] == [("failed", False), ("partial_success", True)]
    assert {r["status"] for r in assistant_tools.tool_workflow_runs("o", None)["runs"]} == {"failed", "partial_success", "completed"}


def test_voice_says_cores_sentence():
    message = stop_reasons(_db([_receipt("uncertain")]), "o", {"r": "failed"})["r"]["message"]
    run = {"status": "failed", "approvalStatus": "approved", "stopReason": {"reason": "x", "message": message}}
    assert _run_line(run) == f"Its latest run was approved but didn't finish. {message}"
    assert "may or may not have been made" in message


@pytest.mark.parametrize("answered,confirm,state", [(False, True, "unknown"), (False, False, "unknown"), (True, True, "applied")])
def test_a_ticket_that_holds_the_value_is_credited_only_when_the_app_answered(monkeypatch, answered, confirm, state):
    from app.services import outcome_reconciliation

    monkeypatch.setattr(outcome_reconciliation, "_reconcile_by_id", lambda *_a, **_k: ReconciliationResult(
        "applied", "requested_values_present", "4242", "freshservice.tickets.get", {"verified": True}))
    got = outcome_reconciliation.reconcile_uncertain_write(
        ctx=SimpleNamespace(connector_id="c"), invoke_action="freshservice.tickets.update_status", args=SEALED,
        confirm_sealed_values=confirm, answered=answered)
    assert (got.state, got.detail) == (state, "requested_values_present" if answered else "change_not_attributable")
    assert got.evidence["verified"] is answered  # Nothing further on can settle from it either.


@pytest.mark.parametrize("bound", [{}, {"_approved_measurement_source": {"environment": "production", "connector_id": "c", "observed_before": BEFORE}}])
def test_recovery_leaves_a_matching_ticket_unconfirmed(monkeypatch, bound):
    """However soon after the write the ticket changed: the ticket doesn't say which request changed it."""
    from app.services import outcome_reconciliation, stale_run_recovery

    seen = []

    def readback(_ctx, _vendor, _resource, _action, _record, args, **_k):
        seen.append(args)
        return ReconciliationResult("applied", "requested_values_present", "4242", "freshservice.tickets.get", {"verified": True})

    monkeypatch.setattr(outcome_reconciliation, "_reconcile_by_id", readback)
    monkeypatch.setattr("app.services.tool_service.tool_context_from_step", lambda ctx: SimpleNamespace(connector_id="c"))
    receipt = {"connector_id": "c", "invoke_action": "freshservice.tickets.update_status", "dispatch_committed_at": SENT,
               "original_args": {**SEALED, "connector_id": "c", **bound}}
    got = stale_run_recovery._reconcile_from_recovery_context(
        {"id": "r", "org_id": "o", "environment": "production"}, {"step_type": "invoke_tool"}, receipt, None, None)
    assert (got.state, got.detail) == ("unknown", "change_not_attributable")
    assert seen == [{**SEALED, "connector_id": "c"}]  # Read once; the bound source is never sent as an argument.


def _answer(status):
    request = httpx.Request("GET", "http://nango.test/x")
    return httpx.Response(status, request=request, json={})


@pytest.mark.parametrize("method,status,error,code", [
    ("GET", 503, ToolError, "connector_unavailable"),
    ("GET", 404, ToolValidationError, "validation_error"),
    ("GET", 401, ToolAuthExpiredError, "auth_expired"),
    # The provider may have applied a write before it failed: never called unavailable.
    ("PUT", 503, ToolValidationError, "validation_error"),
])
def test_a_provider_that_is_down_is_told_apart_from_one_that_refuses(monkeypatch, method, status, error, code):
    monkeypatch.setattr(desk, "proxy_request", lambda *_a, **_k: _answer(status))
    with pytest.raises(error) as got:
        desk._proxy_json(SimpleNamespace(settings=None), vendor="freshservice", connection_id="c", integration_id="i",
                         method=method, endpoint="/x")
    assert got.value.code == code


@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_no_answer_is_unavailable_for_a_read_and_open_for_a_write(monkeypatch, method, failure):
    def fail(*_a, **_k):
        raise failure

    monkeypatch.setattr(desk, "proxy_request", fail)
    with pytest.raises(ToolError) as got:
        desk._proxy_json(SimpleNamespace(settings=None), vendor="freshservice", connection_id="c", integration_id="i",
                         method=method, endpoint="/x")
    assert (got.value.code == "connector_unavailable") is (method == "GET")


@pytest.mark.parametrize("failure,code", [
    (httpx.HTTPStatusError("down", request=_answer(503).request, response=_answer(503)), "connector_unavailable"),
    (httpx.ConnectError("refused"), "connector_unavailable"),
    (httpx.HTTPStatusError("gone", request=_answer(404).request, response=_answer(404)), "auth_expired"),
    (ValueError("Managed connection ownership could not be verified"), "auth_expired"),
])
def test_the_connection_check_says_down_only_when_it_is_down(monkeypatch, failure, code):
    def fail(*_a, **_k):
        raise failure

    monkeypatch.setattr(desk, "_managed_connector_row", lambda *_a: ({"id": "c"}, "c", {}, "conn", "i"))
    monkeypatch.setattr(desk, "enforce_rate_limit", lambda *_a: None)
    monkeypatch.setattr(desk, "scoped_connection", fail)
    with pytest.raises(ToolError) as got:
        desk._managed_connection(SimpleNamespace(client=None, org_id="o", settings=None), "freshservice", {})
    assert got.value.code == code


@pytest.mark.parametrize("code,refused", [
    ("connector_unavailable", True), ("auth_expired", False), ("connector_not_connected", False), ("validation_error", False),
])
def test_an_app_that_is_away_at_the_last_check_is_refused_as_unavailable(code, refused):
    if not refused:
        assert desk._refuse_unavailable(ToolError("x", code=code)) is None
        return
    with pytest.raises(ToolValidationError) as got:
        desk._refuse_unavailable(ToolError("x", code=code))
    assert got.value.code == "connector_unavailable" and "nothing was sent" in str(got.value)
