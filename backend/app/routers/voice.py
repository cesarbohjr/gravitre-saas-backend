"""Voice HTTP surface — streaming session, library, custom design, TTS/STT."""

from __future__ import annotations

import json
import time
import uuid
from typing import Annotated, Any, AsyncIterator, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.auth.dependencies import get_current_user, get_org_context
from app.billing.seat_context import assert_agent_voice_use, resolve_seat_context
from app.billing.service import get_supabase_client
from app.billing.voice_access import assert_voice_org_enabled
from app.config import Settings, get_settings
from app.middleware.entitlements import (
    require_seat_context,
    require_voice_configure,
)
from app.services.tier1_voice_service import (
    VoiceProviderError,
    synthesize_speech,
    synthesize_speech_stream,
    transcribe_audio,
    voice_status,
)
from app.services.voice_provider_errors import error_public_payload
from app.services.voice_qa_hooks import (
    QA_FORCE_VOICE_ERROR_HEADER,
    forced_voice_provider_error,
    resolve_qa_force_voice_error,
)


# Plan-included voice (2026-08-08): no Meson $49 purchase gate.
# Org admin may disable via subscriptions.voice_enabled.
# B1: Lite USE vs full/manager CONFIGURE unchanged.
async def _require_voice_org_enabled(
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    client = get_supabase_client(settings)
    voice = assert_voice_org_enabled(client, org_id=org_id) or {}
    if voice.get("trial_quota_reserved"):
        raise HTTPException(
            status_code=402,
            detail="Trial voice requires the browser session with quota enforcement",
        )
    return voice


router = APIRouter(
    prefix="/api/voice",
    tags=["voice"],
    dependencies=[Depends(_require_voice_org_enabled)],
)


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)
    voice: str | None = Field(default=None, description="library key | raw voice id")
    model: str | None = None
    agent_id: str | None = Field(
        default=None, description="Required for Lite USE scoping (assigned agents)"
    )


class TurnEventRequest(BaseModel):
    sensitivity: str | None = "normal"
    event: dict[str, Any]
    state: dict[str, Any] | None = None


class MicDiagnosticsRequest(BaseModel):
    """Phase 1 mic capture telemetry — RMS/SNR/clipping, not raw audio."""

    session_id: str | None = None
    orchestration: str | None = Field(default=None, description="pipecat | http")
    mic_profile: str | None = Field(
        default=None, description="near_field | far_field | auto"
    )
    device_label: str | None = None
    effective_settings: dict[str, Any] | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    event: str | None = Field(
        default="periodic", description="session_start | periodic | session_end"
    )


class PcmOutputDiagnostics(BaseModel):
    """Allowlisted browser observations; never execution or quality authority."""

    player_kind: Literal["worklet", "buffer-source"]
    observed_underruns: int = Field(ge=0, le=1000000)
    rebuffer_events: int = Field(default=0, ge=0, le=1000000)
    rebuffer_ms: int = Field(default=0, ge=0, le=86400000)
    buffered_ms: int = Field(ge=0, le=600000)
    ducked: bool
    duck_transitions: int = Field(ge=0, le=1000000)
    ducked_ms: int = Field(ge=0, le=86400000)
    flush_count: int = Field(ge=0, le=1000000)


class OutputDiagnosticsRequest(BaseModel):
    """Browser audio-output lifecycle telemetry — no audio or transcript content."""

    session_id: str | None = None
    turn_id: str | None = None
    orchestration: str | None = Field(default=None, description="pipecat | http")
    event: str = Field(
        ...,
        description=(
            "audio_missing | audio_silent | output_unavailable | playback_blocked | "
            "playback_started | playback_recovered | playback_continuity"
        ),
    )
    audio_context_state: str | None = None
    pcm_frames_received: int = Field(default=0, ge=0)
    audible_pcm_frames: int = Field(default=0, ge=0)
    max_pcm_peak: int = Field(default=0, ge=0, le=32768)
    fallback_triggered: bool = False
    playback_blocked: bool = False
    browser_audio_playback_started: bool = False
    reply_id: int | None = Field(default=None, ge=0)
    pcm_diagnostics: PcmOutputDiagnostics | None = None


class SessionTurnRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)
    conversation_id: str | None = None
    agent_id: str | None = None
    voice: str | None = None
    model: str | None = None
    history: list[dict[str, Any]] | None = None
    turn_id: str | None = None


