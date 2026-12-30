"""A question about an action the person asked for keeps the figures in it. A figure from nowhere is still held back."""
from __future__ import annotations

import pytest

from app.services.provider_result_grounding import UNGROUNDED_FALLBACK, words_awaiting_yes, figures_in
from app.services.response_composer import _postprocess_composed_text

KEY = "3f2b1c9a-1111-4222-8333-444455556666"


def waiting(status: str = "awaiting_confirm", **params) -> dict:
    return {"pending_task": {"type": "connector_action", "status": status, "params": {"approval_action_id": KEY, **params}}}


def shown(text: str, state: dict | None, kind: str = "clarify") -> str:
    env = {"success": True, "data": {"text": text}, "words_awaiting_yes": words_awaiting_yes(state)}
    return _postprocess_composed_text(text, env=env, resolved_kind=kind, draft=text)[0]


@pytest.mark.parametrize("text,params", [
    ("I'll start the goal **Cut ticket resolution time by 15%**. Reply **yes** to start it.", {"goal_name": "Cut ticket resolution time by 15%"}),
    ("I'll set ticket 4242 to Resolved. Okay?", {"args": {"ticket_id": 4242, "status": 4}}),
    ("I'll set the Acme deal to $5,000. Okay?", {"args": {"properties": [{"amount": "5000"}]}}),
])
def test_the_question_is_asked_as_written(text, params):
    assert shown(text, waiting(**params)) == text


@pytest.mark.parametrize("name", ["Win 20 deals this month", "Close 50 tickets by Friday", "Collect 30 invoices by Friday"])
def test_a_goal_named_after_a_count_can_be_asked_about(name):
    state = waiting(goal_name=name)
    question = f"I'll start the goal **{name}**. Reply **yes** to start it."
    assert shown(question, state) == question
    count = name.split(" ", 1)[1].rsplit(" ", 2)[0]
    assert shown(f"{question} You have {count} today.", state) == UNGROUNDED_FALLBACK


@pytest.mark.parametrize("text,state,kind", [
    ("I'll set ticket 4242 to Resolved. There are 37 tickets like it.", waiting(args={"ticket_id": 4242}), "clarify"),
    ("You have 4242 tickets.", waiting(args={"ticket_id": 4242}), "success"),
    ("You have 20 deals. Approve it?", waiting(args={"object_type": "deals", "limit": 20}), "clarify"),
    ("You have 3 tickets open. Approve it?", waiting(args={"type": "ticket", "priority": 3}), "clarify"),
    ("You have 4242 tickets. Shall I go ahead?", waiting(args={"ticket_id": 4242}), "clarify"),
    ("I'll set ticket 4242 to Resolved. Okay?", waiting("completed", args={"ticket_id": 4242}), "clarify"),
    ("I'll set ticket 4242 to Resolved. Okay?", None, "clarify"),
    ("You have 1111 tickets.", waiting(args={"record": KEY}), "clarify"),
    ("Your revenue is 20 million today. Start it?", waiting(goal_name="Win 20 deals"), "clarify"),
])
def test_any_other_figure_is_still_held_back(text, state, kind):
    assert shown(text, state, kind) == UNGROUNDED_FALLBACK


def test_figures_are_the_same_however_they_are_written():
    assert figures_in({"a": ["$5,000", 12.5], "b": KEY, "c": True, "d": None}) == {"5000", "12.5"}
