"""A plain question about one Goal is answered from its record, with no model call, and only for someone who may read it."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services import goal_status_reply_service as replies
from app.services import intent_gateway, objective_progress_read
from tests.operators.test_agent_intelligence import intelligence  # noqa: F401

CONV, TURN, ORG, USER = (f"00000000-0000-4000-8000-00000000000{n}" for n in range(1, 5))
SLA = {"objectiveId": "11111111-1111-4111-8111-111111111111", "statement": "Reduce SLA breaches and refunds.", "status": "active"}
SALES = {"objectiveId": "22222222-2222-4222-8222-222222222222", "statement": "Increase sales next month", "status": "active"}


def _progress(goal: dict[str, Any], **changed: Any) -> dict[str, Any]:
    return {
        "objectiveId": goal["objectiveId"], "statement": goal["statement"], "metricKey": "tickets_resolved_within_sla", "target": 3, "current": None,
        "currentStatus": "unknown", "attributedToObjective": {}, "measurementsAwaitingVerification": 0, "measurementsClosedWithoutCredit": 0,
        "verifiedWithoutReceipt": 0, "latestRun": {"status": "pending_approval", "approvalStatus": "pending"},
        "scope": {"conversationId": CONV, "turnId": TURN, "cached": False}, **changed}


@pytest.fixture
def records(monkeypatch):
    """The product's own read, over these Goals. ``asked`` is each read made."""
    state = SimpleNamespace(goals=[SLA, SALES], changed={}, refused=False, asked=[])

    def read(_client, *, objective_id, **who):
        state.asked.append((who["org_id"], who["actor_id"], who["environment_name"], objective_id))
        scope = {"conversationId": who["conversation_id"], "turnId": who["turn_id"], "cached": False}
        if state.refused:
            return {"error": "You can't read this.", "refusal": "actor_not_authorized", "scope": scope}
        if objective_id is None:
            return {"objectives": state.goals, "listCut": len(state.goals) >= objective_progress_read._LIST_LIMIT, "scope": scope}
        goal = next(g for g in state.goals if g["objectiveId"] == objective_id)
        return _progress(goal, **state.changed, scope=scope)

    monkeypatch.setattr(objective_progress_read, "assistant_objective_progress", read)
    return state


def _answer(message: str, spoken: bool = False):
    return replies.goal_status_answer(message, client=object(), org_id=ORG, user_id=USER, conversation_id=CONV, turn_id=TURN,
                                      environment_name="production", spoken=spoken)


@pytest.mark.parametrize("message", [
    "How is my goal Reduce SLA breaches and refunds doing?", "how's our goal to reduce SLA breaches and refunds going right now?",
    "What's the status of my goal “Reduce SLA breaches and refunds”?", "Hey, what is the progress on the objective reduce sla breaches and refunds",
    # As a speech recogniser writes the breath before the name (scripts/ci/m2/recorded.py).
    "How is my goal, reduce SLA breaches and refunds doing?", "How is my goal? Reduce SLA breaches and refunds doing.",
    "How is my goal: reduce SLA breaches and refunds, doing?", "What is the status of my goal, reduce SLA breaches and refunds?",
])
def test_the_one_named_goal_is_read_and_said(records, message):
    said, read = _answer(message)
    assert read["objectiveId"] == SLA["objectiveId"] and [a[3] for a in records.asked] == [None, SLA["objectiveId"]]
    assert "waiting for approval" in said and "Nothing has been verified" in said and said.endswith("It's on the Approvals page.")
    assert {a[:3] for a in records.asked} == {(ORG, USER, "production")}


@pytest.mark.parametrize("message", [
    "How is my goal Reduce SLA breaches and refunds doing, and why did the last run fail?", "How is my goal Reduce SLA breaches doing?",
    "How is my goal doing?", "How are my goals doing?", "Why is my goal Increase sales next month behind?", "Start my goal Increase sales next month",
    "How is my goal Increase sales next month doing? Email the team.", "How is my workflow doing?", "Set my goal to increase sales next month", "",
    "How is my goal? Reduce SLA breaches doing?", "How is my goal, and how is the team doing?", "How is my goal? No, I meant how is the team doing?",
    "How is my goal, increase sales next month or reduce SLA breaches and refunds, doing?", "How is my goal? Start it. How is it going?",
])
def test_anything_more_or_less_than_one_named_goal_is_left_to_the_model(records, message):
    assert _answer(message) is None


