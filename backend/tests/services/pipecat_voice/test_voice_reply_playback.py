"""Per-reply playback accounting: labelled segments, word timings, client reports."""
from __future__ import annotations

import asyncio
import json

import pytest
from pipecat.frames.frames import Frame, InterruptionFrame, TTSAudioRawFrame, TTSTextFrame
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.asyncio.task_manager import TaskManager
from pipecat.utils.base_object import BaseObject

from app.services.pipecat_voice.playback_report_serializer import (
    PlaybackReportingSerializer,
    handle_playback_report,
)
from app.services.pipecat_voice.spoken_text_tap import SpokenTextLedger, SpokenTextTapProcessor
from app.services.pipecat_voice.voice_reply_playback import (
    ANSWER,
    FILLER,
    PROGRESS,
    ReplyPlayback,
    VoicePlaybackTracker,
    strip_non_answer_speech,
)

RATE = 24000


def _audio_ms(ms: float) -> TTSAudioRawFrame:
    frames = int(RATE * ms / 1000)
    return TTSAudioRawFrame(b"\x00\x00" * frames, RATE, 1)


def _reply_with_filler() -> ReplyPlayback:
    reply = ReplyPlayback(reply_id=1)
    reply.add_text("Sure, let me look. ", FILLER)
    reply.add_text("Let me check your CRM. ", PROGRESS)
    reply.add_text("Revenue was up twelve percent.", ANSWER)
    reply.add_text(" Churn fell to two percent.", ANSWER)
    return reply


def test_segments_merge_by_kind_and_answer_text_excludes_filler_and_progress():
    reply = _reply_with_filler()
    assert [s.kind for s in reply.segments] == [FILLER, PROGRESS, ANSWER]
    assert reply.has_non_answer()
    assert reply.answer_text_upto(None) == "Revenue was up twelve percent. Churn fell to two percent."
    cut = reply.draft.index("twelve")
    assert reply.answer_text_upto(cut) == "Revenue was up"
    # Cut inside the filler: no answer heard at all.
    assert reply.answer_text_upto(5) == ""
    assert reply.non_answer_texts() == ["Sure, let me look.", "Let me check your CRM."]


def test_unknown_kind_is_treated_as_answer():
    reply = ReplyPlayback(reply_id=1)
    reply.add_text("Hello there.", "something-else")
    assert reply.segments[0].kind == ANSWER


def test_spoken_words_align_to_the_draft_and_stamp_first_audio_per_kind():
    reply = _reply_with_filler()
    kinds_seen: list[list[str]] = []
    t = 0.0
    for word in "Sure, let me look. Let me check your CRM. Revenue was up".split():
        reply.note_audio(int(RATE * 0.25) * 2, RATE)
        t += 0.25
        kinds_seen.append(reply.note_spoken_word(word, t))
    assert kinds_seen[0] == [FILLER]
    assert kinds_seen[4] == [PROGRESS]
    assert kinds_seen[9] == [ANSWER]
    assert sum(1 for k in kinds_seen if k) == 3
    assert reply.first_audio_at[FILLER] < reply.first_audio_at[PROGRESS] < reply.first_audio_at[ANSWER]
    # Each word records how much audio had been sent when it passed the tap.
    assert reply.word_marks[0][0] == pytest.approx(250.0)


def test_played_ms_maps_to_heard_text_through_word_timings():
    reply = _reply_with_filler()
    for word in "Sure, let me look. Let me check your CRM. Revenue was up twelve percent.".split():
        reply.note_spoken_word(word, 0.0)
        reply.note_audio(int(RATE * 0.2) * 2, RATE)  # 200 ms per word
    # Words 0..9 started at 0, 200, ..., 1800 ms: "Revenue" is word 9 (1800-2000 ms).
    # A word is heard only once all of its audio has played.
    offset, method = reply.char_offset_for_played_ms(1900)
    assert method == "word_timings"
    assert reply.answer_text_upto(offset) == ""
    offset, _ = reply.char_offset_for_played_ms(2000)
    assert reply.answer_text_upto(offset) == "Revenue"
    offset, _ = reply.char_offset_for_played_ms(2250)
    assert reply.answer_text_upto(offset) == "Revenue was"
    # "percent." is the last timed word: it ends a sentence, so the audio after
    # it is its own and it is heard once all audio sent has played...
    offset, _ = reply.char_offset_for_played_ms(2800)
    assert reply.answer_text_upto(offset) == "Revenue was up twelve percent."
    # ...whereas a last timed word inside a sentence has no known end yet.
    reply.add_text(" And", ANSWER)
    reply.note_spoken_word("And", 0.0)
    reply.note_audio(int(RATE * 0.2) * 2, RATE)
    reply.add_text(" more.", ANSWER)
    offset, _ = reply.char_offset_for_played_ms(3000)
    assert reply.answer_text_upto(offset) == "Revenue was up twelve percent."
    offset, _ = reply.char_offset_for_played_ms(100)
    assert reply.answer_text_upto(offset) == ""