class SessionCancelRequest(BaseModel):
    turn_id: str = Field(..., min_length=1, max_length=128)
    conversation_id: str | None = None
    reason: str | None = "barge_in"


class DesignVoiceRequest(BaseModel):
    voice_description: str | None = None
    guided: dict[str, Any] | None = None
    model_id: str = "eleven_ttv_v3"
    auto_generate_text: bool = True
    text: str | None = None
    guidance_scale: float = 5.0
    loudness: float = 0.5
    seed: int | None = None
    should_enhance: bool = True


class SaveCustomVoiceRequest(BaseModel):
    generated_voice_id: str
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = None
    personality_attributes: dict[str, Any] | None = None


class PreviewRequest(BaseModel):
    text: str = Field(
        default="Hi — this is a quick preview of how I'll sound in conversation.",
        min_length=1,
        max_length=500,
    )
    voice: str = Field(..., min_length=1)
    model: str | None = "eleven_flash_v2_5"


class MeterMinutesRequest(BaseModel):
    minutes: float = Field(..., gt=0, le=240)
    source_id: str | None = None
    conversation_id: str | None = None
    agent_id: str | None = None
    stt_seconds: float = 0
    tts_seconds: float = 0


class AcousticAnalyzeRequest(BaseModel):
    # Optional: client may POST multipart instead; this accepts base64 for tests.
    audio_base64: str | None = None
    conversation_id: str | None = None
    agent_id: str | None = None


class AgentVoiceProfileRequest(BaseModel):
    voice_profile: dict[str, Any]


def _http_error(exc: VoiceProviderError) -> HTTPException:
    payload = error_public_payload(exc)
    return HTTPException(
        status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY,
        detail=payload,
    )


@router.get("/status")
def get_voice_status(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.billing.voice_minutes_plan_rates import cogs_report

    status_body = voice_status(settings)
    status_body["cogs_report"] = cogs_report()
    return status_body


@router.post("/mic-diagnostics")
def post_mic_diagnostics(
    body: MicDiagnosticsRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, str]:
    """Best-effort mic level telemetry for Voice 3.0 Phase 1 (no raw recordings)."""
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    if not bool(getattr(settings, "voice_mic_telemetry_v1", False)):
        return {"status": "disabled"}
    user_id = str(user.get("sub") or user.get("id") or "").strip()
    if not user_id:
        return {"status": "skipped"}
    try:
        from app.workflows.audit import write_audit_event

        client = get_supabase_client(settings)
        write_audit_event(
            client,
            org_id,
            user_id,
            "voice.mic.diagnostics",
            "conversation",
            body.session_id or org_id,
            {
                "orchestration": body.orchestration,
                "mic_profile": body.mic_profile,
                "device_label": body.device_label,
                "effective_settings": body.effective_settings or {},
                "metrics": body.metrics,
                "event": body.event or "periodic",
            },
        )
    except Exception:
        pass
    return {"status": "ok"}


@router.post("/output-diagnostics")
def post_output_diagnostics(
    body: OutputDiagnosticsRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, str]:
    """Persist low-volume browser playback evidence for physical voice debugging.

    The payload intentionally excludes transcript text, audio samples, device
    identifiers, access tokens, and provider secrets.
    """
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required",
        )
    allowed = {
        "audio_missing",
        "audio_silent",
        "output_unavailable",
        "playback_blocked",
        "playback_started",
        "playback_recovered",
        "playback_continuity",
    }
    event = str(body.event or "").strip().lower()
    if event not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported voice output diagnostic event",
        )
    user_id = str(
        user.get("sub") or user.get("id") or user.get("user_id") or ""
    ).strip()
    if not user_id:
        return {"status": "skipped"}
    try:
        from app.workflows.audit import write_audit_event

        client = get_supabase_client(settings)
        write_audit_event(
            client,
            str(org_id),
            user_id,
            f"voice.output.{event}",
            "conversation",
            body.session_id or body.turn_id or str(org_id),
            {
                "session_id": body.session_id,
                "turn_id": body.turn_id,
                "orchestration": body.orchestration,
                "audio_context_state": body.audio_context_state,
                "pcm_frames_received": body.pcm_frames_received,
                "audible_pcm_frames": body.audible_pcm_frames,
                "max_pcm_peak": body.max_pcm_peak,
                "fallback_triggered": body.fallback_triggered,
                "playback_blocked": body.playback_blocked,
                "browser_audio_playback_started": body.browser_audio_playback_started,
                "reply_id": body.reply_id,
                "pcm_diagnostics": body.pcm_diagnostics.model_dump() if body.pcm_diagnostics else None,
                "diagnostic_scope": "player_lifetime",
                "client_reported": True,
                "contains_audio": False,
                "contains_transcript": False,
            },
        )
    except Exception:
        # Diagnostics must never make a voice session fail.
        pass
    return {"status": "ok"}