@pytest.mark.parametrize("saved,said", [("Cut churn by 15% this year", "cut churn by 15 percent this year"),
                                        ("Cut churn by 15 percent", "cut churn by 15 per cent"), ("Cut churn by 15 %", "Cut churn by 15%")])
def test_a_percentage_is_the_same_spoken_or_written(records, saved, said):
    records.goals = [{**SLA, "statement": saved}, SALES]
    assert _answer(f"How is my goal {said} doing?")[1]["objectiveId"] == SLA["objectiveId"]


def test_an_unnamed_question_is_answered_only_when_there_is_one_goal(records):
    records.goals = [SALES]
    assert _answer("How is my goal doing?")[1]["objectiveId"] == SALES["objectiveId"]
    records.goals = [SALES, {**SALES, "objectiveId": SLA["objectiveId"]}]
    assert _answer("How is my goal Increase sales next month doing?") is None  # Two with that name: nobody can say which.


def test_a_list_that_was_cut_short_cannot_say_which_goal(records):
    records.goals = [SALES, *({**SALES, "objectiveId": f"other-{n}", "statement": f"Another goal {n}"} for n in range(9))]
    assert _answer("How is my goal Increase sales next month doing?") is None


def test_every_asking_reads_again_so_a_change_or_a_removal_shows_at_once(records):
    ask = "How is my goal Increase sales next month doing?"
    assert "waiting for approval" in _answer(ask)[0]
    records.changed = {"latestRun": {"status": "completed", "approvalStatus": "approved"}, "measurementsAwaitingVerification": 1}
    said = _answer(ask)[0]
    assert "approved and has finished" in said and "still being confirmed" in said and "Approvals page" not in said
    records.refused = True
    assert _answer(ask) is None


def test_it_needs_a_person_a_conversation_and_a_turn(records):
    who = {"client": object(), "org_id": ORG, "user_id": USER, "conversation_id": CONV, "turn_id": TURN, "environment_name": "production", "spoken": False}
    for missing in ("org_id", "user_id", "conversation_id", "turn_id"):
        assert replies.goal_status_answer("How is my goal Increase sales next month doing?", **{**who, missing: None}) is None
    assert not records.asked


def _decide(message: str, **context: Any):
    from app.services.cost_attribution import bind_turn_attribution

    bind_turn_attribution(TURN)
    return asyncio.run(intent_gateway.evaluate_intent_gateway(intent_gateway.GatewayContext(
        message=message, org_id=ORG, user_id=USER, conversation_id=CONV, client=object(), settings=SimpleNamespace(), **context)))


def test_the_gateway_uses_it_unless_something_is_waiting_on_the_user(records, monkeypatch):
    ask = "How is my goal Increase sales next month doing?"
    assert _decide(ask).candidate_id == "goal_status"
    assert _decide(ask, spoken_mode=True).answer.count("Approvals page") == 0
    pending = {"pending_task": {"type": "connector_action", "status": "awaiting_confirm", "invoke_action": "freshservice.tickets.update"}}
    assert _decide(ask, task_state=pending).candidate_id != "goal_status"

    def broken(*_a, **_k):
        raise RuntimeError("the database is down")

    monkeypatch.setattr(objective_progress_read, "assistant_objective_progress", broken)
    assert _decide(ask).candidate_id != "goal_status"


