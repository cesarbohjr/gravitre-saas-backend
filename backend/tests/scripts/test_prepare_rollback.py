"""scripts/release/prepare_rollback.py: what it finds, how it ends it, and that it refuses when anything is left.

The whole of it, between two real builds on a real database and queue, is scripts/ci/m2/staging_rollback.py.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

FILE = Path(__file__).resolve().parents[3] / "scripts/release/prepare_rollback.py"


@pytest.fixture
def tool(monkeypatch):
    spec = importlib.util.spec_from_file_location("prepare_rollback", FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    return module


class Table:
    """Takes one update and remembers it."""

    def __init__(self):
        self.saved = None

    def table(self, _name):
        return self

    def update(self, row):
        self.saved = row
        return self

    def eq(self, *_a):
        return self

    def execute(self):
        return SimpleNamespace(data=[{}])


@pytest.fixture
def noted(tool, monkeypatch):
    seen = []
    monkeypatch.setattr(tool, "audit", lambda _c, _org, kind, row_id, **detail: seen.append((kind, row_id, detail)))
    return seen


@pytest.mark.parametrize(("name", "expected"), [("staging", True), ("production", False), ("default", False), (None, False), ("", False)])
def test_production_the_older_name_for_it_and_no_name_are_left_alone(tool, name, expected):
    assert tool.elsewhere(name) is expected


def test_staging_notes_go_with_whatever_waits_in_them_and_what_is_about_the_person_stays(tool, noted):
    client = Table()
    tool.end_conversation(client, {"id": "c", "org_id": "o", "task_state": {
        "environment_name": "staging", "pending_task": {"status": "awaiting_confirm", "environment_name": "staging"}, "offered_action": {"environment_name": "staging"},
        "current_plan": {"steps": 2}, "preferred_tone": "short", "task_revision": 7, "pending_on_hold": True, "pending_on_hold_task": {"environment_name": "staging"}}})
    notes = client.saved["task_state"]
    assert notes["pending_task"] is None and notes["offered_action"] is None and notes["current_plan"] is None and notes["environment_name"] is None
    assert notes["preferred_tone"] == "short" and notes["task_revision"] == 7 and "pending_on_hold_task" not in notes
    assert noted == [("conversation", "c", {"waited_as": ["awaiting_confirm", None], "reason": tool.WHY})]


def test_what_waits_in_production_stays_when_only_part_of_the_chat_is_from_staging(tool, noted):
    client, waits = Table(), {"status": "awaiting_confirm", "environment_name": "production"}
    tool.end_conversation(client, {"id": "c", "org_id": "o", "task_state": {
        "environment_name": "production", "pending_task": waits, "offered_action": {"environment_name": "staging"}, "current_plan": {"steps": 2}}})
    assert client.saved["task_state"] == {"environment_name": "production", "pending_task": waits, "offered_action": None, "current_plan": {"steps": 2}}


def test_a_finished_result_can_be_read_but_no_longer_sent(tool, noted, monkeypatch):
    from app.operators.agent_jobs import delivery_block_reason
    from app.services import approval_record_service

    told = []
    monkeypatch.setattr(approval_record_service, "finalize_contract_approval", lambda *_a, **k: told.append(k["agent_job_id"]))
    client, job = Table(), {"id": "j", "org_id": "o", "status": "completed", "result": {"approval_status": "approved", "answer": "Summary", "push_status": "sent"}}
    assert delivery_block_reason(job) is None and tool.deliverable(job)
    tool.end_assignment(client, job)
    closed = {**job, "result": client.saved["result"]}
    assert closed["result"]["answer"] == "Summary" and closed["result"]["before_rollback"] == {"approval_status": "approved", "push_status": "sent"}
    assert delivery_block_reason(closed) and not tool.deliverable(closed) and told == []  # The approval a person gave stays on record.


def test_what_cannot_be_written_down_is_not_done(tool, monkeypatch):
    from app.workflows import audit

    monkeypatch.setattr(audit, "write_audit_event", lambda *_a, **_k: False)
    client = Table()
    with pytest.raises(RuntimeError):
        tool.end_schedule(client, {"id": "s", "org_id": "o"})
    assert client.saved is None


def kinds(tool, monkeypatch, find, end):
    monkeypatch.setattr(tool, "FOUND", {"things": find})
    monkeypatch.setattr(tool, "ENDED", {"things": end})


def test_one_that_cannot_be_ended_keeps_it_from_being_clear_and_does_not_stop_the_others(tool, monkeypatch):
    there = [1, 2, 3]

    def end(_client, thing):
        if thing == 1:
            raise ValueError
        there.remove(thing)

    kinds(tool, monkeypatch, lambda _c: list(there), end)
    result = tool.close(None)
    assert result == {"found": {"things": 3}, "left": {"things": 1}, "problems": ["things: ValueError"], "clear": False}


def test_something_that_comes_back_means_a_server_is_still_running(tool, monkeypatch):
    there = [1]
    kinds(tool, monkeypatch, lambda _c: list(there), lambda _c, thing: there.remove(thing))
    monkeypatch.setattr(tool.time, "sleep", lambda _s: there.append(2))
    assert tool.close(None)["clear"] is False


@pytest.mark.parametrize("clear", [True, False])
def test_the_queue_moves_only_when_it_is_clear(tool, monkeypatch, capsys, clear):
    from app import config
    from app.workers import workflow_queue
    from app.workflows import repository

    moved = []

    async def move():
        moved.append(1)
        return 4

    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(redis_url="redis://nowhere"))
    monkeypatch.setattr(repository, "get_supabase_client", lambda _s: None)
    monkeypatch.setattr(workflow_queue, "return_waiting_runs_to_one_list", move)
    monkeypatch.setattr(tool, "close", lambda _c: {"clear": clear})
    monkeypatch.setattr("sys.argv", ["prepare_rollback.py", "--servers-stopped"])
    assert tool.main() == (0 if clear else 1) and len(moved) == clear
    said = capsys.readouterr().out
    assert json.loads(said.splitlines()[0].removeprefix("ROLLBACK ")) == {"clear": clear, **({"queued_runs_moved": 4} if clear else {})}
    assert ("NOT CLEAR" in said) is not clear


def test_it_does_nothing_until_it_is_told_the_servers_have_stopped(tool, monkeypatch):
    monkeypatch.setattr("sys.argv", ["prepare_rollback.py"])
    with pytest.raises(SystemExit):
        tool.main()


def test_without_a_queue_to_look_in_it_is_not_clear(tool, monkeypatch, capsys):
    from app import config

    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(redis_url=""))
    monkeypatch.setattr("sys.argv", ["prepare_rollback.py", "--servers-stopped"])
    assert tool.main() == 1 and "NOT CLEAR" in capsys.readouterr().out


class Tables(Table):
    """Answers each table's reads with its own rows, and remembers what was saved where."""

    def __init__(self, **rows):
        super().__init__()
        self.rows, self.now, self.saves = rows, None, []

    def table(self, name):
        self.now, self.reading = name, True
        return self

    def update(self, row):
        self.reading = False
        self.saves.append((self.now, row))
        return self

    insert = update

    def delete(self):
        return self.update(None)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: self

    def execute(self):
        return SimpleNamespace(data=list(self.rows.get(self.now, [])) if self.reading else [{"id": "x"}])


