"""A spoken request asked again is answered again: the model does not see its
earlier answer to that request (live reconnect re-asks pointed at "my previous
message" while it did)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from app.operators.stream_events import AssistantStreamComplete
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.services.pipecat_voice.spoken_repeat import (
    is_spoken_repeat,
    without_answers_to_repeat,
)

ASK = "Please rewrite this welcome note: welcome to the team, Alex."
HEARD_AGAIN = "please rewrite this welcome note welcome to the team alec"
HISTORY = [
    {"role": "user", "content": ASK},
    {"role": "assistant", "content": "Here's a warmer version: Welcome aboard, Alex!"},
    {"role": "user", "content": "Now draft a reply to Dana about Friday."},
    {"role": "assistant", "content": "Hi Dana, Friday works."},
]


def test_earlier_answers_to_the_repeated_request_are_left_out_and_everything_else_kept() -> None:
    assert is_spoken_repeat(HEARD_AGAIN, HISTORY)
    assert without_answers_to_repeat(HEARD_AGAIN, HISTORY) == [HISTORY[0], HISTORY[2], HISTORY[3]]


def test_short_replies_and_new_requests_are_not_repeats() -> None:
    history = [{"role": "user", "content": "yes"}, {"role": "assistant", "content": "Sent."}]
    assert not is_spoken_repeat("yes", history)
    assert not is_spoken_repeat("send it to Dana", [{"role": "user", "content": "send it to Dana"}])
    assert not is_spoken_repeat("send the invoice to Dana", [{"role": "user", "content": "send the invoice to Dana"}])
    assert not is_spoken_repeat("Now draft a reply to Sam about Monday.", HISTORY[:2])


def _run_turn(messages: list[dict[str, Any]]) -> tuple[dict[str, Any], MagicMock]:
    seen: dict[str, Any] = {}

    async def _stream(**kwargs: Any):
        seen.update(kwargs)
        yield AssistantStreamComplete(full_content="", tool_results=[], react_result=None, model="test")

    intelligence = type("I", (), {"execute_task_streaming": staticmethod(_stream)})()
    service = GravitreCognitiveLLMService(
        app_settings=SimpleNamespace(voice_slow_tool_notice_seconds=0, voice_deep_ack_seconds=0.6),
        org_id="00000000-0000-4000-8000-000000000001",
        user_id="00000000-0000-4000-8000-000000000002",
    )
    coordinator = MagicMock()
    coordinator.has_pending_run = False
    coordinator.adopt.return_value = None
    service._speculative_coordinator = coordinator
    service.push_frame = AsyncMock()
    service.start_ttfb_metrics = AsyncMock()
    service.stop_ttfb_metrics = AsyncMock()
    service._push_narration_speech = AsyncMock()  # type: ignore[method-assign]
    service._push_llm_text = AsyncMock()  # type: ignore[method-assign]
    context = SimpleNamespace(get_messages=lambda: messages)
    with patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=intelligence), patch(
        "app.services.shared_turn_preparation.guard_spoken_turn", new=AsyncMock(return_value=None)
    ), patch("app.services.shared_turn_preparation.build_turn_system_prompt", return_value=""):
        asyncio.run(service._run_gravitre_turn(context))
    return seen, coordinator


def test_a_repeated_spoken_request_reaches_the_brain_without_the_earlier_answer() -> None:
    seen, coordinator = _run_turn([*HISTORY[:2], {"role": "user", "content": HEARD_AGAIN}])
    history = seen["conversation_history"] or []
    assert [m["role"] for m in history] == ["user"], "the earlier answer is not shown to the model"
    coordinator.cancel.assert_called()
    coordinator.adopt.assert_not_called()


def test_a_new_request_keeps_the_full_history_and_speculation() -> None:
    seen, coordinator = _run_turn([*HISTORY[:2], {"role": "user", "content": "Now draft a reply to Sam about Monday."}])
    assert [m["role"] for m in seen["conversation_history"]] == ["user", "assistant"]
    coordinator.cancel.assert_not_called()


# Core review of bb08f6b11: an approval read-back, an action outcome or a
# refusal is never hidden, and an action request is never filtered at all.
def test_an_exact_repeat_of_an_action_keeps_its_outcome_visible() -> None:
    ask = "Send the March invoice to Dana now please"
    history = [{"role": "user", "content": ask},
               {"role": "assistant", "content": "Done, I sent the March invoice to Dana."}]
    assert not is_spoken_repeat(ask, history)
    assert without_answers_to_repeat(ask, history) == history


def test_a_one_word_change_does_not_hide_a_pending_approval() -> None:
    history = [{"role": "user", "content": "Mark the Acme deal as closed won in the CRM"},
               {"role": "assistant", "content": "Want me to mark the Acme deal as closed won? Say yes to confirm."}]
    assert not is_spoken_repeat("Mark the Acme deal as closed lost in the CRM", history)


def test_a_repeated_content_request_keeps_an_earlier_refusal_or_approval_question() -> None:
    ask = "Please summarize the board notes from Monday for me"
    for earlier in ("Sorry, I can't open the board notes from here.",
                    "Should I pull the board notes from Drive first?"):
        history = [{"role": "user", "content": ask}, {"role": "assistant", "content": earlier}]
        assert is_spoken_repeat(ask, history)
        assert without_answers_to_repeat(ask, history) == history, earlier


def test_a_content_request_with_an_action_anywhere_is_not_filtered() -> None:
    from app.services.pipecat_voice.spoken_repeat import is_content_request

    assert is_content_request("Please rewrite this welcome note: welcome to the team, Alex.")
    assert is_content_request("Draft a reply to Dana about Friday's meeting")
    for action in ("Draft a reply to Dana about Friday and send it",
                   "Rewrite the welcome note and then email it to Alex",
                   "Summarize the call notes and save them to the account"):
        assert not is_content_request(action), action


def test_a_warm_content_answer_is_not_mistaken_for_a_refusal_or_outcome() -> None:
    # Paid run 49183832191: "can't wait" in a rewritten welcome note kept the
    # earlier answer visible and the re-ask pointed at "my previous message".
    ask = "Please rewrite this welcome note in a warmer tone: Welcome to the team, Alex."
    for earlier in ("Welcome aboard, Alex! We can't wait to work with you.",
                    "Alex, we're thrilled you joined us. The whole team has been looking forward to it.",
                    "So glad you're here, Alex. Consider this the note we sent everyone, but warmer."):
        history = [{"role": "user", "content": ask}, {"role": "assistant", "content": earlier}]
        assert without_answers_to_repeat(ask, history) == history[:1], earlier
    for kept in ("Done, I sent the March invoice to Dana.", "I've scheduled it for Friday.",
                 "Sorry, I can't open the board notes from here.", "Should I pull the notes first?",
                 "The invoice was sent to Dana this morning.", "I don't have access to that folder.",
                 # Core review of 1f358a607: plain reports and refusals.
                 "Sent the invoice to Dana.", "Okay, it's sent.", "It's been scheduled for Friday.",
                 "I've drafted it and sent it.", "I emailed Dana the invoice.",
                 "I couldn't open the board notes.", "That's not something I can do.",
                 "I already did that earlier.", "Ready to send it when you are?",
                 "That's done.", "I texted Sam the address.", "I invited Dana to Friday's call.",
                 "I wasn't able to reach the CRM.", "The sync failed to finish.",
                 "Your invoice is on its way to Dana.", "Unfortunately that failed."):
        history = [{"role": "user", "content": ask}, {"role": "assistant", "content": kept}]
        assert without_answers_to_repeat(ask, history) == history, kept
