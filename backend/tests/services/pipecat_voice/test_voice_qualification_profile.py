"""VS01/VS02: the acceptance profile is explicit and read off what the session served."""
from __future__ import annotations

import inspect

from app.config import Settings
from app.services.pipecat_voice import pipeline
from app.services.pipecat_voice.voice_qualification_profile import (
    ACCEPTANCE_PROFILE,
    AUDIBLE_HISTORY_KEY,
    assess_session_profile,
)


def _served(**overrides):
    meta = {**ACCEPTANCE_PROFILE, AUDIBLE_HISTORY_KEY: True, "effective_flags": {"voice_x_v1": False}}
    meta.update(overrides)
    return meta


def test_source_defaults_are_what_the_audit_records():
    # Pins the checked source defaults (audit VS01/VS02); hosted values come from session.ready.
    fields = Settings.model_fields
    assert fields["voice_pipecat_enabled"].default is False  # route is opt-in
    assert fields["voice_pipecat_stt"].default == "flux"
    assert fields["elevenlabs_tts_model"].default == "eleven_flash_v2_5"
    assert fields["voice_playback_grounded_history_v1"].default is False  # audible history opt-in


def test_the_session_meta_reports_every_profile_key():
    # The assessor reads only keys pipeline.py puts in session.ready; the STT
    # keys arrive there through stt_meta (``**stt_info``), checked below.
    source = inspect.getsource(pipeline)
    assert "**stt_info" in source
    for key in (*ACCEPTANCE_PROFILE, AUDIBLE_HISTORY_KEY, "effective_flags"):
        if key.startswith("stt_"):
            continue
        assert f'"{key}"' in source, key
    from app.services.pipecat_voice.stt_factory import stt_meta

    flux = stt_meta("flux")
    assert flux["stt_provider"] == ACCEPTANCE_PROFILE["stt_provider"]
    assert flux["stt_model"] == ACCEPTANCE_PROFILE["stt_model"]
    assert pipeline.LIVE_VOICE_OUTPUT_SAMPLE_RATE == ACCEPTANCE_PROFILE["tts_output_sample_rate"]


def test_a_matching_grounded_session_qualifies_its_profile():
    result = assess_session_profile(_served())
    assert result["matches"] is True and result["mismatches"] == {}
    assert result["audible_history"] == "grounded"
    assert result["effective_flags"] == {"voice_x_v1": False}


def test_grounded_history_off_leaves_audible_history_unconfirmed():
    result = assess_session_profile(_served(**{AUDIBLE_HISTORY_KEY: False}))
    assert result["matches"] is True  # the route profile still matches...
    assert result["audible_history"] == "unconfirmed"  # ...but heard text is not proven


def test_stt_fallback_is_a_mismatch_with_its_reason():
    meta = _served(stt_provider="deepgram_nova3", stt_model="nova-3-general",
                   stt_fallback_from="flux", stt_fallback_reason="flux_unavailable")
    result = assess_session_profile(meta)
    assert result["matches"] is False
    assert result["stt_fallback"] == "flux_unavailable"
    assert set(result["mismatches"]) >= {"stt_provider", "stt_model", "stt_fallback_from"}


def test_a_different_transport_or_tts_model_is_a_mismatch():
    for key, value in (("media_transport", "webrtc"), ("tts_model", "eleven_v3")):
        result = assess_session_profile(_served(**{key: value}))
        assert result["matches"] is False
        assert result["mismatches"][key] == {"expected": ACCEPTANCE_PROFILE[key], "served": value}


def test_missing_keys_are_never_assumed_to_match():
    result = assess_session_profile({})
    assert result["matches"] is False
    assert set(result["mismatches"]) == set(ACCEPTANCE_PROFILE)
    assert all(m["served"] is None for m in result["mismatches"].values())
    assert result["audible_history"] == "unconfirmed"
    assert assess_session_profile(None)["matches"] is False
