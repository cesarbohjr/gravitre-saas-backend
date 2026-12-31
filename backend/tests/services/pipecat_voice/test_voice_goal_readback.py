"""Spoken Goal readback keeps Core's states apart (voice_goal_readback).

Payloads have the exact shape ``assistant_objective_progress`` returns through
``ToolRegistry`` (see tests/db/test_voice_goal_readback_pg.py for the same rules
on reads from Core's disposable fixture).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from app.services.pipecat_voice.voice_goal_readback import is_goal_progress_tool, render_goal_progress

CONV = "conv-1"


def _read(**fields: Any) -> dict[str, Any]:
    result = {
        "objectiveId": "00000000-0000-0000-0000-000000000004",
        "statement": None,
        "status": "active",
        "metricKey": "tickets_resolved_within_sla",
        "target": None,
        "period": "month",
        "current": None,
        "attributedToObjective": {},
        "actionsAwaitingVerification": 0,
        "verifiedWithoutReceipt": 0,
        "scope": {"environment": "synthetic", "conversationId": CONV, "turnId": "turn-1", "cached": False},
    }
    result.update(fields)
    return {"success": True, "tool": "assistant_objective_progress", "result": result}


def _numbers(line: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", line)


def test_the_tool_is_recognised_by_registry_and_display_names() -> None:
    assert is_goal_progress_tool("assistant_objective_progress")
    assert is_goal_progress_tool("getObjectiveProgress")
    assert not is_goal_progress_tool("getWorkflowRuns")


def test_pending_is_still_being_confirmed_never_done() -> None:
    line = render_goal_progress(_read(actionsAwaitingVerification=1), conversation_id=CONV)
    assert line is not None
    assert "1 action is still being confirmed" in line
    assert not re.search(r"\b(done|improved|credited)\b", line.lower())
    assert "independent measurement of tickets resolved within SLA" in line


def test_credited_is_spoken_as_verified_and_credited() -> None:
    line = render_goal_progress(_read(attributedToObjective={"tickets_resolved_within_sla": 1.0}), conversation_id=CONV)
    assert line is not None and line.startswith("Verified and credited to this goal: 1 tickets resolved within SLA.")


def test_states_are_never_added_together() -> None:
    line = render_goal_progress(
        _read(attributedToObjective={"tickets_resolved_within_sla": 1}, actionsAwaitingVerification=2,
              verifiedWithoutReceipt=3, current=40, target=50),
        conversation_id=CONV,
    )
    assert line is not None
    assert _numbers(line) == ["1", "2", "3", "40", "50"]
    assert "3 verified changes aren't credited to this goal" in line
    assert "Measured independently, tickets resolved within SLA stands at 40, against a target of 50." in line


def test_unknown_current_is_never_zero() -> None:
    line = render_goal_progress(_read(), conversation_id=CONV)
    assert line == (
        "Nothing has been verified for this goal yet. "
        "I don't have an independent measurement of tickets resolved within SLA yet."
    )
    assert "0" not in line


def test_a_measured_zero_is_said_as_zero() -> None:
    line = render_goal_progress(_read(current=0), conversation_id=CONV)
    assert line is not None and "stands at 0." in line


@pytest.mark.parametrize(
    "scope",
    [
        {"conversationId": "another-conv", "turnId": "turn-1"},
        {"conversationId": CONV, "turnId": None},
        {"conversationId": CONV},
        {},
    ],
)
def test_a_read_not_bound_to_this_conversation_turn_is_silent(scope: dict[str, Any]) -> None:
    assert render_goal_progress(_read(current=40, scope=scope), conversation_id=CONV) is None


def test_no_conversation_is_silent() -> None:
    assert render_goal_progress(_read(current=40), conversation_id=None) is None


def test_a_refusal_is_spoken_from_cores_copy_without_numbers() -> None:
    output = {
        "success": False,
        "tool": "assistant_objective_progress",
        "error": "That Objective isn't available in this workspace.",
        "error_code": "objective_not_found",
        "result": {"error": "That Objective isn't available in this workspace.", "refusal": "objective_not_found",
                   "scope": {"conversationId": CONV, "turnId": "turn-1"}},
    }
    line = render_goal_progress(output, conversation_id=CONV)
    assert line == "That Objective isn't available in this workspace."
    assert not _numbers(line)


def test_listing_names_goals_without_numbers() -> None:
    listing = {"success": True, "result": {
        "objectives": [{"objectiveId": "a", "statement": "Faster SLA response", "status": "active"},
                       {"objectiveId": "b", "statement": "Fewer reopened tickets", "status": "active"}],
        "scope": {"conversationId": CONV, "turnId": "turn-1"}}}
    assert render_goal_progress(listing, conversation_id=CONV) == (
        "There are 2 goals I can read here: Faster SLA response and Fewer reopened tickets."
    )
    empty = {"success": True, "result": {"objectives": [], "scope": {"conversationId": CONV, "turnId": "t"}}}
    assert render_goal_progress(empty, conversation_id=CONV) == "There are no goals I can read in this workspace."


@pytest.mark.parametrize("output", [None, "text", {}, {"success": True, "result": "x"}])
def test_malformed_output_is_silent(output: Any) -> None:
    assert render_goal_progress(output, conversation_id=CONV) is None


def test_only_the_goals_own_metric_is_said_as_its_result() -> None:
    line = render_goal_progress(
        _read(attributedToObjective={"mttr": 240.0, "tickets_rescued": 1.0, "tickets_resolved_within_sla": 1.0}),
        conversation_id=CONV,
    )
    assert line is not None and line.startswith("Verified and credited to this goal: 1 tickets resolved within SLA.")
    assert "240" not in line and "mttr" not in line
    other = render_goal_progress(_read(attributedToObjective={"mttr": 240.0}), conversation_id=CONV)
    assert other is not None and other.startswith(
        "Verified results were credited to this goal, but none yet in tickets resolved within SLA.")
    assert "240" not in other


# ---- per-measurement pending (Core 3974b89f) ---------------------------------


def test_pending_is_said_per_measurement_never_as_actions() -> None:
    line = render_goal_progress(
        _read(attributedToObjective={"tickets_resolved_within_sla": 1.0}, actionsAwaitingVerification=2,
              measurementsAwaitingVerification=9, measurementsClosedWithoutCredit=0),
        conversation_id=CONV,
    )
    assert line == (
        "Verified and credited to this goal: 1 tickets resolved within SLA. "
        "9 measurements are still being confirmed, so I'm not counting them yet. "
        "I don't have an independent measurement of tickets resolved within SLA yet."
    )
    assert "action" not in line


def test_closed_without_credit_is_final_and_apart_from_pending() -> None:
    line = render_goal_progress(
        _read(attributedToObjective={"tickets_resolved_within_sla": 1.0}, actionsAwaitingVerification=1,
              measurementsAwaitingVerification=5, measurementsClosedWithoutCredit=1),
        conversation_id=CONV,
    )
    assert line is not None
    assert "5 measurements are still being confirmed" in line
    assert "1 measurement closed without credit, and that's final." in line
    assert _numbers(line) == ["1", "5", "1"]


def test_nothing_pending_and_nothing_closed_says_neither() -> None:
    line = render_goal_progress(
        _read(attributedToObjective={"tickets_resolved_within_sla": 2.0}, actionsAwaitingVerification=0,
              measurementsAwaitingVerification=0, measurementsClosedWithoutCredit=0, current=12),
        conversation_id=CONV,
    )
    assert line == ("Verified and credited to this goal: 2 tickets resolved within SLA. "
                    "Measured independently, tickets resolved within SLA stands at 12.")


def test_only_terminal_no_credit_is_not_said_as_nothing_verified_pending() -> None:
    line = render_goal_progress(
        _read(measurementsAwaitingVerification=0, measurementsClosedWithoutCredit=5), conversation_id=CONV)
    assert line is not None and line.startswith("5 measurements closed without credit, and that's final.")
    assert "still being confirmed" not in line


def test_an_older_read_without_measurement_counts_falls_back_to_actions() -> None:
    line = render_goal_progress(_read(actionsAwaitingVerification=1), conversation_id=CONV)
    assert line is not None and line.startswith("1 action is still being confirmed")


# ---- call site: the tool's real output reaches TTS as the governed line ------


@pytest.mark.usefixtures("scripted_voice_external_sources")
def test_cognitive_llm_speaks_the_governed_line_for_a_goal_read(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.pipecat_voice import cognitive_llm
    from tests.services.pipecat_voice.test_cognitive_llm_tool_narration import _drive, _tool_output, _tool_start

    seen: list[Any] = []

    def _bound_here(output: Any, *, conversation_id: str | None) -> str | None:
        # The service passes the real output and its own conversation id; the
        # read is then rendered as if bound to this conversation.
        seen.append((output, conversation_id))
        return render_goal_progress(output, conversation_id=CONV)

    monkeypatch.setattr(cognitive_llm, "render_goal_progress", _bound_here)
    output = _read(actionsAwaitingVerification=1)
    _, tts = _drive([_tool_start("g1", "getObjectiveProgress"), _tool_output("g1", output)])
    assert seen == [(output, None)]
    spoken = " ".join(tts)
    assert "1 action is still being confirmed" in spoken
    assert "done" not in spoken.lower()


@pytest.mark.usefixtures("scripted_voice_external_sources")
def test_cognitive_llm_stays_silent_on_a_goal_read_not_bound_to_its_conversation() -> None:
    from tests.services.pipecat_voice.test_cognitive_llm_tool_narration import _drive, _tool_output, _tool_start

    # The driven service has no conversation: the read is not bound to it.
    output = _read(actionsAwaitingVerification=1, current=40)
    _, tts = _drive([_tool_start("g1", "getObjectiveProgress"), _tool_output("g1", output)])
    assert not any("being confirmed" in c or "40" in c for c in tts)


def test_currency_qualified_goal_readback_never_compares_different_money():
    line = render_goal_progress(_read(metricKey="won_revenue", attributedToObjective={"won_revenue": 250},
                                     attributedCurrencies={"won_revenue": "CAD"},
                                     current=500, currentCurrency="CAD", target=1000, targetCurrency="USD"),
                                conversation_id=CONV)
    assert "250 CAD won revenue" in line and "500 CAD" in line and "1000" not in line
    unavailable = render_goal_progress(_read(metricKey="won_revenue", attributionUnavailable={"won_revenue": "missing_or_mixed_currency"}),
                                       conversation_id=CONV)
    assert "combined verified total for won revenue is unavailable" in unavailable
    assert "Nothing has been verified" not in unavailable


@pytest.mark.parametrize("message", [
    "The order changed. Too few eligible outcomes remained to rank the Plays by past results. "
    "The reason for the drop is unknown.",
    "The order changed. Enough eligible outcomes were available to use past results for ranking.",
    "The review kept the same Play order.",
    "The saved plan does not establish why it was revised.",
    "Scheduled review",
])
def test_current_saved_revision_is_said_once_after_the_measurement(message):
    read = _read(current=3, planRevisionExplanation=message)
    base = render_goal_progress(_read(current=3), conversation_id=CONV)
    assert base
    assert render_goal_progress(read, conversation_id=CONV) == base + " " + message
    assert render_goal_progress(read, conversation_id="other") is None


@pytest.mark.parametrize("other", [None, [], {"reason": "unknown"}, "Expired", "Scheduled review plus text"])
def test_no_unrecognized_revision_text_is_spoken(other):
    read = _read(planRevisionExplanation=other)
    assert render_goal_progress(read, conversation_id=CONV) == render_goal_progress(_read(), conversation_id=CONV)


@pytest.mark.parametrize("run,said", [
    ({"status": "pending_approval", "approvalStatus": "pending"}, "Its latest run is waiting for approval."),
    ({"status": "completed", "approvalStatus": "approved"}, "Its latest run was approved and has finished."),
    ({"status": "failed", "approvalStatus": "approved"}, "Its latest run was approved and failed."),
    ({"status": "completed", "approvalStatus": None}, "Its latest run has finished."),
    ({"status": "cancelled", "approvalStatus": "rejected"}, "Its latest run was not approved."),
    ({"status": "awaiting_approval", "approvalStatus": "approved"}, "Its latest run is paused until someone approves the next step."),
    ({"status": "paused", "approvalStatus": None}, "Its latest run is paused."),
    ({"status": "cancelled", "approvalStatus": "approved"}, "Its latest run was approved and was cancelled."),
    ({"status": "partial_success", "approvalStatus": None}, "Its latest run only partly finished."),
    ({"status": "running", "stage": "queued", "approvalStatus": "approved"}, "Its latest run was approved and is waiting to start."),
    ({"status": "running", "stage": "verifying", "approvalStatus": "approved"},
     "Its latest run was approved and is checking the result in the connected app."),
    ({"status": "running", "approvalStatus": "approved"}, "Its latest run was approved and is still running."),
    ({"status": "running", "stage": "waiting_on_app", "approvalStatus": "approved"},
     "Its latest run was approved and is waiting for the connected app to answer."),
    ({"status": "verifying", "approvalStatus": "approved"}, "Its latest run was approved and is checking the result in the connected app."),
    ({"status": "verification_inconclusive", "approvalStatus": "approved"},
     "Its latest run was approved and ended without confirming its result, so check whether the change was made before you run it again."),
    ({"status": "flagged_for_review", "approvalStatus": None}, "Its latest run needs a person to review it."),
])
def test_the_latest_run_is_said_apart_from_any_result(run: dict[str, Any], said: str) -> None:
    line = render_goal_progress(_read(latestRun={"runId": "r-1", **run}), conversation_id=CONV)
    assert line is not None and line.startswith(said)
    assert "Nothing has been verified for this goal yet." in line  # Finished is not verified.
    assert "r-1" not in line


def test_every_state_a_run_can_be_in_is_said() -> None:
    # The database's own rule for this column, from the newest migration that sets it.
    migrations = Path(__file__).parents[4] / "supabase" / "migrations"
    rules = [m for path in sorted(migrations.glob("*.sql"))
             for m in re.findall(r"CONSTRAINT workflow_runs_status_check\s+CHECK\s*\((.*?)\)\s*\)?;", path.read_text(), re.S)]
    allowed = set(re.findall(r"'(\w+)'", rules[-1]))
    assert {"running", "verifying", "verification_inconclusive"} <= allowed and "queued" not in allowed
    for status in allowed:
        line = render_goal_progress(_read(latestRun={"runId": "r-1", "status": status, "approvalStatus": None}), conversation_id=CONV)
        assert line and line.startswith("Its latest run "), status


def test_an_unknown_run_state_is_not_guessed() -> None:
    line = render_goal_progress(_read(latestRun={"runId": "r-1", "status": "odd", "approvalStatus": "approved"}),
                                conversation_id=CONV)
    assert line is not None and "latest run" not in line


def test_the_read_names_the_newest_run_the_goals_page_links() -> None:
    from app.services.objective_progress_read import _latest_run

    runs = [{"runId": "new", "status": "completed", "approvalStatus": "approved", "approvals": []}, {"runId": "old"}]
    links = {"linkedRecords": {"status": "available", "runs": runs}}
    # A partial list may be missing the newest run, so nothing is named as the latest.
    assert _latest_run({**links, "attributionStatus": "partial"}) == {}
    assert _latest_run({**links, "attributionStatus": "available"}) == {
        "latestRun": {"runId": "new", "status": "completed", "approvalStatus": "approved"}}
    assert _latest_run({"linkedRecords": {"status": "available", "runs": [{**runs[0], "status": "running", "stage": "verifying"}]},
                        "attributionStatus": "available"})["latestRun"]["stage"] == "verifying"
    assert _latest_run({"linkedRecords": {"status": "unavailable", "runs": []}}) == {}
    assert _latest_run({}) == {}
