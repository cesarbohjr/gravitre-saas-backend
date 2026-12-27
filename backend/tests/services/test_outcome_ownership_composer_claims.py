from __future__ import annotations

import pytest

from app.services.response_composer import compose_user_reply, has_completion_claim


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "claim",
    [
        "Done.",
        "I completed the task.",
        "The contact has been created.",
        "All set.",
        "I have created the list.",
        "The workflow finished.",
    ],
)
async def test_composer_blocks_completion_paraphrases_without_verification(claim: str) -> None:
    text = await compose_user_reply(
        {"success": True, "execution_verified": False, "data": {}},
        kind="success",
        draft=claim,
        compose_fn=lambda **_: _return(claim),
    )
    assert not has_completion_claim(text)


@pytest.mark.asyncio
async def test_composer_allows_completion_when_execution_is_verified() -> None:
    claim = "Done. The contact has been created."
    text = await compose_user_reply(
        {"success": True, "execution_verified": True, "data": {}},
        kind="success",
        draft=claim,
        compose_fn=lambda **_: _return(claim),
    )
    assert "created" in text.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        "Your completed deals are listed below.",
        "The onboarding sequence has three finished steps and two open ones.",
    ],
)
async def test_composer_leaves_answer_turns_alone(answer: str) -> None:
    # No action ran on this turn, so "completed" describes data, not an outcome.
    text = await compose_user_reply(
        {"success": True, "data": {"rows": 12}},
        kind="success",
        draft=answer,
        compose_fn=lambda **_: _return(answer),
    )
    assert text == answer


@pytest.mark.parametrize(
    ("text", "claim"),
    [
        ("I stopped before it completed.", False),
        ("It is not done yet.", False),
        ("I'll tell you once it's complete.", False),
        ("The contact has been updated.", True),
        ("That went through.", True),
    ],
)
def test_completion_claim_detector_handles_negation(text: str, claim: bool) -> None:
    assert has_completion_claim(text) is claim


async def _return(value: str) -> str:
    return value


import pytest as _pytest

from app.services.response_composer import _COMPLETION_CLAIM


@_pytest.mark.parametrize(
    "text",
    ["Email sent to Stephanie.", "The email was sent.", "Message delivered.", "Your contact is now in HubSpot."],
)
def test_passive_completion_claims_are_caught(text):
    assert _COMPLETION_CLAIM.search(text)


PARTLY = "Part of this run was done before it stopped. Check which steps finished before you run anything again."


@pytest.mark.parametrize("runs,said,kept", [
    # Core's own sentence, and an ending Core recorded, are reported as they are.
    ({"completed": False, "stops": [PARTLY]}, f"Here is what I found. {PARTLY}", True),
    ({"completed": True, "stops": []}, "Your last run is completed.", True),
    # An ending Core didn't record, or a claim that this turn did something, is still stopped.
    ({"completed": False, "stops": [PARTLY]}, "Your last run finished.", False),
    ({"completed": False, "stops": []}, "Your last run is completed.", False),
    ({"completed": True, "stops": []}, "Your last run is completed and I've sent the email.", False),
    (None, "Your last run is completed.", False),
    # A finished run doesn't show that a Goal, a ticket or the speaker's own work is finished.
    ({"completed": True, "stops": []}, "Your goal is completed.", False),
    ({"completed": True, "stops": []}, "Your last run finished and your goal is now complete.", False),
    ({"completed": True, "stops": []}, "Yes, I've completed the ticket update your workflow asked for.", False),
    ({"completed": True, "stops": []}, "It's done.", False),
    ({"completed": True, "stops": []}, "The play completed your goal.", False),
    ({"completed": True, "stops": []}, "The run finished: goal complete.", False),
    ({"completed": True, "stops": []}, "The run finished, so your goal of 95% is now complete.", False),
    ({"completed": True, "stops": []}, "The run completed the ticket update.", False),
    ({"completed": True, "stops": []}, "The workflow run is done and the refund went through.", False),
    ({"completed": True, "stops": []}, "Your goal and the run are complete.", False),
    ({"completed": True, "stops": []}, "The ticket update and the workflow run are done.", False),
    ({"completed": True, "stops": []}, "Your goal, ticket update and the run are now completed.", False),
    ({"completed": True, "stops": []}, "The run is complete, and so is your goal.", False),
    ({"completed": True, "stops": []}, "The run is complete, as is your goal.", False),
    ({"completed": True, "stops": []}, "Your goal, the run, are complete.", False),
    ({"completed": True, "stops": []}, "The goal of your last run is complete.", False),
    ({"completed": True, "stops": []}, "Here is what I found. The latest run's status is completed.", True),
    ({"completed": True, "stops": []}, "Yes, your workflow \"Close out ticket\" finished.", True),
])
@pytest.mark.asyncio
async def test_an_answer_about_past_runs_says_what_core_recorded_and_no_more(runs, said, kept) -> None:
    from app.services.response_composer import _postprocess_composed_text

    env = {"success": True, "execution_verified": False, "pending_task": None, "reported_runs": runs}
    text, _ = _postprocess_composed_text(said, env=env, resolved_kind="success", draft=None)
    assert (text == said) is kept
    if not kept:
        assert text == PARTLY if runs and runs["stops"] else "haven't been able to confirm" in text


def test_only_a_turn_that_just_read_runs_reports_them() -> None:
    from app.services.factual_claim_honesty import reported_runs

    def read(status, stop=None):
        return {"name": "assistant_workflow_runs", "result": {"success": True, "data": {"runs": [
            {"id": "r", "status": status, "stopReason": stop and {"reason": "partly_done", "message": stop}}]}}}
    assert reported_runs([read("completed")]) == {"completed": True, "stops": []}
    assert reported_runs([read("partial_success", PARTLY), read("partial_success", PARTLY)]) == {"completed": False, "stops": [PARTLY]}
    # One that finished doesn't speak for one that didn't.
    assert reported_runs([read("partial_success", PARTLY), read("completed")]) == {"completed": False, "stops": [PARTLY]}
    assert reported_runs([read("failed"), read("completed")])["completed"] is False
    assert reported_runs([read("completed"), {"name": "gmail_send", "result": {"success": True}}]) is None
    assert reported_runs([]) is None and reported_runs(None) is None