def test_word_positions_come_from_tts_output_order_not_the_transport_clock() -> None:
    from types import SimpleNamespace

    from app.services.pipecat_voice.json_audio_serializer import REPLY_ID_ATTR
    from app.services.pipecat_voice.spoken_text_tap import GeneratedSpeechTapProcessor

    async def _go() -> None:
        session = SimpleNamespace(audio_context_replies={"ctx-1": 1})
        tracker = VoicePlaybackTracker(reply_id_getter=lambda: 2)  # reply 2 already generating
        tracker.note_assistant_text("Sure. ", FILLER, reply_id=1)
        tracker.note_assistant_text("Revenue was up.", ANSWER, reply_id=1)
        gen = GeneratedSpeechTapProcessor(tracker, voice_session=session)
        await BaseObject.setup(gen, TaskManager())
        async def _drop(frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
            return None

        gen.push_frame = _drop  # type: ignore[method-assign]
        for word in ("Sure.", "Revenue", "was", "up."):
            await gen.process_frame(TTSTextFrame(text=word, aggregated_by="word", context_id="ctx-1"), FrameDirection.DOWNSTREAM)
            frame = _audio_ms(200)
            setattr(frame, REPLY_ID_ATTR, 1)
            await gen.process_frame(frame, FrameDirection.DOWNSTREAM)
        reply = tracker.reply(1, create=False)
        assert reply.generated_audio_ms == pytest.approx(800)
        assert [round(ms) for ms, _ in reply.word_marks] == [0, 200, 400, 600]
        # The post-transport tap no longer adds its own (clock-skewed) marks.
        reply.note_spoken_word("Revenue", 0.0)
        assert len(reply.word_marks) == 4
        assert reply.answer_text_upto(reply.char_offset_for_played_ms(590)[0]) == "Revenue"
        assert reply.answer_text_upto(reply.char_offset_for_played_ms(600)[0]) == "Revenue was"
        assert reply.answer_text_upto(reply.char_offset_for_played_ms(800)[0]) == "Revenue was up."

    asyncio.run(_go())


def test_the_final_word_is_heard_once_all_of_the_replys_audio_played():
    reply = ReplyPlayback(reply_id=1)
    reply.add_text("Revenue was up.", ANSWER)
    for word in ("Revenue", "was", "up."):
        reply.note_spoken_word(word, 0.0)
        reply.note_audio(int(RATE * 0.2) * 2, RATE)
    assert reply.answer_text_upto(reply.char_offset_for_played_ms(590)[0]) == "Revenue was"
    assert reply.answer_text_upto(reply.char_offset_for_played_ms(600)[0]) == "Revenue was up."


def test_disconnect_offset_uses_the_last_report_but_never_more_than_was_sent():
    from app.services.pipecat_voice.voice_reply_playback import disconnect_heard_offset

    reply = ReplyPlayback(reply_id=1)
    reply.add_text("one two three four five six", ANSWER)
    for word in ("one", "two", "three", "four"):
        reply.note_spoken_word(word, 0.0)
        reply.note_audio(int(RATE * 0.2) * 2, RATE)  # 800 ms sent
    offset, meta = disconnect_heard_offset(reply)
    # Server estimate: "four" is still arriving (not the final word): three
    # sent. With no browser report, whether any of it was heard is unknown.
    assert meta["heard_source"] == "unknown"
    assert reply.answer_text_upto(offset) == "one two three"
    reply.apply_client_report({"reply_id": 1, "played_ms": 450})
    offset, meta = disconnect_heard_offset(reply)
    assert meta["heard_source"] == "client_playback"
    assert reply.answer_text_upto(offset) == "one two"


def test_played_ms_without_word_timings_spreads_characters_over_sent_audio():
    reply = ReplyPlayback(reply_id=1)
    reply.add_text("abcd efgh ijkl mnop", ANSWER)
    reply.note_audio(int(RATE * 1.0) * 2, RATE)  # 1 s sent, no words timed
    offset, method = reply.char_offset_for_played_ms(500)
    assert method == "char_spread"
    # Half the characters, moved back to the end of the last whole word.
    assert reply.draft[:offset] == "abcd efgh"
    offset, _ = reply.char_offset_for_played_ms(600)  # lands inside "ijkl"
    assert reply.draft[:offset] == "abcd efgh"
    assert reply.char_offset_for_played_ms(1000)[0] == len(reply.draft)
    assert reply.char_offset_for_played_ms(0)[0] == 0


def test_spoken_word_that_differs_from_the_draft_never_over_claims():
    reply = ReplyPlayback(reply_id=1)
    reply.add_text("It costs $5 per seat.", ANSWER)
    # "five bucks" is not the spoken form the formatter produces ("5 dollars",
    # see test_spoken_formatting), so it cannot align.
    for word in ("It", "costs", "five", "bucks"):
        reply.note_spoken_word(word, 0.0)
    # "five bucks" did not align: heard stays at "It costs".
    assert reply.draft[: reply.word_marks[-1][1]] == "It costs"
    reply.note_spoken_word("per", 0.0)
    assert reply.draft[: reply.word_marks[-1][1]] == "It costs $5 per"


def test_strip_non_answer_speech_removes_only_spoken_filler_sentences():
    phrases = ["Sure, let me look.", "Let me check your CRM."]
    spoken = "Sure let me look. Let me check your CRM. Revenue was up twelve percent."
    assert strip_non_answer_speech(spoken, phrases) == "Revenue was up twelve percent."
    assert strip_non_answer_speech("Sure, let me look.", phrases) == ""
    untouched = "I can look into that for you."
    assert strip_non_answer_speech(untouched, phrases) == untouched
    assert strip_non_answer_speech(untouched, []) == untouched


@pytest.mark.asyncio
async def test_tracker_waits_for_the_interrupted_client_report():
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: 4)
    tracker.note_assistant_text("Revenue was up.", ANSWER)
    tracker.note_audio_frame(_audio_ms(900))
    tracker.mark_interrupted(4)

    async def _report_later() -> None:
        await asyncio.sleep(0.02)
        tracker.note_client_report(
            {"type": "playback.progress", "reply_id": 4, "played_ms": 640, "received_ms": 900, "interrupted": True}
        )

    task = asyncio.create_task(_report_later())
    reply = await tracker.wait_for_client_report(4, timeout_s=1.0)
    await task
    assert reply is not None
    assert reply.client_played_ms == 640
    assert reply.client_received_ms == 900
    assert reply.interrupted and reply.client_interrupted


