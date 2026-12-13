"""The Voice development/integration acceptance profile, checked against what a session served (VS01/VS02).

Qualification evidence names the profile it ran on. The source defaults do not
say what a deployment runs, so the profile is read off the session's own
``session.ready`` message (pipeline.py ``session_meta``), never inferred. A
missing or different value is reported as a mismatch, not assumed to match.

This module only reads; it changes no setting and enables no provider.
"""
from __future__ import annotations

from typing import Any

from app.core.safe_dict import safe_normalize_stored_dict

# Gravitre PCM over the Pipecat websocket, Deepgram Flux STT, ElevenLabs Flash v2.5
# at 24 kHz: the approved development/integration baseline. Native WebRTC is a
# separate, matched comparison lane, never this profile.
ACCEPTANCE_PROFILE: dict[str, Any] = {
    "architecture": "pipecat_deepgram_cognitive_elevenlabs",
    "media_transport": "websocket_pcm16_json",
    "stt_provider": "deepgram_flux",
    "stt_model": "flux-general-en",
    "tts_model": "eleven_flash_v2_5",
    "tts_output_sample_rate": 24000,
    "webrtc_eval_production": False,
}

# Without browser playback reports, heard text is a server estimate: audible
# history is unconfirmed, never a pass on delivered-text parity.
AUDIBLE_HISTORY_KEY = "playback_grounded_history_v1"


def assess_session_profile(session_ready: dict[str, Any] | None) -> dict[str, Any]:
    """Compare one session's ``session.ready`` metadata with the acceptance profile.

    Returns ``matches`` (bool), ``mismatches`` (``{key: {"expected", "served"}}``,
    ``served`` is ``None`` when the session did not report the key), ``stt_fallback``
    (the reason when the session fell back from its primary STT), ``audible_history``
    (``grounded`` or ``unconfirmed``) and ``served`` (the reported values).
    """
    meta = session_ready if isinstance(session_ready, dict) else {}
    mismatches: dict[str, dict[str, Any]] = {}
    served: dict[str, Any] = {}
    for key, expected in ACCEPTANCE_PROFILE.items():
        value = meta.get(key) if key in meta else None
        served[key] = value
        if key not in meta or value != expected:
            mismatches[key] = {"expected": expected, "served": value}
    stt_fallback = None
    if meta.get("stt_fallback_from"):
        stt_fallback = str(meta.get("stt_fallback_reason") or "primary_failed")
        mismatches.setdefault(
            "stt_fallback_from", {"expected": None, "served": meta.get("stt_fallback_from")}
        )
    audible = "grounded" if meta.get(AUDIBLE_HISTORY_KEY) is True else "unconfirmed"
    return {
        "matches": not mismatches,
        "mismatches": mismatches,
        "stt_fallback": stt_fallback,
        "audible_history": audible,
        "served": served,
        "effective_flags": safe_normalize_stored_dict(meta, key="effective_flags"),
    }
