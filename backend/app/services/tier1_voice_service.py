"""Voice adapters — ElevenLabs TTS + Deepgram STT.

HTTP batch paths remain for read-aloud / mic-stop. Streaming paths feed the
realtime voice session (Deepgram live WS + ElevenLabs stream).
"""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx

from app.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Process-scoped ElevenLabs HTTP client — reuse TCP/TLS across TTS calls so
# HTTP duplex TTFA does not pay a fresh connect on every speakable chunk.
# Pipecat already warms a WS; this is the equivalent for the HTTP stream path.
_elevenlabs_client: httpx.Client | None = None
_elevenlabs_client_lock = threading.Lock()


def _get_elevenlabs_http_client(timeout: httpx.Timeout | float) -> httpx.Client:
    global _elevenlabs_client
    with _elevenlabs_client_lock:
        if _elevenlabs_client is None or _elevenlabs_client.is_closed:
            _elevenlabs_client = httpx.Client(
                timeout=timeout,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return _elevenlabs_client


def reset_elevenlabs_http_client_for_tests() -> None:
    """Close and clear the shared client (unit tests only)."""
    global _elevenlabs_client
    with _elevenlabs_client_lock:
        if _elevenlabs_client is not None and not _elevenlabs_client.is_closed:
            _elevenlabs_client.close()
        _elevenlabs_client = None

# Shortcut keys (env-overridable). Full library is voice_library_service.
# The default is Talia. "sarah" and "eric" stay as the names people's choices were saved under: the provider removed those two
# voices at the end of 2026, and the owner chose Talia and Eddie in their place.
DEFAULT_VOICES: dict[str, dict[str, str]] = {
    "sarah": {
        "id": "OZ0L6eISlOejga3XjDFt",
        "label": "Talia",
        "description": "The standard voice, in place of Sarah",
    },
    "rachel": {
        "id": "21m00Tcm4TlvDq8ikWAM",
        "label": "Rachel",
        "description": "Clear professional female",
    },
    "adam": {
        "id": "pNInz6obpgDQGcFmaJgB",
        "label": "Adam",
        "description": "Clear professional male",
    },
    "josh": {
        "id": "TxGEqnHWrfWFTfGW9XjX",
        "label": "Josh",
        "description": "Conversational male",
    },
    "eric": {
        "id": "l7kNoIfnJKPg7779LI2t",
        "label": "Eddie",
        "description": "In place of Eric",
    },
}

# Honest latency targets (not marketing sub-300ms claims).
LATENCY_TARGETS_MS = {
    "deepgram_stt_partial_ms": (150, 300),
    "elevenlabs_flash_ttfb_ms": (75, 255),
    "end_to_end_feels_human_ms": (700, 900),
}

# Natural conversational baseline shared by HTTP + Pipecat.
# Keep style exaggeration off: ElevenLabs recommends style=0 for general use,
# while ~0.5 stability / ~0.75 similarity is the common starting point. The
# previous 0.25/0.4 profile amplified per-chunk variation on an already
# fragmented stream, which made turn-to-turn delivery less coherent.
CONVERSATIONAL_VOICE_SETTINGS: dict[str, float | bool] = {
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "use_speaker_boost": True,
}

# Per-tier delivery. Only stability moves (lower = livelier, higher = steadier);
# style stays 0 because ElevenLabs notes style adds latency and the 0.25-style
# profile above made chunked delivery less coherent. Medium is the baseline.
VOICE_TIER_STABILITY: dict[str, float] = {"light": 0.4, "medium": 0.5, "deep": 0.6}


def voice_stability_for_tier(tier: str | None) -> float:
    """ElevenLabs stability for a conversational tier; unknown tiers use the baseline."""
    return VOICE_TIER_STABILITY.get(
        str(tier or "").strip().lower(), float(CONVERSATIONAL_VOICE_SETTINGS["stability"])
    )


class VoiceProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_class: str | None = None,
        provider: str | None = None,
        upstream_status: int | None = None,
        provider_detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_class = error_class or (
            "billing"
            if status_code == 402
            else "auth"
            if status_code == 401
            else "rate_limit"
            if status_code == 429
            else "service_failure"
        )
        self.provider = provider
        self.upstream_status = upstream_status
        self.provider_detail = provider_detail


def _raise_upstream(provider: str, resp: httpx.Response) -> None:
    from app.services.voice_provider_errors import classify_upstream_http_error

    raise classify_upstream_http_error(
        provider=provider,
        status_code=resp.status_code,
        body_text=resp.text or "",
    )


def _pipecat_import_available() -> bool:
    try:
        import pipecat  # noqa: F401

        return True
    except ImportError:
        return False


def _pipecat_ws_hint(settings: Settings) -> str:
    """Absolute wss/ws base for browser clients (no path). Empty when unknown."""
    raw = (getattr(settings, "api_public_url", None) or "").strip().rstrip("/")
    if not raw:
        raw = "https://api.gravitre.app"
    if raw.startswith("https://"):
        return "wss://" + raw[len("https://") :]
    if raw.startswith("http://"):
        return "ws://" + raw[len("http://") :]
    if raw.startswith("wss://") or raw.startswith("ws://"):
        return raw
    return f"wss://{raw}"


def _pipecat_stt_status(settings: Settings) -> dict[str, Any]:
    """Honest STT primary/fallback advertisement for /api/voice/status."""
    try:
        from app.services.pipecat_voice.stt_factory import (
            resolve_pipecat_stt_fallback,
            resolve_pipecat_stt_provider,
            stt_meta,
        )

        primary = resolve_pipecat_stt_provider(settings)
        fallback = resolve_pipecat_stt_fallback(settings)
        meta = stt_meta(primary)
        return {
            **meta,
            "fallback_enabled": bool(getattr(settings, "voice_pipecat_stt_fallback_enabled", True)),
            "fallback_provider": stt_meta(fallback).get("stt_provider"),
            "fallback_key": fallback,
        }
    except Exception:  # noqa: BLE001
        return {
            "stt_provider": "deepgram_flux",
            "stt_model": "flux-general-en",
            "fallback_enabled": True,
            "fallback_provider": "deepgram_nova3",
        }


def voice_status(settings: Settings) -> dict[str, Any]:
    voices = _resolved_voices(settings)
    return {
        "tts_provider": "elevenlabs" if (settings.elevenlabs_api_key or "").strip() else None,
        "stt_provider": "deepgram" if (settings.deepgram_api_key or "").strip() else None,
        "tts_enabled": bool((settings.elevenlabs_api_key or "").strip()),
        "stt_enabled": bool((settings.deepgram_api_key or "").strip()),
        "voices": [
            {"key": k, "id": v["id"], "label": v["label"], "description": v["description"]}
            for k, v in voices.items()
        ],
        "default_voice": settings.elevenlabs_default_voice or "sarah",
        "default_tts_model": (settings.elevenlabs_tts_model or "eleven_flash_v2_5").strip(),
        "write_confirm_policy": "nl_yes_same_path_as_text",
        "write_confirm_note": (
            "Spoken confirmation becomes text and must hit the same awaiting_confirm "
            "classifier / execute endpoint as typed chat. Spoken yes alone does not "
            "bypass the write gate."
        ),
        "architecture": "streaming_voice_session_over_unified_turn",
        "pipecat_enabled": bool(getattr(settings, "voice_pipecat_enabled", False)),
        "pipecat_available": _pipecat_import_available(),
        "pipecat_ws_path": "/api/voice/pipecat/ws",
        "pipecat_ws_hint": _pipecat_ws_hint(settings),
        "pipecat_architecture": (
            "pipecat_deepgram_cognitive_elevenlabs"
            if bool(getattr(settings, "voice_pipecat_enabled", False))
            else None
        ),
        "default_orchestration": (
            "pipecat"
            if bool(getattr(settings, "voice_pipecat_enabled", False))
            else "http_session_turn"
        ),
        "pipecat_ws_clients_accepted": bool(getattr(settings, "voice_pipecat_enabled", False)),
        "pipecat_stt": _pipecat_stt_status(settings),
        "pipecat_tts": {
            "model": (settings.elevenlabs_tts_model or "eleven_flash_v2_5").strip(),
            "transport": "websocket" if bool(getattr(settings, "voice_pipecat_enabled", False)) else "http_stream",
        },
        "realtime_bar_ms": 300,
        "latency_targets_ms": LATENCY_TARGETS_MS,
        "honest_expectation": (
            "Honest end-to-end target ~700–900ms (feels human). Deepgram STT ~150–300ms; "
            "ElevenLabs Flash v2.5 first-byte ~75–255ms. Not a sub-300ms claim."
        ),
        "entitlement": {
            "model": "plan_included",
            "org_toggle": "subscriptions.voice_enabled",
            "meson_purchase_gate": False,
            "use_vs_configure": (
                "B1: with org voice ON (default), Lite seats USE voice mode on agents "
                "assigned to their department; CONFIGURE (assign/change voice, turn-taking, "
                "Voice Design) requires full or department-manager seat."
            ),
        },
        "error_classes": ["billing", "auth", "rate_limit", "service_failure"],
        "entitlement_decision_needed": False,
        "phase1_mic_capture": {
            "agc_v2": bool(getattr(settings, "voice_agc_v2", False)),
            "mic_telemetry_v1": bool(getattr(settings, "voice_mic_telemetry_v1", False)),
            "preroll_v2": bool(getattr(settings, "voice_preroll_v2", False)),
            "preroll_ms": int(getattr(settings, "voice_preroll_ms", 300) or 300),
            "mic_selector_v1": bool(getattr(settings, "voice_mic_selector_v1", False)),
            "near_far_v1": bool(getattr(settings, "voice_near_far_v1", False)),
        },
        "phase2_echo_noise": {
            "mic_silent_tap_v2": bool(getattr(settings, "voice_mic_silent_tap_v2", True)),
            "echo_test_mode": bool(getattr(settings, "voice_echo_test_mode", False)),
            "krisp_enabled": bool(getattr(settings, "voice_krisp", False)),
            "krisp_configured": bool(
                (getattr(settings, "krisp_viva_filter_model_path", None) or "").strip()
            ),
        },
        "phase3_turn_stt": _phase3_turn_stt_status(settings),
        "phase4_latency": _phase4_latency_status(settings),
        "phase5_conversational_polish": _phase5_polish_status(settings),
    }


def _phase5_polish_status(settings: Settings) -> dict[str, Any]:
    from app.services.pipecat_voice.voice_conversational_polish import (
        resolve_conversational_polish_flags,
    )

    return resolve_conversational_polish_flags(settings)


def _phase4_latency_status(settings: Settings) -> dict[str, Any]:
    from app.services.pipecat_voice.voice_latency_tuning import (
        TTS_AB_EVAL_MODELS,
        resolve_voice_speculative_tuning,
        resolve_voice_tts_ab_eval,
        resolve_voice_tts_chunk_tuning,
    )

    spec = resolve_voice_speculative_tuning(settings)
    chunk = resolve_voice_tts_chunk_tuning(settings)
    ab = resolve_voice_tts_ab_eval(settings)
    return {
        "speculative_v2": spec.v2_enabled,
        "speculative_min_chars": spec.min_chars,
        "speculative_prefix_adopt": spec.prefix_adopt,
        "speculative_prefix_max_words": spec.prefix_max_extra_words,
        "tts_chunk_v2": chunk.v2_enabled,
        "tts_chunk_min_chars": chunk.min_chars,
        "tts_ab_v1": ab.enabled,
        "tts_ab_model": ab.model,
        "tts_ab_allowed_models": sorted(TTS_AB_EVAL_MODELS),
    }


def _phase3_turn_stt_status(settings: Settings) -> dict[str, Any]:
    from app.services.pipecat_voice.voice_keyterm_service import (
        FLUX_TURN_PRESETS,
        resolve_flux_eot_settings,
        resolve_flux_turn_mode_label,
    )

    mode = resolve_flux_turn_mode_label(settings)
    eager, eot = resolve_flux_eot_settings(settings)
    return {
        "keyterms_v1": bool(getattr(settings, "voice_keyterms_v1", False)),
        "keyterms_max": int(getattr(settings, "voice_keyterms_max", 50) or 50),
        "flux_turn_mode": mode,
        "flux_turn_mode_valid": mode in FLUX_TURN_PRESETS if mode else None,
        "flux_eager_eot": eager,
        "flux_eot": eot,
    }


def _resolved_voices(settings: Settings) -> dict[str, dict[str, str]]:
    out = {k: dict(v) for k, v in DEFAULT_VOICES.items()}
    overrides = {
        "sarah": settings.elevenlabs_voice_sarah,
        "rachel": settings.elevenlabs_voice_rachel,
        "adam": settings.elevenlabs_voice_adam,
        "josh": settings.elevenlabs_voice_josh,
        "eric": settings.elevenlabs_voice_eric,
    }
    for key, vid in overrides.items():
        if (vid or "").strip():
            # An old setting may still name a voice that is gone.
            out[key]["id"] = RETIRED_VOICES[vid.strip()][1] if vid.strip() in RETIRED_VOICES else vid.strip()
    return out


# Voices the provider removed at the end of 2026: the name each was saved under, and the voice the owner chose in its place.
RETIRED_VOICES: dict[str, tuple[str, str, str]] = {
    "EXAVITQu4vr4xnSDxMaL": ("sarah", "OZ0L6eISlOejga3XjDFt", "Talia"),
    "cjVigY5qzO86Huf0OWal": ("eric", "l7kNoIfnJKPg7779LI2t", "Eddie"),
    "JBFqnCBsd6RMkjVDRZzb": ("george", "6WwXjDDEMyNmFG95zycZ", "Eldrin"),
    "onwK4e9ZLuTAKqWW03F9": ("daniel", "fnYMz3F5gMEDGMWcH1ex", "Finley"),
    "pqHfZKP75CvOlQylNhV4": ("bill", "FrS6cKLB1wg4WYgPa9GW", "Wyatt"),
    "XrExE9yKIg1WjnnlVkGX": ("matilda", "QtY3JBOUKEB5xzrRfOKc", "Maisie"),
    "cgSgspJ2msm6clMCkdW9": ("jessica", "g7LVvkPWALzPxOQbF6OE", "Jade"),
}
_RETIRED_NAMES = {name: old for old, (name, _new, _label) in RETIRED_VOICES.items()}


# Voices the provider has just said don't exist, and until when that's believed. Kept in this process only.
_MISSING_VOICES: dict[str, float] = {}
_MISSING_FOR_S = 3600.0
_NO_SUCH_VOICE = re.compile(r"voice_(?:id_)?(?:not_found|does_not_exist)|voice(?:_id| with voice_id)\s+\S+ (?:does not exist|was not found)", re.I)


def _missing(voice_id: str) -> bool:
    return _MISSING_VOICES.get(voice_id, 0.0) > time.monotonic()


def _replacement(settings: Settings, voice_id: str) -> str:
    """The voice that took this one's place, if it was removed. The owner's setting for that name wins; any other id is left alone."""
    if voice_id not in RETIRED_VOICES:
        return voice_id
    name, new, _label = RETIRED_VOICES[voice_id]
    return _resolved_voices(settings).get(name, {}).get("id") or new


def _lookup(settings: Settings, voice_key: str | None) -> tuple[str, str]:
    """(name or id asked for, provider id), before any missing voice is replaced."""
    voices = _resolved_voices(settings)
    requested = (voice_key or settings.elevenlabs_default_voice or "sarah").strip()
    key = requested.lower()
    if key not in voices:
        if key in _RETIRED_NAMES:
            return key, _replacement(settings, _RETIRED_NAMES[key])
        if len(requested) >= 16:
            # ElevenLabs voice IDs are case-sensitive; never lowercase raw IDs.
            return requested, _replacement(settings, requested)
        key = "sarah"
    return key, voices[key]["id"]


def replace_missing_voice(settings: Settings, voice_id: str, provider_said: str) -> str | None:
    """The default voice, if the provider said this one doesn't exist; None for any other failure.

    Someone who picked a voice that is gone hears the default one, not silence. Their choice stays saved, and is tried
    again an hour later.
    """
    default = _lookup(settings, None)[1]
    if not _NO_SUCH_VOICE.search(provider_said or "") or voice_id == default:
        return None
    _MISSING_VOICES[voice_id] = time.monotonic() + _MISSING_FOR_S
    logger.warning("voice_missing_at_provider voice_id=%s spoken_by=%s", voice_id, default)
    return default


def current_voice_id(settings: Settings, voice_id: str, *, replace_missing: bool = True) -> str:
    """The voice that speaks for a saved id: its replacement if the provider removed it, else the same one. The saved choice isn't changed."""
    voice_id = _replacement(settings, voice_id)
    return _lookup(settings, None)[1] if replace_missing and _missing(voice_id) else voice_id


def resolve_voice_id(settings: Settings, voice_key: str | None) -> tuple[str, str]:
    key, voice_id = _lookup(settings, voice_key)
    return key, current_voice_id(settings, voice_id)


def _resolve_synthesis_voice(
    settings: Settings, voice_key: str | None, exact_voice_id: bool, *, replace_missing: bool = True
) -> tuple[str, str]:
    """(key, provider voice id) for one synthesis request.

    ``exact_voice_id`` marks ``voice_key`` as an opaque, case-sensitive provider
    voice id: it is sent verbatim and never read as a preset name or replaced
    by the default, unless the provider removed that voice. Without it, resolution is ``resolve_voice_id`` as before.
    """
    if not exact_voice_id:
        key, voice_id = _lookup(settings, voice_key)
        return key, current_voice_id(settings, voice_id, replace_missing=replace_missing)
    exact = (voice_key or "").strip()
    if not exact:
        raise VoiceProviderError("voice ID is required", status_code=400, error_class="validation")
    return exact, current_voice_id(settings, exact, replace_missing=replace_missing)


def _replaced_by(asked: str, spoken: str) -> str | None:
    """The name of the voice that spoke in place of the exact one asked for, or None if that one spoke."""
    if asked not in RETIRED_VOICES or spoken == asked:
        return None
    _name, new, label = RETIRED_VOICES[asked]
    return label if spoken == new else "another voice"


def synthesize_speech(
    settings: Settings,
    *,
    text: str,
    voice_key: str | None = None,
    model_id: str | None = None,
    expression_tier: str | None = None,
    http_client: httpx.Client | None = None,
    exact_voice_id: bool = False,
    this_voice_only: bool = False,
) -> tuple[bytes, str, dict[str, Any]]:
    """``this_voice_only``: fail if the voice is gone, rather than speak in the default one. A preview must."""
    api_key = (settings.elevenlabs_api_key or "").strip()
    if not api_key:
        raise VoiceProviderError(
            "ElevenLabs TTS is not configured",
            status_code=503,
            error_class="not_configured",
            provider="elevenlabs",
        )
    clean = (text or "").strip()
    if not clean:
        raise VoiceProviderError("text is required", status_code=400, error_class="validation")
    if len(clean) > 5000:
        clean = clean[:5000]
    key, voice_id = _resolve_synthesis_voice(settings, voice_key, exact_voice_id, replace_missing=not this_voice_only)
    asked = (voice_key or "").strip()
    model = (model_id or settings.elevenlabs_tts_model or "eleven_flash_v2_5").strip()
    # Prefer Flash v2.5 naming; accept legacy turbo alias.
    if model in {"eleven_turbo_v2_5", "eleven_turbo_v2"}:
        model = "eleven_flash_v2_5"
    # Non-stream path also needs an explicit enum — bare mpeg is rejected (403).
    fmt, accept = normalize_elevenlabs_output_format("mp3_44100_128")
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format={fmt}"
    headers = {
        "xi-api-key": api_key,
        "Accept": accept,
        "Content-Type": "application/json",
    }
    body = {
        "text": clean,
        "model_id": model,
        "voice_settings": expressive_voice_settings(expression_tier),
    }
    client = http_client or _get_elevenlabs_http_client(60.0)
    resp = client.post(url, headers=headers, json=body)
    if resp.status_code >= 400 and this_voice_only and _NO_SUCH_VOICE.search(resp.text or ""):
        raise VoiceProviderError(
            "This voice isn't available any more. Choose another one.",
            status_code=404,
            error_class="voice_gone",
            provider="elevenlabs",
            upstream_status=resp.status_code,
        )
    if resp.status_code >= 400 and (other := replace_missing_voice(settings, voice_id, resp.text)):
        voice_id = other
        resp = client.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format={fmt}", headers=headers, json=body)
    if resp.status_code >= 400:
        _raise_upstream("ElevenLabs", resp)
    meta = {
        "provider": "elevenlabs",
        "voice_key": key,
        "request_id": resp.headers.get("request-id") or resp.headers.get("x-request-id"),
        "voice_id": voice_id,
        "replaced_by": _replaced_by(asked, voice_id),
        "model": model,
        "bytes": len(resp.content),
        "content_type": "audio/mpeg",
    }
    return resp.content, "audio/mpeg", meta


def normalize_elevenlabs_output_format(output_format: str | None) -> tuple[str, str]:
    """Map legacy / alias formats to ElevenLabs-accepted ``output_format`` values.

    ElevenLabs rejects bare ``mpeg`` (403 invalid_output_format). Browser duplex
    and batch TTS must use an explicit mp3_* enum; PSTN uses ``ulaw_8000``.
    Returns ``(api_output_format, http_accept)``.
    """
    raw = (output_format or "mp3_44100_128").strip().lower()
    if raw in {"ulaw", "ulaw_8000", "mulaw", "mulaw_8000"}:
        return "ulaw_8000", "audio/basic"
    if raw in {"alaw", "alaw_8000"}:
        return "alaw_8000", "audio/basic"
    # Legacy Accept-style / shorthand aliases → concrete mp3 enum.
    if raw in {"mpeg", "mp3", "audio/mpeg", "mp3_44100_128"}:
        return "mp3_44100_128", "audio/mpeg"
    if raw.startswith("mp3_") or raw.startswith("opus_") or raw.startswith("pcm_") or raw.startswith("m4a_"):
        accept = "audio/basic" if raw.startswith("pcm_") else "audio/mpeg"
        return raw, accept
    # Unknown → safest browser default (never send bare "mpeg").
    return "mp3_44100_128", "audio/mpeg"


def expressive_voice_settings(tier: str | None = None) -> dict[str, float | bool]:
    """Conservative, bounded prosody control for legacy ElevenLabs HTTP TTS.

    Use stability to vary delivery without introducing the extra latency and
    inconsistent chunk-to-chunk emphasis associated with style exaggeration.
    """
    settings = dict(CONVERSATIONAL_VOICE_SETTINGS)
    settings["stability"] = voice_stability_for_tier(tier)
    return settings


def synthesize_speech_stream(
    settings: Settings,
    *,
    text: str,
    voice_key: str | None = None,
    model_id: str | None = None,
    output_format: str = "mp3_44100_128",
    expression_tier: str | None = None,
    exact_voice_id: bool = False,
) -> Iterator[bytes]:
    """Stream audio chunks from ElevenLabs as soon as first byte is available.

    output_format: ``mp3_44100_128`` (browser; legacy ``mpeg`` alias ok) or
    ``ulaw_8000`` (Twilio Media Streams).
    """
    api_key = (settings.elevenlabs_api_key or "").strip()
    if not api_key:
        raise VoiceProviderError(
            "ElevenLabs TTS is not configured",
            status_code=503,
            error_class="not_configured",
            provider="elevenlabs",
        )
    clean = (text or "").strip()
    if not clean:
        raise VoiceProviderError("text is required", status_code=400, error_class="validation")
    if len(clean) > 5000:
        clean = clean[:5000]
    _key, voice_id = _resolve_synthesis_voice(settings, voice_key, exact_voice_id)
    model = (model_id or settings.elevenlabs_tts_model or "eleven_flash_v2_5").strip()
    if model in {"eleven_turbo_v2_5", "eleven_turbo_v2"}:
        model = "eleven_flash_v2_5"
    fmt, accept = normalize_elevenlabs_output_format(output_format)
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream?output_format={fmt}"
    headers = {
        "xi-api-key": api_key,
        "Accept": accept,
        "Content-Type": "application/json",
    }
    body = {
        "text": clean,
        "model_id": model,
        "voice_settings": expressive_voice_settings(expression_tier),
        "optimize_streaming_latency": 3,
    }
    timeout = httpx.Timeout(connect=5.0, read=20.0, write=20.0, pool=10.0)
    client = _get_elevenlabs_http_client(timeout)
    with client.stream("POST", url, headers=headers, json=body) as resp:
        if resp.status_code >= 400:
            # Need body for classification
            _ = resp.read()
            if not replace_missing_voice(settings, voice_id, resp.text):
                _raise_upstream("ElevenLabs", resp)
        else:
            for chunk in resp.iter_bytes(chunk_size=2048):
                if chunk:
                    yield chunk
            return
    # Nothing was spoken yet: say it once more, now in the default voice.
    yield from synthesize_speech_stream(
        settings, text=text, voice_key=None, model_id=model_id, output_format=output_format, expression_tier=expression_tier,
    )


def transcribe_audio(
    settings: Settings,
    *,
    audio_bytes: bytes,
    content_type: str = "audio/webm",
    filename: str = "audio.webm",
    http_client: httpx.Client | None = None,
) -> tuple[str, dict[str, Any]]:
    api_key = (settings.deepgram_api_key or "").strip()
    if not api_key:
        raise VoiceProviderError(
            "Deepgram STT is not configured",
            status_code=503,
            error_class="not_configured",
            provider="deepgram",
        )
    if not audio_bytes:
        raise VoiceProviderError("audio is required", status_code=400, error_class="validation")
    model = (settings.deepgram_stt_model or "nova-2").strip()
    url = (
        f"https://api.deepgram.com/v1/listen?model={model}"
        "&smart_format=true&punctuate=true&utterances=true&vad_events=true"
    )
    headers = {
        "Authorization": f"Token {api_key}",
        "Content-Type": content_type or "application/octet-stream",
    }
    from contextlib import nullcontext
    with (nullcontext(http_client) if http_client is not None else httpx.Client(timeout=60.0)) as client:
        resp = client.post(url, headers=headers, content=audio_bytes)
    if resp.status_code >= 400:
        _raise_upstream("Deepgram", resp)
    data = resp.json()
    transcript = ""
    try:
        transcript = (
            data["results"]["channels"][0]["alternatives"][0].get("transcript") or ""
        ).strip()
    except (KeyError, IndexError, TypeError):
        transcript = ""
    meta = {
        "provider": "deepgram",
        "request_id": (data.get("metadata") or {}).get("request_id"),
        "model": model,
        "filename": filename,
        "audio_bytes": len(audio_bytes),
        "content_type": content_type,
    }
    return transcript, meta


def deepgram_live_ws_url(settings: Settings, *, pstn: bool = False) -> str:
    """WebSocket URL for streaming STT with VAD events.

    Browser/desktop uses linear16 @ 16 kHz. PSTN (Twilio Media Streams) uses
    mulaw @ 8 kHz — same Deepgram model, no second STT vendor decision.
    """
    model = (settings.deepgram_stt_model or "nova-2").strip()
    if pstn:
        encoding = "mulaw"
        sample_rate = 8000
    else:
        encoding = "linear16"
        sample_rate = 16000
    return (
        f"wss://api.deepgram.com/v1/listen?model={model}"
        f"&encoding={encoding}&sample_rate={sample_rate}&channels=1"
        "&interim_results=true&punctuate=true&smart_format=true"
        "&vad_events=true&utterance_end_ms=1000&endpointing=300"
    )


def mint_deepgram_live_credentials(
    settings: Settings,
    *,
    ttl_seconds: int = 60,
    pstn: bool = False,
) -> dict[str, Any]:
    """Mint a short-lived Deepgram JWT for WebSocket STT (browser or PSTN bridge)."""
    key = (settings.deepgram_api_key or "").strip()
    if not key:
        raise VoiceProviderError(
            "Deepgram API key not configured",
            status_code=503,
            error_class="not_configured",
            provider="deepgram",
        )
    ttl = max(15, min(int(ttl_seconds or 60), 120))
    url = deepgram_live_ws_url(settings, pstn=pstn)
    try:
        with httpx.Client(timeout=12.0) as client:
            resp = client.post(
                "https://api.deepgram.com/v1/auth/grant",
                headers={
                    "Authorization": f"Token {key}",
                    "Content-Type": "application/json",
                },
                json={"ttl_seconds": ttl},
            )
    except httpx.HTTPError as exc:
        raise VoiceProviderError(
            f"Deepgram grant failed: {exc}",
            status_code=502,
            error_class="service_failure",
            provider="deepgram",
        ) from exc
    if resp.status_code >= 400:
        raise VoiceProviderError(
            f"Deepgram grant HTTP {resp.status_code}",
            status_code=502,
            error_class="service_failure",
            provider="deepgram",
            upstream_status=resp.status_code,
        )
    data = resp.json() if resp.content else {}
    access_token = str(data.get("access_token") or data.get("token") or "").strip()
    if not access_token:
        # Fallback: some projects lack grant — do not return the master key to browsers.
        raise VoiceProviderError(
            "Deepgram temporary token unavailable for this project",
            status_code=503,
            error_class="not_configured",
            provider="deepgram",
        )
    encoding = "mulaw" if pstn else "linear16"
    sample_rate = 8000 if pstn else 16000
    return {
        "ws_url": url,
        "access_token": access_token,
        "authorization": f"Bearer {access_token}",
        "expires_in_seconds": int(data.get("expires_in") or ttl),
        "encoding": encoding,
        "sample_rate": sample_rate,
        "provider": "deepgram",
        "pstn": pstn,
        "pipeline": "live_ws_into_session_turn",
    }