@pytest.mark.asyncio
async def test_tracker_returns_none_when_no_report_arrives():
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: 2)
    tracker.note_assistant_text("Hello.", ANSWER)
    tracker.note_audio_frame(_audio_ms(200))
    # A periodic (not interrupted) report is not the cut position.
    tracker.note_client_report({"reply_id": 2, "played_ms": 100, "interrupted": False})
    assert await tracker.wait_for_client_report(2, timeout_s=0.01) is None
    assert await tracker.wait_for_client_report(99, timeout_s=0.01) is None


def test_tracker_ignores_malformed_reports_and_keeps_played_monotonic():
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: 1)
    tracker.note_assistant_text("Hi.", ANSWER)
    tracker.note_audio_frame(_audio_ms(500))
    assert tracker.note_client_report({"reply_id": "1", "played_ms": 10}) is False
    assert tracker.note_client_report({"reply_id": True, "played_ms": 10}) is False
    assert tracker.note_client_report({"reply_id": 1, "played_ms": -5}) is False
    assert tracker.note_client_report({"reply_id": 1, "played_ms": "nan"}) is False
    assert tracker.note_client_report({"reply_id": 1, "played_ms": 300}) is True
    assert tracker.note_client_report({"reply_id": 1, "played_ms": 200}) is True
    assert tracker.reply(1, create=False).client_played_ms == 300


