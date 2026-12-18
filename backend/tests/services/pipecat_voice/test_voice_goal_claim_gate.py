"""voice_goal_claim_gate: unsupported affirmative Goal claims are withheld, everything else passes."""
from __future__ import annotations

import pytest

from app.config import Settings
from app.services.pipecat_voice.voice_goal_claim_gate import (
    GoalClaimGate,
    is_unsupported_goal_claim,
)


@pytest.mark.parametrize("sentence", [
    "Good news, you've hit your SLA goal.",
    "You met your target this month!",
    "Your goal has been achieved.",
    "We exceeded the quota.",
    "You're on track for your SLA goal.",
    "That's been credited to your goal.",
    "You’ve reached your objective.",
])
def test_affirmative_goal_claims_are_held(sentence: str) -> None:
    assert is_unsupported_goal_claim(sentence)


@pytest.mark.parametrize("sentence", [
    "Let me look at your SLA goal.",
    "You haven't hit your SLA goal yet.",
    "You're not on track for that goal.",
    "Did you hit your goal?",
    "Once you hit your target, I'll let you know.",
    "You need to resolve 10 more tickets to hit your goal.",
    "Are we going to hit quota this month?",
    "So far you've closed 31,500 against a quota of 40,000.",
    "Treat it as a rough benchmark, not a target.",
    "You hit the deadline.",
    "That's where it stands.",
])
def test_everything_else_passes(sentence: str) -> None:
    assert not is_unsupported_goal_claim(sentence)


def test_text_is_released_a_sentence_at_a_time_and_a_claim_is_dropped() -> None:
    gate = GoalClaimGate()
    assert gate.feed("Good news, you've ") == ""
    assert gate.feed("hit your SLA goal.") == ""
    assert gate.feed(" Let me look") == ""
    assert gate.feed(" at it. Here") == " Let me look at it."
    assert gate.flush() == " Here"
    assert gate.dropped == ["Good news, you've hit your SLA goal."]


def test_decimals_do_not_end_a_sentence() -> None:
    gate = GoalClaimGate()
    assert gate.feed("It stands at 66.7 percent") == ""
    assert gate.feed(" now. Next") == "It stands at 66.7 percent now."


def test_a_discarded_gate_says_nothing_held() -> None:
    gate = GoalClaimGate()
    gate.feed("Everything is fine and")
    gate.discard()
    assert gate.flush() == ""


def test_scrub_removes_only_dropped_sentences() -> None:
    gate = GoalClaimGate()
    gate.feed("Good news, you've hit your SLA goal. That's where it stands.")
    gate.flush()
    full = "Good news, you've hit your SLA goal. That's where it stands."
    assert gate.scrub(full) == "That's where it stands."
    assert GoalClaimGate().scrub(full) == full


def test_settings_default_off() -> None:
    assert Settings.model_fields["voice_goal_claim_gate_v1"].default is False


@pytest.mark.parametrize("claim", [
    "It isn't close, you hit your SLA goal.",
    "You hit your goal, and I don’t know whether Sam did.",
    "You didn't miss your deadline, but hit your SLA goal.",
    "If you didn't meet the deadline, we'll investigate; you hit your SLA goal.",
    "You haven't met quota, but we reached our target.",
    "Your team beat its target, but I didn't expect it.",
])
def test_other_clause_negation_does_not_release_goal_claim(claim: str) -> None:
    from app.services.pipecat_voice.voice_goal_claim_gate import without_goal_claims

    gate = GoalClaimGate()
    for fragment in (claim[:10], claim[10:]):
        assert gate.feed(fragment) == ""
    assert gate.flush() == ""
    assert gate.scrub(claim) == ""
    assert without_goal_claims(claim + " I'll check the record.") == "I'll check the record."


@pytest.mark.parametrize("text", [
    "You haven't met quota, but you might reach your target.",
    "You didn't say you hit your target.",
    "I can't confirm whether we finished on time and you hit your SLA goal.",
    "If it's late, you hit your target only with an extension.",
])
def test_qualified_goal_language_is_preserved(text: str) -> None:
    assert not is_unsupported_goal_claim(text)