@pytest.mark.asyncio
async def test_the_shared_turn_answers_without_a_model_and_shows_its_read(records, intelligence, monkeypatch):  # noqa: F811
    from app.operators import agent_intelligence
    from app.operators.assistant_sse import assistant_event_to_sse_line
    from app.services import conversation_state_service, model_router
    from app.services.cost_attribution import bind_turn_attribution
    from app.services.tier0_cache import may_be_said_again

    def no_model(*_a, **_k):
        raise AssertionError("asked a model")

    audits: list[dict[str, Any]] = []
    monkeypatch.setattr(model_router, "get_model_router", no_model)
    monkeypatch.setattr(agent_intelligence, "submit_audit_off_loop", lambda *_a, **k: audits.append(k))
    monkeypatch.setattr(conversation_state_service, "get_conversation_state_service",
                        lambda *_a: SimpleNamespace(get_task_state=AsyncMock(return_value={}), update_task_state=AsyncMock()))
    bind_turn_attribution(TURN)
    events = [e async for e in intelligence.execute_task_streaming(
        org_id=ORG, user_id=USER, query="How is my goal Reduce SLA breaches and refunds doing?", conversation_id=CONV, client=object())]
    done = events[-1]
    assert isinstance(done, AssistantStreamComplete) and done.model == "intent_gateway:goal_status"
    text = "".join(e.payload["delta"] for e in events[:-1] if e.sse_type == "text-delta")
    assert text.strip() == done.full_content.strip() and "waiting for approval" in text
    tools = [e for e in events[:-1] if e.sse_type.startswith("tool-")]
    assert [e.sse_type for e in tools] == ["tool-input-available", "tool-output-available"] and all(e.is_the_answer for e in tools)
    assert not any("is_the_answer" in assistant_event_to_sse_line(e) for e in tools)
    assert done.tool_results[0]["output"]["objectiveId"] == SLA["objectiveId"] and not may_be_said_again(done.tool_results)
    assert [a["metadata"]["objective_id"] for a in audits if a["action"] == "intent_gateway.goal_status.completed"] == [SLA["objectiveId"]]
    assert "Reduce SLA" not in json.dumps([a["metadata"] for a in audits])


@pytest.mark.parametrize("gate", [False, True])
@pytest.mark.parametrize("answer_first", [False, True])
def test_direct_voice_says_a_verified_result_once_and_does_not_hold_it_back(answer_first, gate):
    from app.services.pipecat_voice.voice_goal_readback import render_goal_progress
    from tests.services.pipecat_voice import test_voice_goal_readback_turn_boundary as tb
    from pipecat.processors.frame_processor import FrameDirection

    read = {**_progress(SLA, attributedToObjective={"tickets_resolved_within_sla": 3}), "scope": {"conversationId": tb.CONV, "turnId": TURN}}
    line = render_goal_progress(read, conversation_id=tb.CONV)
    assert "Verified and credited to this goal: 3" in line
    service, said = tb._service(answer_first)
    service._app_settings.voice_goal_claim_gate_v1 = gate

    async def turn():
        from dataclasses import replace

        yield replace(tb._start("g1"), is_the_answer=True)
        yield replace(tb._output("g1", {"success": True, **read}), is_the_answer=True)
        for at in range(0, len(line), 24):
            yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": line[at:at + 24]})
        yield AssistantStreamComplete(full_content=line, tool_results=[], react_result=None, model="intent_gateway:goal_status")

    tb._run(service, [turn], lambda: service.process_frame(tb._frame("How is my goal doing?"), FrameDirection.DOWNSTREAM))
    assert " ".join("".join(text for _n, text in said).split()) == line


@pytest.mark.parametrize("answer_first", [True, False])
@pytest.mark.parametrize("again", [True, False])
def test_direct_voice_says_the_record_first_once_and_then_the_rest(answer_first, again):
    from dataclasses import replace

    from app.services.pipecat_voice.voice_goal_readback import render_goal_progress
    from tests.services.pipecat_voice import test_voice_goal_readback_turn_boundary as tb
    from pipecat.processors.frame_processor import FrameDirection

    read = {**_progress(SLA, attributedToObjective={"tickets_resolved_within_sla": 3}), "scope": {"conversationId": tb.CONV, "turnId": TURN}}
    line, rest = render_goal_progress(read, conversation_id=tb.CONV), "Your refund policy allows thirty days."
    service, said = tb._service(answer_first)
    heard_before_the_rest: list[str] = []

    async def turn():
        yield replace(tb._start("g1"), is_the_answer=True)
        yield replace(tb._output("g1", {"success": True, **read}), is_the_answer=True)
        yield replace(AssistantStreamEvent(sse_type="text-delta", payload={"delta": line}), said_first=(line, {}))
        yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": "\n\n"})
        heard_before_the_rest.append("".join(text for _n, text in said))
        if again:  # The model reads the same record again: nothing new to hear.
            yield tb._start("g2")
            yield tb._output("g2", {"success": True, **read})
        yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": rest})
        yield AssistantStreamComplete(full_content=f"{line}\n\n{rest}", tool_results=[], react_result=None, model="m")

    tb._run(service, [turn], lambda: service.process_frame(tb._frame("How is my goal doing? Check our documents too."), FrameDirection.DOWNSTREAM))
    heard = " ".join("".join(text for _n, text in said).split())
    assert heard.startswith(line) and heard.endswith(rest) and heard.count("Verified and credited") == 1 and (again or heard == f"{line} {rest}")
    assert "Verified and credited to this goal: 3" in heard_before_the_rest[0]  # Not held back for the documents.