def test_audio_and_words_follow_the_reply_stamped_on_the_frame_not_the_current_reply():
    from app.services.pipecat_voice.json_audio_serializer import REPLY_ID_ATTR
    from app.services.pipecat_voice.voice_reply_playback import AUDIO_REPLY_ID_ATTR

    assert AUDIO_REPLY_ID_ATTR == REPLY_ID_ATTR
    rid = {"value": 1}
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: rid["value"])
    tracker.note_assistant_text("Revenue was up.", ANSWER)
    rid["value"] = 2  # the next reply is already generating
    tracker.note_assistant_text("Next answer.", ANSWER)
    frame = _audio_ms(500)
    setattr(frame, REPLY_ID_ATTR, 1)  # still reply 1's audio being played out
    tracker.note_audio_frame(frame)
    tracker.note_spoken_word("Revenue")
    one = tracker.reply(1, create=False)
    two = tracker.reply(2, create=False)
    assert one.sent_audio_ms == pytest.approx(500)
    assert two.sent_audio_ms == 0
    assert one.word_marks and not two.word_marks


def test_unstamped_audio_falls_back_to_the_current_reply():
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: 3)
    tracker.note_assistant_text("Hi.", ANSWER)
    tracker.note_audio_frame(_audio_ms(100))
    assert tracker.reply(3, create=False).sent_audio_ms == pytest.approx(100)


def test_tracker_keeps_a_bounded_number_of_replies():
    rid = {"value": 0}
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: rid["value"])
    for n in range(1, 20):
        rid["value"] = n
        tracker.note_assistant_text("x", ANSWER)
    assert tracker.reply(1, create=False) is None
    assert tracker.reply(19, create=False) is not None


def test_playback_report_handler_routes_reports_and_passes_everything_else():
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: 3)
    tracker.note_assistant_text("Hi.", ANSWER)
    tracker.note_audio_frame(_audio_ms(200))
    report = json.dumps({"type": "playback.progress", "reply_id": 3, "played_ms": 120})
    assert handle_playback_report(report, tracker) is True
    assert tracker.reply(3, create=False).client_played_ms == 120
    assert handle_playback_report(json.dumps({"type": "interrupt"}), tracker) is False
    assert handle_playback_report(b"\xff\xfe", tracker) is False
    # A broken report is consumed, never turned into a frame or an error.
    assert handle_playback_report('{"type": "playback.progress", "reply_id": ', tracker) is False


@pytest.mark.asyncio
async def test_reporting_serializer_consumes_reports_and_keeps_other_messages():
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: 1)
    tracker.note_assistant_text("Hi.", ANSWER)
    tracker.note_audio_frame(_audio_ms(100))
    ser = PlaybackReportingSerializer(playback_tracker=tracker)
    frame = await ser.deserialize(
        json.dumps({"type": "playback.progress", "reply_id": 1, "played_ms": 50, "interrupted": True})
    )
    assert frame is None
    assert tracker.reply(1, create=False).client_interrupted is True
    interrupt = await ser.deserialize(json.dumps({"type": "interrupt"}))
    assert isinstance(interrupt, InterruptionFrame)