@pytest.mark.parametrize("waits", [*({"status": s} for s in ("executing", "running", "awaiting_reconciliation", "outcome_uncertain", "verifying", "awaiting_step_confirm", "a_new_word")), {"status": "awaiting_confirm", "main_call_started_at": "2026-12-31T00:00:00Z"},
                                   {"status": "cancelled", "lifecycle": "OUTCOME_UNCERTAIN"}, {"status": "completed", "lifecycle": "VERIFYING"},
                                   {"status": "awaiting_confirm", "last_error": "One change was made. Please try again.", "error_code": None}])
def test_a_chat_change_that_had_begun_is_told_in_the_chat_and_never_called_not_sent(tool, noted, waits):
    client = Tables()
    tool.end_conversation(client, {"id": "c", "org_id": "o", "task_state": {"environment_name": "staging", "pending_task": {**waits, "label": "Close ticket", "environment_name": "staging"}}})
    (told_in, told), (cleared_in, cleared) = client.saves
    assert told_in == "conversation_messages" and told["role"] == "assistant" and told["content"] == f"Close ticket: {tool.MAYBE_SENT}"
    assert cleared_in == "conversations" and cleared["task_state"]["pending_task"] is None and noted[0][2]["reason"] == tool.MAYBE_SENT


def test_a_change_nobody_confirmed_is_known_from_what_the_app_really_saves(tool):
    from app.services.action_lifecycle import persist_uncertain_outcome_patch
    from app.services.chat_connector_models import ConnectorActionPlan
    from app.services.execution_plan_adapters import enrich_task_state_patch

    state = {"environment_name": "staging", "pending_task": {"type": "connector_action", "status": "executing", "environment_name": "staging"}}
    plan = ConnectorActionPlan(tool_name="slack_post", invoke_action="slack.post_message", integration="slack", kind="write", label="Post a message", args={"text": "Hi"})
    saved = {**state, **enrich_task_state_patch(persist_uncertain_outcome_patch(task_state=state, connector_plan=plan, summary="No answer."), current_state=state)}
    assert saved["pending_task"]["lifecycle"] == "OUTCOME_UNCERTAIN" and tool.may_have_sent(saved["pending_task"])


