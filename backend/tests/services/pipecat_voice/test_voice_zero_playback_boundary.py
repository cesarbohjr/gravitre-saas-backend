"""An explicit zero-playback boundary never inherits word clock tolerance."""
import pytest

from app.services.pipecat_voice.voice_reply_playback import ReplyPlayback, disconnect_heard_offset


@pytest.mark.parametrize("generated_clock", [True, False])
def test_zero_played_is_never_audible_even_with_a_short_timed_word(generated_clock):
    reply = ReplyPlayback(reply_id=7)
    reply.add_text("No.")
    if generated_clock:
        reply.note_generated_word("No")
        reply.note_generated_audio(128, 16000)
    else:
        reply.note_spoken_word("No", 0.0)
    reply.note_audio(128, 16000)
    assert reply.apply_client_report({"played_ms": 0, "received_ms": 4, "interrupted": True})

    assert reply.char_offset_for_played_ms(0) == (0, "word_timings")
    offset, evidence = disconnect_heard_offset(reply)
    assert reply.answer_text_upto(offset) == ""
    assert evidence["heard_source"] == "client_playback"
    assert evidence["client_played_ms"] == 0
    assert reply.answer_text_upto(reply.char_offset_for_played_ms(4)[0]) == "No."