# ---------------------------------------------------------------- a longer question that names a Goal
def _named(message: str, **who: Any) -> str | None:
    return replies.goal_named_in(message, **{"client": object(), "org_id": ORG, "user_id": USER, "conversation_id": CONV, "turn_id": TURN,
                                             "environment_name": "production", **who})


@pytest.mark.parametrize("message", [
    "How is my goal Reduce SLA breaches and refunds doing? Check our documents too.",
    "Using our policy, is the goal to “reduce SLA breaches and refunds” on track, and why?",
])
def test_the_goal_a_longer_question_names_is_found(records, message):
    assert _named(message) == SLA["objectiveId"]


@pytest.mark.parametrize("message", [
    "How are SLA breaches and refunds doing? Check our documents.",  # Not said to be a Goal.
    "Did we increase sales next month?",
    "How is my goal Reduce SLA breaches doing? Check our documents.",  # Only part of the name.
    "How is my goal Reduce SLA breaches and refundsful doing?",
    "Compare my goal Reduce SLA breaches and refunds with my goal Increase sales next month.",
    "Which goals are behind?", "",
    "Besides my goal Reduce SLA breaches and refunds, which other goals are behind?",
    "What goals do we have apart from the objective Reduce SLA breaches and refunds?",
    "Compare my goal Reduce SLA breaches and refunds with Increase sales next month.",
    "How are my goal Reduce SLA breaches and refunds and Increase sales next month doing?",
    "Not my goal Reduce SLA breaches and refunds - the other one. How is it doing?",
    "Is my goal Increase sales next month in Europe on track?",  # Perhaps a Goal this person can't read.
    "How is my goal Increase sales next month doing in Europe?",
    "How is my goal Reduce SLA breaches and refunds doing? How about the sales one?",
    "Which one is doing worse, sales or my goal Reduce SLA breaches and refunds?",
    "Is anything doing worse than my goal Reduce SLA breaches and refunds?",
    "Rank everything against my goal Reduce SLA breaches and refunds",
    "How is my goal Increase sales next month doing and the one for renewals?",
])
def test_the_goal_is_left_to_the_model_when_it_is_not_certain(records, message):
    assert _named(message) is None


def test_a_goal_whose_name_starts_like_another_is_not_guessed(records):
    records.goals = [SLA, {**SALES, "statement": "Reduce SLA breaches and refunds by 20%"}]
    assert _named("How is my goal reduce SLA breaches and refunds by 20 percent doing?") is None


def test_a_list_that_was_cut_short_or_refused_names_nothing(records):
    asked = "How is my goal Reduce SLA breaches and refunds doing?"
    records.refused = True
    assert _named(asked) is None
    records.refused, records.goals = False, [SLA] + [{**SALES, "statement": f"Goal {n}"} for n in range(objective_progress_read._LIST_LIMIT - 1)]
    assert _named(asked) is None
    before = len(records.asked)
    assert _named(asked, user_id=None) is None and _named(asked, turn_id=None) is None and len(records.asked) == before


@pytest.mark.parametrize("message", [
    "How is my goal Increase sales next month doing? Check our documents too.", "What's the status of my goal Increase sales next month? What do our notes say about it?",
    "How is my goal Increase sales next month doing? Also, can you look in our documents? And why is it slow?",
    "How is my goal? Increase sales next month doing? Check our documents too.", "How is my goal, increase sales next month, doing? Check our documents too.",
])
def test_the_opening_question_is_answered_before_the_rest(records, message):
    asked = replies.goal_asked_first(message)
    assert message.startswith(asked) and _answer(asked)[1]["objectiveId"] == SALES["objectiveId"]