@pytest.mark.parametrize("waited", [{"status": "awaiting_confirm"}, {"status": "collecting"}, {}, {"status": "cancelled"}, {"status": "executed", "lifecycle": "COMPLETED"},
                                    {"status": "awaiting_confirm", "last_error": "It couldn't start.", "error_code": "EXECUTION_NOT_STARTED"}])
def test_what_only_waited_or_had_ended_is_not_called_unknown(tool, waited):
    assert tool.may_have_sent(waited) is False


SENT = {"org_id": "o", "authority_run_id": "r", "status": "in_progress", "dispatch_committed_at": "2026-12-31T00:00:00Z", "claim_generation": 1, "dispatch_claim_generation": 1}


@pytest.mark.parametrize("trace", [
    {"write_invoke_idempotency": [SENT]}, {"workflow_steps": [{"id": "s", "status": "running"}]}, {"parameters": {"_graph_execution": {"pause_reason": "executor_in_flight"}}}])
def test_a_paused_run_that_may_have_changed_something_is_left_for_a_person(tool, noted, monkeypatch, trace):
    from app.services import agent_interrupt_service, stale_run_recovery

    applied = []
    monkeypatch.setattr(stale_run_recovery, "_apply", lambda _c, decision, _now: applied.append(decision))
    monkeypatch.setattr(agent_interrupt_service, "request_interrupt", lambda *_a, **_k: pytest.fail("cancelled as if nothing was sent"))
    tool.end_run(Tables(**trace), {"id": "r", "org_id": "o", "status": "paused", "parameters": trace.get("parameters")})
    assert applied[0].to_status == "flagged_for_review" and applied[0].from_status == "paused" and applied[0].reason == tool.MAYBE_SENT and applied[0].write_in_flight


def test_a_paused_assignment_that_had_begun_is_never_called_not_sent(tool, noted, monkeypatch):
    from app.operators import agent_jobs
    from app.services import approval_record_service

    monkeypatch.setattr(agent_jobs, "cancel_job", lambda *_a: {"id": "j"})
    monkeypatch.setattr(approval_record_service, "finalize_contract_approval", lambda *_a, **_k: None)
    for job, reason in (({"attempts": 1}, tool.MAYBE_SENT), ({"started_at": "2026-12-31T00:00:00Z"}, tool.MAYBE_SENT), ({"attempts": 0}, tool.WHY)):
        client = Tables()
        tool.end_assignment(client, {"id": "j", "org_id": "o", "status": "paused", **job})
        assert client.saves == [("agent_jobs", {"error": reason})]