@router.get("/library")
def get_voice_library(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
    category: str | None = None,
    language: str | None = None,
    gender: str | None = None,
    archetype: str | None = None,
) -> dict[str, Any]:
    from app.services.voice_library_service import list_voice_library

    try:
        return list_voice_library(
            settings,
            category=category,
            language=language,
            gender=gender,
            archetype=archetype,
        )
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc


@router.get("/library/recommendations")
def get_voice_recommendations(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
    department: str | None = None,
    model: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    from app.services.voice_library_service import recommend_voices_for_agent

    return {
        "recommendations": recommend_voices_for_agent(
            settings,
            department=department,
            model=model,
            limit=limit,
        ),
        "override_allowed": True,
    }


@router.get("/library/multiplier-audit")
def get_voice_multiplier_audit(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Live GET /v1/voices audit for curated presets — credit multiplier flags."""
    from app.services.voice_library_service import audit_curated_voice_multipliers

    try:
        return audit_curated_voice_multipliers(settings)
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc


def _maybe_qa_force_voice_error(request: Request, settings: Settings) -> None:
    """Raise a synthetic VoiceProviderError when QA force header is active."""
    try:
        forced = resolve_qa_force_voice_error(
            settings,
            header_value=request.headers.get(QA_FORCE_VOICE_ERROR_HEADER),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    if forced:
        raise forced_voice_provider_error(forced)


@router.post("/tts")
def post_tts(
    body: TtsRequest,
    request: Request,
    _user: Annotated[dict, Depends(get_current_user)],
    org: Annotated[str | None, Depends(get_org_context)],
    seat: Annotated[dict, Depends(require_seat_context())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    client = get_supabase_client(settings)
    assert_agent_voice_use(client, seat, org_id=str(org or ""), agent_id=body.agent_id)
    try:
        _maybe_qa_force_voice_error(request, settings)
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc
    started = time.perf_counter()
    try:
        audio, content_type, meta = synthesize_speech(
            settings, text=body.text, voice_key=body.voice, model_id=body.model
        )
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    headers = {
        "X-Voice-Provider": str(meta.get("provider") or ""),
        "X-Voice-Key": str(meta.get("voice_key") or ""),
        "X-Voice-Latency-Ms": str(elapsed_ms),
        "X-Voice-Error-Class": "ok",
        "Cache-Control": "no-store",
    }
    return Response(content=audio, media_type=content_type, headers=headers)


@router.post("/tts/stream")
def post_tts_stream(
    body: TtsRequest,
    request: Request,
    _user: Annotated[dict, Depends(get_current_user)],
    org: Annotated[str | None, Depends(get_org_context)],
    seat: Annotated[dict, Depends(require_seat_context())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    client = get_supabase_client(settings)
    assert_agent_voice_use(client, seat, org_id=str(org or ""), agent_id=body.agent_id)
    try:
        _maybe_qa_force_voice_error(request, settings)
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc

    def gen():
        try:
            for chunk in synthesize_speech_stream(
                settings, text=body.text, voice_key=body.voice, model_id=body.model
            ):
                yield chunk
        except VoiceProviderError as exc:
            # StreamingResponse can't raise mid-flight cleanly for clients that
            # already started; emit empty and log via exception for tests.
            raise _http_error(exc) from exc

    return StreamingResponse(
        gen(),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store", "X-Voice-Stream": "elevenlabs"},
    )


@router.post("/preview")
def post_voice_preview(
    body: PreviewRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Mandatory live audio preview before confirming any voice assignment."""
    started = time.perf_counter()
    try:
        audio, content_type, meta = synthesize_speech(
            settings, text=body.text, voice_key=body.voice, model_id=body.model
        )
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return Response(
        content=audio,
        media_type=content_type,
        headers={
            "X-Voice-Preview": "1",
            "X-Voice-Latency-Ms": str(elapsed_ms),
            "X-Voice-Key": str(meta.get("voice_key") or ""),
            "Cache-Control": "no-store",
        },
    )


@router.post("/stt")
async def post_stt(
    user: Annotated[dict, Depends(get_current_user)],
    org: Annotated[str | None, Depends(get_org_context)],
    seat: Annotated[dict, Depends(require_seat_context())],
    settings: Annotated[Settings, Depends(get_settings)],
    file: UploadFile = File(...),
    conversation_id: str | None = None,
    agent_id: str | None = None,
    analyze_acoustic: bool = False,
) -> dict[str, Any]:
    org_id = str(org or "")
    client = get_supabase_client(settings)
    assert_agent_voice_use(client, seat, org_id=org_id, agent_id=agent_id)
    started = time.perf_counter()
    raw = await file.read()
    try:
        transcript, meta = transcribe_audio(
            settings,
            audio_bytes=raw,
            content_type=file.content_type or "application/octet-stream",
            filename=file.filename or "audio.webm",
        )
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    if analyze_acoustic and raw:
        # Do NOT re-import get_supabase_client here — a local import makes the
        # name local for the whole function and raises UnboundLocalError on the
        # earlier client = get_supabase_client(settings) call (Dictate 500).
        from app.services.voice_acoustic_signal import schedule_acoustic_analysis

        schedule_acoustic_analysis(
            client=client,
            org_id=str(org or ""),
            user_id=str(user.get("id") or user.get("user_id") or "") or None,
            conversation_id=conversation_id,
            audio_bytes=raw,
            agent_id=agent_id,
        )
    return {
        "transcript": transcript,
        "latency_ms": elapsed_ms,
        "meta": meta,
        "pipeline": "text_into_existing_unified_turn",
        "write_confirm_policy": "nl_yes_same_path_as_text",
        "acoustic_analysis": "scheduled_async" if analyze_acoustic else "not_requested",
    }


@router.post("/stt-form")
async def post_stt_form(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    audio: UploadFile = File(...),
) -> dict[str, Any]:
    started = time.perf_counter()
    raw = await audio.read()
    try:
        transcript, meta = transcribe_audio(
            settings,
            audio_bytes=raw,
            content_type=audio.content_type or "application/octet-stream",
            filename=audio.filename or "audio.webm",
        )
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return {
        "transcript": transcript,
        "latency_ms": elapsed_ms,
        "meta": meta,
        "pipeline": "text_into_existing_unified_turn",
        "write_confirm_policy": "nl_yes_same_path_as_text",
    }


@router.post("/stt/live-token")
def post_stt_live_token(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    seat: Annotated[dict, Depends(require_seat_context())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Short-lived Deepgram JWT + live WS URL for browser full-duplex STT."""
    from app.services.tier1_voice_service import mint_deepgram_live_credentials

    _ = seat
    try:
        return mint_deepgram_live_credentials(settings, ttl_seconds=60)
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc


@router.post("/session/cancel")
def post_session_cancel(
    body: SessionCancelRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
) -> dict[str, Any]:
    """Barge-in: mark an in-flight voice session turn cancelled."""
    from app.services.voice_session_service import request_turn_cancel

    request_turn_cancel(body.turn_id)
    if _org and body.conversation_id:
        from app.services.voice_barge_in_write import mark_voice_barge_in_stop

        mark_voice_barge_in_stop(
            org_id=str(_org),
            conversation_id=body.conversation_id,
            user_id=str(_user.get("id") or _user.get("user_id") or "") or None,
        )
    return {
        "ok": True,
        "turn_id": body.turn_id,
        "conversation_id": body.conversation_id,
        "reason": body.reason or "barge_in",
        "originating_modality": "voice",
    }


@router.post("/turn-taking/event")
async def post_turn_taking_event(
    body: TurnEventRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
) -> dict[str, Any]:
    """Legacy HTTP duplex path: apply one VAD/STT turn-taking event to
    in-memory turn state and return the updated snapshot.

    Perf fix (2026-09-07, live regression: this endpoint's own p50/p95 under
    realistic same-user concurrent bursts — Deepgram fires interim STT events
    every ~100-300ms and the frontend does not serialize `postTurnTakingEvent`
    calls, see `apps/web/hooks/use-voice-duplex-session.ts` — measured
    ~800-1030ms per call even though `get_org_context` itself resolved in
    0-125ms for every one of those calls (confirmed via live Railway logs).
    Root cause: this handler was a *sync* `def`, so FastAPI/Starlette
    dispatched it (and nothing else here needs a worker thread — the body
    below does zero I/O, it's pure in-memory dataclass manipulation) through
    Starlette's `run_in_threadpool` (anyio's worker-thread pool) on every
    call. Under a same-user burst of N concurrent calls, all N sync
    dispatches contend for OS threads + the GIL at the same time, adding a
    near-uniform few-hundred-ms-to-1s tax to every call in the burst — this
    matches the live symptom exactly: 15 concurrent calls each measured
    ~1.3s, while 15 *sequential* calls to the same endpoint measured p50
    143.7ms/p95 185.4ms (see `.tmp_probe_turn_taking_latency.py`).
    Fix: mark this `async def`. There is nothing to await inside besides the
    dependencies FastAPI already resolves on the event loop directly
    (`get_current_user`, `get_org_context` are both `async def`); the actual
    body is pure computation and now runs inline on the event loop with zero
    thread-pool round-trip, for any real level of concurrent VAD-event
    traffic from one voice session.
    """
    from app.services.voice_session_service import (
        apply_stt_event_to_turn_state,
        new_turn_state,
        turn_state_snapshot,
    )
    from app.services.voice_turn_taking import TurnSensitivity, parse_sensitivity

    state = new_turn_state(body.sensitivity)
    if body.state:
        # Restore lightweight fields
        state.provisional_user_text = str(body.state.get("provisional_user_text") or "")
        state.pending_finalize = bool(body.state.get("pending_finalize"))
        state.agent_speaking = bool(body.state.get("agent_speaking"))
        sens = parse_sensitivity(
            str(body.state.get("sensitivity") or body.sensitivity or "normal")
        )
        state.sensitivity = (
            sens if isinstance(sens, TurnSensitivity) else TurnSensitivity.NORMAL
        )
    state, finalized = apply_stt_event_to_turn_state(state, event=body.event)
    return {
        "state": turn_state_snapshot(state),
        "finalized_transcript": finalized,
        "default_sensitivity": "normal",
        "sensitivities": ["eager", "normal", "patient"],
    }


@router.post("/session/turn")
async def post_session_turn(
    body: SessionTurnRequest,
    request: Request,
    user: Annotated[dict, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    """Streaming voice turn: unified-turn reasoning + progressive TTS (SSE JSON lines)."""
    from app.services.voice_session_service import (
        peek_cached_perceive_chunks,
        stream_voice_turn_events,
    )

    org_id = str(request.headers.get("x-org-id") or "").strip()
    user_id = str(user.get("id") or user.get("user_id") or "")
    qa_force_header = request.headers.get(QA_FORCE_VOICE_ERROR_HEADER)

    async def gen() -> AsyncIterator[bytes]:
        disconnected = {"v": False}

        def _should_cancel() -> bool:
            return bool(disconnected["v"])

        try:
            skipped_perceive = False
            forced = resolve_qa_force_voice_error(
                settings, header_value=qa_force_header
            )
            if forced:
                raise forced_voice_provider_error(forced)

            # Immediate ack so clients never see a silent empty 200 if kernel setup fails.
            # Agent row fetch waits until after this byte so Metric A is not
            # charged for a blocking Supabase round-trip.
            yield (
                json.dumps(
                    {
                        "type": "voice.session.accepted",
                        "conversation_id": body.conversation_id,
                        "turn_id": body.turn_id,
                        "originating_modality": "voice",
                        "pipeline": "execute_task_streaming",
                    }
                )
                + "\n"
            ).encode("utf-8")

            import asyncio
            import base64

            from app.services.voice_slo import EARLY_PERCEIVE_DRAFT

            client_task = asyncio.create_task(
                asyncio.to_thread(get_supabase_client, settings)
            )
            voice_key = (body.voice or "sarah").strip() or "sarah"
            cached_audio = peek_cached_perceive_chunks(voice_key=voice_key)
            skipped_perceive = False
            if cached_audio and (EARLY_PERCEIVE_DRAFT or "").strip():
                perceive_text = EARLY_PERCEIVE_DRAFT
                yield (
                    json.dumps(
                        {
                            "type": "voice.text.delta",
                            "delta": perceive_text,
                            "turn_id": body.turn_id,
                        }
                    )
                    + "\n"
                ).encode("utf-8")
                yield (
                    json.dumps({"type": "voice.ttft", "ms": 0, "turn_id": body.turn_id})
                    + "\n"
                ).encode("utf-8")
                yield (
                    json.dumps(
                        {
                            "type": "voice.ttfa",
                            "ms": 0,
                            "metric": "A",
                            "turn_id": body.turn_id,
                        }
                    )
                    + "\n"
                ).encode("utf-8")
                yield (
                    json.dumps(
                        {"type": "voice.agent_speech.start", "turn_id": body.turn_id}
                    )
                    + "\n"
                ).encode("utf-8")
                first = True
                for piece in cached_audio:
                    if not piece:
                        continue
                    yield (
                        json.dumps(
                            {
                                "type": "voice.audio.delta",
                                "content_type": "audio/mpeg",
                                "audio_base64": base64.b64encode(piece).decode("ascii"),
                                "text_chunk": perceive_text if first else "",
                                "turn_id": body.turn_id,
                            }
                        )
                        + "\n"
                    ).encode("utf-8")
                    first = False
                skipped_perceive = True

            client = await client_task
            if not org_id:
                yield (
                    json.dumps(
                        {
                            "type": "voice.error",
                            "detail": "Organization context required",
                            "error_class": "unauthorized",
                            "billing_issue": False,
                        }
                    )
                    + "\n"
                ).encode("utf-8")
                return
            try:
                seat = await asyncio.to_thread(
                    resolve_seat_context,
                    client,
                    org_id=org_id,
                    user_id=user_id,
                )
                await asyncio.to_thread(
                    assert_agent_voice_use,
                    client,
                    seat,
                    org_id=org_id,
                    agent_id=body.agent_id,
                )
            except HTTPException as exc:
                detail = (
                    exc.detail
                    if isinstance(exc.detail, str)
                    else json.dumps(exc.detail)
                )
                yield (
                    json.dumps(
                        {
                            "type": "voice.error",
                            "detail": str(detail)[:800],
                            "error_class": "unauthorized",
                            "billing_issue": False,
                        }
                    )
                    + "\n"
                ).encode("utf-8")
                return

            agent: dict[str, Any] | None = None
            if body.agent_id:
                try:
                    rows = await asyncio.to_thread(
                        lambda: client.table("agents")
                        .select("*")
                        .eq("org_id", org_id)
                        .eq("id", body.agent_id)
                        .limit(1)
                        .execute()
                        .data
                        or []
                    )
                    if not rows:
                        raise VoiceProviderError(
                            "Agent voice unavailable", status_code=404, error_class="validation"
                        )
                    agent = rows[0]
                except VoiceProviderError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    raise VoiceProviderError(
                        "Agent voice unavailable", status_code=503, error_class="service_failure"
                    ) from exc

            async for event in stream_voice_turn_events(
                settings=settings,
                org_id=org_id,
                user_id=user_id,
                text=body.text,
                agent=agent,
                conversation_id=body.conversation_id,
                conversation_history=body.history,
                voice_id=body.voice,
                tts_model=body.model,
                turn_id=body.turn_id,
                should_cancel=_should_cancel,
                skip_early_perceive=skipped_perceive,
            ):
                try:
                    if await request.is_disconnected():
                        disconnected["v"] = True
                except Exception:  # noqa: BLE001
                    pass
                yield (json.dumps(event) + "\n").encode("utf-8")
        except VoiceProviderError as exc:
            yield (
                json.dumps({"type": "voice.error", **error_public_payload(exc)}) + "\n"
            ).encode("utf-8")
        except Exception as exc:  # noqa: BLE001
            yield (
                json.dumps(
                    {
                        "type": "voice.error",
                        "detail": f"{exc.__class__.__name__}:{exc}"[:800],
                        "error_class": "service_failure",
                        "billing_issue": False,
                    }
                )
                + "\n"
            ).encode("utf-8")

    return StreamingResponse(
        gen(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "X-Voice-Session": "1",
            "X-Write-Confirm-Policy": "nl_yes_same_path_as_text",
            "X-Originating-Modality": "voice",
        },
    )


@router.put("/agents/{agent_id}/voice-profile")
def put_agent_voice_profile(
    agent_id: str,
    body: AgentVoiceProfileRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """CONFIGURE: assign/change agent voice_profile (full or manager seat)."""
    from app.services.voice_agent_profile import normalize_voice_profile

    org_id = str(org or "")
    profile = normalize_voice_profile(body.voice_profile)
    client = get_supabase_client(settings)
    try:
        existing = (
            client.table("agents")
            .select("id")
            .eq("org_id", org_id)
            .eq("id", agent_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not existing:
            raise HTTPException(status_code=404, detail="Agent not found")
        client.table("agents").update({"voice_profile": profile}).eq(
            "org_id", org_id
        ).eq("id", agent_id).execute()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)[:200]) from exc
    return {"agent_id": agent_id, "voice_profile": profile}


@router.post("/design")
def post_design_voice(
    body: DesignVoiceRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.voice_design_service import design_custom_voice

    try:
        return design_custom_voice(
            settings,
            voice_description=body.voice_description,
            guided=body.guided,
            model_id=body.model_id,
            auto_generate_text=body.auto_generate_text,
            text=body.text,
            guidance_scale=body.guidance_scale,
            loudness=body.loudness,
            seed=body.seed,
            should_enhance=body.should_enhance,
        )
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc


@router.get("/design/examples")
def get_design_examples(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
) -> dict[str, Any]:
    from app.services.voice_design_service import design_examples

    return {"examples": design_examples()}


@router.post("/design/save")
def post_save_custom_voice(
    body: SaveCustomVoiceRequest,
    user: Annotated[dict, Depends(get_current_user)],
    org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.services.voice_design_service import create_voice_from_preview

    try:
        created = create_voice_from_preview(
            settings,
            generated_voice_id=body.generated_voice_id,
            name=body.name,
            description=body.description,
        )
    except VoiceProviderError as exc:
        raise _http_error(exc) from exc
    org_id = str(org or "")
    row = {
        "org_id": org_id,
        "elevenlabs_voice_id": created.get("voice_id"),
        "name": body.name,
        "description": body.description,
        "generated_voice_id": body.generated_voice_id,
        "model_id": "eleven_ttv_v3",
        "personality_attributes": body.personality_attributes or {},
        "created_by": user.get("id") or user.get("user_id"),
    }
    try:
        client = get_supabase_client(settings)
        client.table("agent_custom_voices").upsert(
            row, on_conflict="org_id,elevenlabs_voice_id"
        ).execute()
    except Exception as exc:  # noqa: BLE001
        created["persist_warning"] = str(exc)[:200]
    created["reusable_across_org_agents"] = True
    return created


@router.get("/custom-voices")
def list_custom_voices(
    _user: Annotated[dict, Depends(get_current_user)],
    org: Annotated[str | None, Depends(get_org_context)],
    _seat: Annotated[dict, Depends(require_voice_configure())],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    org_id = str(org or "")
    try:
        client = get_supabase_client(settings)
        rows = (
            client.table("agent_custom_voices")
            .select("*")
            .eq("org_id", org_id)
            .order("created_at", desc=True)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001
        rows = []
    return {
        "voices": rows,
        "reusable_across_org_agents": True,
        "reuse_note": "Saved Custom Voices are reusable across agents in this organization.",
    }


@router.post("/meter/minutes")
def post_meter_voice_minutes(
    body: MeterMinutesRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    from app.billing.service import get_supabase_client
    from app.services.voice_minutes_metering import record_voice_minutes

    org_id = str(org or "")
    client = get_supabase_client(settings)
    return record_voice_minutes(
        client,
        org_id=org_id,
        minutes=body.minutes,
        source_id=body.source_id or str(uuid.uuid4()),
        conversation_id=body.conversation_id,
        agent_id=body.agent_id,
        stt_seconds=body.stt_seconds,
        tts_seconds=body.tts_seconds,
    )


@router.get("/cogs")
def get_voice_cogs(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
) -> dict[str, Any]:
    from app.billing.voice_minutes_plan_rates import cogs_report

    return cogs_report()


@router.get("/ml/missing-capabilities")
def get_missing_ml_capabilities(
    _user: Annotated[dict, Depends(get_current_user)],
    _org: Annotated[str | None, Depends(get_org_context)],
) -> dict[str, Any]:
    from app.services.voice_acoustic_signal import other_missing_ml_capabilities_report

    return {"capabilities": other_missing_ml_capabilities_report(), "built_now": False}