@pytest.mark.parametrize("message", [
    "How is my goal Increase sales next month doing?", "Check our documents. How is my goal Increase sales next month doing?",
    "How is my goal Increase sales next month doing? Actually, I meant the refunds one.", "How is my goal Increase sales next month doing? Start it.",
    "How is my goal Increase sales next month doing? And the other goal?", "How is my goal Increase sales next month doing? Email the team.",
    "How is my goal Increase sales next month doing? How about the sales one?", "How is my goal Increase sales next month doing? No, the refunds goal.",
    "How is my goal Increase sales next month doing? What about refunds?", "How is my workflow doing? Check our documents too.", "",
    *(f"How is my goal Increase sales next month doing? {then}" for then in (
        "Close the ticket.", "Book a meeting with them.", "Confirm it.", "Reply to Sam.", "Yes, go ahead.", "Yes.", "Fill in the form.", "Check our documents. Ship it.",
        "Check our documents and close the ticket.", "Check it off.")),
    "How is my goal? Increase sales next month doing? Close the ticket.", "How is my goal? Increase sales next month doing? No, the refunds goal.",
])
def test_nothing_is_said_first_when_the_rest_changes_the_question_or_asks_for_an_action(records, message):
    assert replies.goal_asked_first(message) is None


def test_what_was_said_first_stays_in_the_saved_answer_however_the_turn_ends():
    from dataclasses import replace

    from app.operators.said_first import keeps_what_was_said_first, told_this_turn

    read, closed = {"name": "assistant_objective_progress"}, []

    @keeps_what_was_said_first
    async def turn(first: bool, rest: str):
        try:
            delta = AssistantStreamEvent("text-delta", {"delta": "It is waiting."})
            yield replace(delta, said_first=("It is waiting.", read)) if first else delta
            yield AssistantStreamComplete(full_content=rest, tool_results=[{"name": "later"}], react_result=None, model="m")
        finally:
            closed.append(True)

    async def last(*asked):
        return [e async for e in turn(*asked)][-1]

    done = asyncio.run(last(True, "The documents agree."))
    assert done.full_content == "It is waiting.\n\nThe documents agree." and [t["name"] for t in done.tool_results] == ["assistant_objective_progress", "later"]
    assert asyncio.run(last(True, "")).full_content == "It is waiting."  # Stopped or failed after that: what they heard is kept.
    plain = asyncio.run(last(False, "The documents agree."))
    assert plain.full_content == "The documents agree." and len(plain.tool_results) == 1

    async def left_early():
        events = turn(True, "")
        await anext(events)
        await events.aclose()

    asyncio.run(left_early())
    assert len(closed) == 4  # Leaving early still ends the turn itself at once.
    assert "It is waiting." in told_this_turn([{"role": "assistant", "content": "It is waiting.", "said_this_turn": True}])
    assert told_this_turn([{"role": "assistant", "content": "An earlier turn."}]) == told_this_turn(None) == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [True, False])
async def test_the_shared_turn_says_the_record_before_any_model_and_keeps_going(records, intelligence, monkeypatch, spoken):  # noqa: F811
    from app.operators import agent_intelligence
    from app.services import conversation_state_service
    from app.services.cost_attribution import bind_turn_attribution

    class Reached(Exception):
        pass

    def next_part(*_a, **_k):
        raise Reached

    monkeypatch.setattr(agent_intelligence, "submit_audit_off_loop", lambda *_a, **_k: None)
    monkeypatch.setattr(conversation_state_service, "get_conversation_state_service",
                        lambda *_a: SimpleNamespace(get_task_state=AsyncMock(return_value={}), update_task_state=AsyncMock()))
    from app.services import cognitive_loop_controller
    monkeypatch.setattr(cognitive_loop_controller, "is_plan_without_execute_turn", next_part)  # The first thing after it.
    bind_turn_attribution(TURN)
    seen: list[Any] = []
    with pytest.raises(Reached):
        async for event in intelligence.execute_task_streaming(
                org_id=ORG, user_id=USER, query="How is my goal Increase sales next month doing? Check our documents too.",
                conversation_id=CONV, client=object(), spoken_mode=spoken):
            seen.append(event)
    said = "".join(e.payload.get("delta", "") for e in seen if e.sse_type == "text-delta")
    assert "waiting for approval" in said and ("Approvals page" in said) is not spoken
    assert [e.is_the_answer for e in seen if e.sse_type.startswith("tool-")] and all(e.is_the_answer for e in seen if e.sse_type.startswith("tool-"))