def test_a_stopped_run_with_an_agent_step_left_can_no_longer_be_retried(tool, noted):
    agent, plain = {"steps": [{"type": "agent"}]}, {"steps": [{"type": "noop"}]}
    row = {"id": "r", "org_id": "o", "environment": "staging", "status": "failed", "error_message": "It failed.", "parameters": {}}
    for definition, step, found in ((agent, {"status": "failed"}, 1), (None, {"status": "failed"}, 1), (agent, {"status": "completed", "is_retryable": True}, 1),
                                    (plain, {"status": "failed"}, 0), (agent, {"status": "completed"}, 0)):
        assert len(tool.retryable_runs(Tables(workflow_runs=[{**row, "definition_snapshot": definition}], workflow_steps=[{"id": "s", **step}]))) == found
    for status, sent, becomes in (("failed", [], "cancelled"), ("partial_success", [SENT], "flagged_for_review"), ("verification_inconclusive", [], "flagged_for_review")):
        client = Tables(write_invoke_idempotency=sent)
        tool.end_retryable_run(client, {**row, "status": status})
        assert client.saves == [("workflow_runs", {"status": becomes})]
    assert noted[0][2]["was"] == "failed" and noted[0][2]["error"] == "It failed."


def _event(**changes) -> dict:
    return {"id": "e", "org_id": "o", "workflow_id": "w", "environment": "production", "trigger_type": "webhook", "event_id": "evt-1", "status": "waiting", **changes}


@pytest.mark.parametrize("row", [_event(), _event(environment="staging"), _event(status="starting")])
def test_an_event_still_waiting_for_its_turn_is_closed_unstarted_and_written_down(tool, noted, row):
    client = Tables(workflow_held_events=[row])
    assert tool.held_events(client) == [row]  # In Production too: the older server wouldn't start it.
    tool.end_held_event(client, row)
    [(forgotten, _), (table, saved)] = client.saves  # Its receipt goes, or the next delivery would be taken for a repeat.
    assert forgotten == "webhook_event_receipts" and table == "workflow_held_events" and saved["finished_at"]
    assert (saved["status"], saved["reason"], saved["parameters"]) == ("not_started", tool.NOT_STARTED_EVENT, None)
    assert saved["id"] != row["id"]  # And under its own id the closed entry would be too, once this build is back.
    assert noted == [("workflow", "w", {"held_event": "e", "event_id": "evt-1", "trigger_type": "webhook", "environment": row["environment"], "was": row["status"], "reason": tool.WHY_EVENT})]


def test_an_event_whose_run_had_been_made_is_never_called_not_started(tool, noted):
    client = Tables(workflow_runs=[{"id": "e"}])
    tool.end_held_event(client, _event(status="starting"))
    assert [(saved["status"], saved["reason"]) for _table, saved in client.saves] == [("started", None)] and noted == []


@pytest.mark.parametrize(("code", "stops"), [("42P01", False), ("PGRST205", False), ("57014", True)])
def test_only_a_database_that_never_held_events_counts_as_having_none(tool, code, stops):
    class Refuses(Tables):
        def execute(self):
            error = RuntimeError(code)
            error.code = code
            raise error

    if stops:
        with pytest.raises(RuntimeError):
            tool.held_events(Refuses())
    else:
        assert tool.held_events(Refuses()) == []


def test_waiting_events_keep_it_from_being_clear_and_are_ended_before_the_runs_they_may_have_made(tool):
    assert tool.FOUND["events_waiting_to_start"] is tool.held_events and tool.ENDED["events_waiting_to_start"] is tool.end_held_event
    order = list(tool.ENDED)
    assert order.index("events_waiting_to_start") < order.index("runs")


@pytest.mark.parametrize("left", [0, 1])
def test_an_older_build_that_keeps_staging_apart_needs_only_its_waiting_events_closed(tool, monkeypatch, capsys, left):
    there = [1]
    monkeypatch.setattr(tool, "FOUND", {"runs": lambda _c: pytest.fail("Staging stays"), tool.ONLY_EVENTS: lambda _c: list(there)})
    monkeypatch.setattr(tool, "ENDED", {"runs": None, tool.ONLY_EVENTS: lambda _c, _row: None if left else there.clear()})
    monkeypatch.setattr("app.workflows.repository.get_supabase_client", lambda _s: None)
    monkeypatch.setattr("app.config.get_settings", lambda: SimpleNamespace(redis_url="redis://x"))
    monkeypatch.setattr("app.workers.workflow_queue.return_waiting_runs_to_one_list", lambda: pytest.fail("the queue stays"))
    monkeypatch.setattr("sys.argv", ["prepare_rollback.py", "--servers-stopped", "--events-only"])
    assert tool.main() == left and ("NOT CLEAR" in capsys.readouterr().out) is bool(left)