@pytest.mark.asyncio
async def test_tap_feeds_sent_audio_and_word_timings_to_the_tracker():
    first: list[tuple[str, int | None]] = []
    tracker = VoicePlaybackTracker(
        reply_id_getter=lambda: 5, on_first_audio=lambda kind, at, rid: first.append((kind, rid))
    )
    tracker.note_assistant_text("One moment. ", FILLER)
    tracker.note_assistant_text("It is sunny.", ANSWER)
    ledger = SpokenTextLedger()
    tap = SpokenTextTapProcessor(ledger, playback=tracker)
    await BaseObject.setup(tap, TaskManager())

    async def _noop(frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        return None

    tap.push_frame = _noop  # type: ignore[method-assign]
    for word in ("One", "moment.", "It", "is", "sunny."):
        await tap.process_frame(TTSTextFrame(text=word, aggregated_by="word"), FrameDirection.DOWNSTREAM)
        await tap.process_frame(_audio_ms(100), FrameDirection.DOWNSTREAM)

    reply = tracker.reply(5, create=False)
    assert reply.sent_audio_ms == pytest.approx(500.0)
    assert ledger.snapshot() == "One moment. It is sunny."
    assert first == [(FILLER, 5), (ANSWER, 5)]
    assert tracker.last_audio_activity is not None
    assert tracker.non_answer_phrases() == ["One moment."]


def test_client_reports_are_clamped_to_what_was_sent_and_received():
    reply = ReplyPlayback(reply_id=1)
    reply.add_text("one two three", ANSWER)
    reply.note_audio(int(RATE * 0.5) * 2, RATE)  # 500 ms sent
    reply.apply_client_report({"reply_id": 1, "played_ms": 5000, "received_ms": 9000})
    assert reply.client_received_ms == pytest.approx(540)  # sent + frame slack
    assert reply.client_played_ms == pytest.approx(540)
    reply2 = ReplyPlayback(reply_id=2)
    reply2.add_text("one two three", ANSWER)
    reply2.note_audio(int(RATE * 1.0) * 2, RATE)
    reply2.apply_client_report({"reply_id": 2, "played_ms": 800, "received_ms": 300})
    assert reply2.client_played_ms == pytest.approx(340), "never more played than received"
    # Late, out-of-order reports never move played backwards.
    reply2.apply_client_report({"reply_id": 2, "played_ms": 100, "received_ms": 900})
    assert reply2.client_played_ms == pytest.approx(340)


def test_premature_positive_playback_report_does_not_claim_first_audio() -> None:
    reply = ReplyPlayback(reply_id=1)
    assert not reply.apply_client_report({"played_ms": 5000, "received_ms": 5000, "interrupted": True})
    assert reply.client_reports == 0
    assert not reply.client_interrupted
    assert reply.client_played_ms is None
    # A real interruption before receiving anything is still reportable.
    assert reply.apply_client_report({"played_ms": 0, "received_ms": 0, "interrupted": True})
    assert reply.client_played_ms == 0
    assert reply.client_interrupted


def test_non_boolean_interrupt_marker_cannot_settle_cut_history():
    reply = ReplyPlayback(reply_id=1)
    reply.note_audio(24000, 24000)
    assert reply.apply_client_report({"played_ms": 10, "interrupted": "false"})
    assert reply.client_played_ms == 10
    assert not reply.client_interrupted
    assert not reply.apply_client_report({"played_ms": True})
    assert reply.apply_client_report({"played_ms": 20, "interrupted": True})
    assert reply.client_interrupted


@pytest.mark.asyncio
async def test_interruption_cut_stays_fixed_even_if_later_progress_arrives():
    from app.services.pipecat_voice.voice_reply_playback import disconnect_heard_offset

    generation = 1
    tracker = VoicePlaybackTracker(reply_id_getter=lambda: generation)
    tracker.note_assistant_text("One two three four five six.", ANSWER)
    tracker.note_audio_frame(_audio_ms(1000))
    tracker.mark_interrupted(1)
    ser = PlaybackReportingSerializer(playback_tracker=tracker)

    async def deliver(**message):
        return await ser.deserialize(json.dumps({"type": "playback.progress", "reply_id": 1, **message}))

    # A receive-only message cannot settle what the person heard.
    assert await deliver(received_ms=500, interrupted=True) is None
    assert await tracker.wait_for_client_report(1, timeout_s=0) is None
    assert await deliver(received_ms=900, played_ms=350, interrupted=True) is None
    cut = await tracker.wait_for_client_report(1, timeout_s=0)
    assert cut is not None
    assert cut.client_played_ms == 350
    before = disconnect_heard_offset(cut)

    assert await deliver(received_ms=1000, played_ms=950) is None
    assert await deliver(received_ms=1000, played_ms=990, interrupted=True) is None
    assert (cut.client_received_ms, cut.client_played_ms, cut.client_reports) == (900, 350, 1)
    assert disconnect_heard_offset(cut) == before

    generation = 2
    tracker.note_assistant_text("Here is the next answer.", ANSWER)
    tracker.note_audio_frame(_audio_ms(300))
    assert tracker.note_client_report({"reply_id": 2, "played_ms": 100})


@pytest.mark.parametrize("cut_ms, expected", [(0, ""), (200, "one")])
def test_final_cut_is_authoritative_over_earlier_periodic_progress(cut_ms, expected):
    reply = ReplyPlayback(reply_id=1)
    reply.add_text("one two three", ANSWER)
    for word in ("one", "two", "three"):
        reply.note_spoken_word(word, 0.0)
        reply.note_audio(int(RATE * 0.2) * 2, RATE)

    assert reply.apply_client_report({"played_ms": 420, "received_ms": 600})
    assert reply.apply_client_report({"played_ms": 400})
    assert reply.client_played_ms == 420
    assert reply.apply_client_report({"played_ms": cut_ms, "received_ms": 600, "interrupted": True})
    assert reply.client_played_ms == cut_ms
    assert not reply.apply_client_report({"played_ms": 580})
    assert not reply.apply_client_report({"played_ms": 580, "interrupted": True})
    offset, method = reply.char_offset_for_played_ms(reply.client_played_ms)
    assert method == "word_timings"
    assert reply.answer_text_upto(offset) == expected
