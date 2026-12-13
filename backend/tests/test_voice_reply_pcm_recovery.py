import pytest
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession


def eligible():
    s = VoicePipelineSession()
    rid = s.begin_reply()
    s.remember_completed_reply(rid, "A completed answer.")
    s.recovery_settled = True
    return s, rid


def test_recovery_once():
    s, rid = eligible()
    assert s.reserve_reply_recovery(rid, s.connection_token) == "A completed answer."
    assert s.reserve_reply_recovery(rid, s.connection_token) is None


@pytest.mark.parametrize("block", ["unsettled", "pcm", "cancel", "mute", "new", "disconnect", "superseded", "speaking", "working", "foreign", "expired"])
def test_recovery_fences(block, monkeypatch):
    s, rid = eligible()
    token = s.connection_token
    if block == "unsettled": s.recovery_settled = False
    if block == "pcm": s.recovery_pcm_seen = True
    if block == "cancel": s.cancel_reply_audio()
    if block == "mute": s.mute_reply()
    if block == "new": s.begin_reply()
    if block == "disconnect": s.client_connected = False
    if block == "superseded": s.superseded = True
    if block == "speaking": s.user_speaking = True
    if block == "working": s.work_active = True
    if block == "foreign": token = VoicePipelineSession().connection_token
    if block == "expired":
        monkeypatch.setattr("app.services.pipecat_voice.voice_audio_origin.time.monotonic",
                            lambda: s.recovery_record.completed_at + 31)
    assert s.reserve_reply_recovery(rid, token) is None


def test_oversized_reply_not_truncated():
    s = VoicePipelineSession()
    rid = s.begin_reply()
    s.remember_completed_reply(rid, "x" * 8193)
    s.recovery_settled = True
    assert s.reserve_reply_recovery(rid, s.connection_token) is None


def test_recovery_retires_original_contexts():
    s, rid = eligible()
    s.audio_context_replies["original"] = rid
    assert s.reserve_reply_recovery(rid, s.connection_token)
    assert "original" in s.recovery_retired_contexts


def test_recovery_keeps_contexts_already_retired():
    s, rid = eligible()
    s.recovery_retired_contexts.add("retired-earlier")
    s.audio_context_replies["original"] = rid
    assert s.reserve_reply_recovery(rid, s.connection_token)
    assert {"retired-earlier", "original"} <= s.recovery_retired_contexts
