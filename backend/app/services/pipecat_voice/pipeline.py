"""Build the Pipecat pipeline: transport → STT → speculative → Cognitive → ElevenLabs."""
from __future__ import annotations

import asyncio
import contextlib
import time

from collections.abc import Awaitable, Callable
from typing import Any

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from app.core.logging import get_logger
from app.services.pipecat_voice.access_removed_notice import AccessRemovedNoticeProcessor
from app.services.pipecat_voice.browser_audio_pace import BrowserAudioTransport
from app.services.pipecat_voice.committed_turn_barrier import CommittedTurnBarrierProcessor
from app.services.pipecat_voice.turn_audio_evidence import (
    OutboundAudioEvidenceProcessor, VoiceTurnAudioEvidence,
)
from app.services.pipecat_voice.backchannel_turn_strategy import (
    BackchannelAwareUserTurnStartStrategy,
)
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.services.pipecat_voice.interrupt_reporter import ElevenLabsInterruptReporter
from app.services.pipecat_voice.json_audio_serializer import (
    GravitreJsonAudioSerializer,
    ReplyAudioStampProcessor,
)
from app.services.pipecat_voice.krisp_factory import build_krisp_viva_input_filter
from app.services.pipecat_voice.llm_context_utils import bind_turn_words
from app.services.pipecat_voice.onset_hold import (
    OnsetHoldGate,
    SpeechOnsetDetector,
    make_silero_analyzer,
    onset_hold_enabled,
)
from app.services.pipecat_voice.speculative_generation import SpeculativeGenerationCoordinator
from app.services.pipecat_voice.speculative_prefetch import SpeculativePrefetchProcessor
from app.services.pipecat_voice.spoken_text_tap import (
    GeneratedSpeechTapProcessor,
    SpokenTextLedger,
    SpokenTextTapProcessor,
)
from app.services.pipecat_voice.stt_factory import STT_FLUX, build_pipecat_stt
from app.services.pipecat_voice.text_turn_kick import TextTurnKickProcessor, TypedTextStopStrategy
from app.services.pipecat_voice.transcript_relay import TranscriptRelayProcessor
from app.services.pipecat_voice.tts_warmup import warm_elevenlabs_tts_connection
from app.services.pipecat_voice.utterance_gate import UtteranceGateProcessor
from app.services.pipecat_voice.voice_conversational_polish import (
    resolve_conversational_polish_flags,
)
from app.services.pipecat_voice.voice_latency_metrics import record_voice_e2e_latency_sample
from app.services.pipecat_voice.voice_latency_observer import GravitreVoiceLatencyObserver
from app.services.pipecat_voice.voice_latency_tuning import (
    effective_voice_flags,
    effective_voice_settings,
    resolve_voice_tts_ab_eval,
)

logger = get_logger(__name__)

# How long a provider failure waits for the heard-text store before ending the session.
PROVIDER_UNUSABLE_RECONCILE_TIMEOUT_S = 2.0


# Voice-quality standing safeguard (2026-09-06, live regression investigation):
# every model that is a genuine per-turn conversational speech risk if it were
# ever accidentally routed to. This is the guard-rail Flash v2.5 must never
# be silently swapped for on the live conversational path. Kept as a
# named, testable constant (not just inline logic) so a future change to
# this set is itself a reviewable diff, and `test_pipecat_voice_tts_model_guard.py`
# pins the resolution behavior around it in CI, before any deploy.
DISALLOWED_LIVE_CONVERSATIONAL_TTS_MODELS: frozenset[str] = frozenset(
    {"eleven_multilingual_v2", "eleven_turbo_v2", "eleven_turbo_v2_5"}
)
SAFE_LIVE_CONVERSATIONAL_TTS_MODEL = "eleven_flash_v2_5"
# Keep STT/mic capture at 16 kHz, but synthesize browser playback at 24 kHz.
# The frontend decodes the sample_rate carried on each PCM frame, so the two
# directions do not need to share one rate.
LIVE_VOICE_OUTPUT_SAMPLE_RATE = 24000


def resolve_voice_and_tts_model(
    settings: Any, *, agent: dict[str, Any] | None, voice_key: str | None
) -> tuple[str, str]:
    """Resolve (voice_id, tts_model) for one Pipecat voice session.

    Pulled out of `build_pipecat_voice_task` (2026-09-06 regression
    investigation) so the model/voice resolution — including the "never v3
    live" guard-rail — is directly unit-testable without constructing a full
    pipeline/transport/websocket. This is the exact logic a future
    context-reduction, complexity-tiering, or provider-swap change would have
    to touch to accidentally route live conversational voice through a
    lower-quality synthesis path; pinning it here is this program's standing
    safeguard against that regression class recurring silently (Phase 4 of
    the 2026-09-06 investigation).
    """
    from app.services.voice_agent_profile import resolve_effective_voice

    # Agent voice_profile (voice_id, then voice_key) wins over the requested voice;
    # agents without a profile use the requested or default voice.
    voice_id = resolve_effective_voice(settings, agent, voice_key)["voice_id"]
    profile = (agent or {}).get("voice_profile") if isinstance(agent, dict) else None
    model = (
        (profile.get("tts_model") if isinstance(profile, dict) else None)
        or settings.elevenlabs_tts_model
        or SAFE_LIVE_CONVERSATIONAL_TTS_MODEL
    )
    # Live conversational path must stay on Flash v2.5 — never v3.
    model_l = str(model).strip().lower()
    if "eleven_v3" in model_l or model_l in DISALLOWED_LIVE_CONVERSATIONAL_TTS_MODELS:
        model = SAFE_LIVE_CONVERSATIONAL_TTS_MODEL
    return voice_id, str(model)


def classification_timing(decision: Any, stt: Any) -> dict[str, Any]:
    """Timing-only payload for the acceptance sink's classification stage.

    ``decision_latency_ms`` is measured now, when the sink stamps, from the
    turn's opening proposal, so turn-start handlers run before the callback do
    not make the derived confirmation late (Core V4). ``decided_latency_ms`` is
    the latency at the decision. ``provider_receipt_age_ms`` is how long ago the
    speech provider's cancel event for this turn arrived, so the time between
    receipt and the graded stamp is reported (Core V2).
    """
    now = time.monotonic()
    started = getattr(decision, 'pending_started_at', None)
    decided = float(decision.decision_latency_ms)
    if isinstance(started, (int, float)) and not isinstance(started, bool) and started <= now:
        latency = (now - started) * 1000.0
    else:
        latency = decided
    payload: dict[str, Any] = {
        'classification': decision.classification.value,
        'resolved_by_timeout': decision.resolved_by_timeout,
        'decision_latency_ms': round(latency, 2),
        'decided_latency_ms': round(decided, 2),
    }
    timing = getattr(stt, 'control_timing', None)
    if isinstance(timing, dict) and timing.get('turn_index') == getattr(stt, '_dispatch_turn_index', None):
        received = timing.get('provider_cancel_received_ns')
        if type(received) is int:
            age = (time.monotonic_ns() - received) / 1e6
            if age >= 0:
                payload['provider_receipt_age_ms'] = round(age, 2)
    return payload


def _optional_silero_vad():
    """Silero for non-Flux STT; Flux owns native end-of-turn (omit VAD)."""
    try:
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.audio.vad.vad_analyzer import VADParams

        return SileroVADAnalyzer(params=VADParams(stop_secs=0.4))
    except Exception as exc:  # noqa: BLE001
        logger.warning("pipecat_silero_vad_unavailable error=%s", exc)
        return None


def build_pipecat_voice_task(
    *,
    websocket: Any,
    settings: Any,
    org_id: str,
    user_id: str,
    agent: dict[str, Any] | None = None,
    conversation_id: str | None = None,
    voice_key: str | None = None,
    stt_provider: str | None = None,
    stt_fallback_from: str | None = None,
    stt_fallback_reason: str | None = None,
    keyterms: list[str] | None = None,
    keyterm_meta: dict[str, Any] | None = None,
    require_history_access: Callable[[], Awaitable[None]] | None = None,
    stt_service: Any | None = None,
    stt_service_info: dict[str, Any] | None = None,
    tts_service: Any | None = None,
    strict_injected_tts_generation: bool = False,
    dispatch_diagnostic_sink: Any | None = None,
    say_opening: bool = False,
    environment_name: str = "production",
) -> tuple[PipelineTask, dict[str, Any]]:
    """Construct a PipelineTask for one authenticated browser WebSocket session.

    Returns (task, session_meta) so the router can advertise STT/TTS honesty on ready.

    ``stt_service``/``stt_service_info`` and ``tts_service`` replace the
    Deepgram and ElevenLabs providers. The production router never passes
    them; the browser voice guard does, so it runs this exact pipeline without
    vendor keys.
    """
    dg_key = (settings.deepgram_api_key or "").strip()
    el_key = (settings.elevenlabs_api_key or "").strip()
    if not el_key and tts_service is None:
        raise RuntimeError("ELEVENLABS_API_KEY required for Pipecat voice")

    voice_id, model = resolve_voice_and_tts_model(settings, agent=agent, voice_key=voice_key)
    tts_ab = resolve_voice_tts_ab_eval(settings)
    if tts_ab.enabled and tts_ab.model:
        model = tts_ab.model

    krisp_filter, krisp_meta = build_krisp_viva_input_filter(settings)

    from app.services.pipecat_voice.voice_audio_origin import SPEAKING, WARMING, VoicePipelineSession, normalize_origin

    voice_session = VoicePipelineSession()
    query_origin = ""
    try:
        qp = getattr(websocket, "query_params", None) or {}
        query_origin = str(qp.get("audio_origin") or qp.get("origin") or "")
    except Exception:  # noqa: BLE001
        query_origin = ""
    if query_origin:
        voice_session.set_origin(normalize_origin(query_origin, default=voice_session.origin))
    if voice_session.origin != "user_mic":
        voice_session.tts_warming = True
    from app.services.pipecat_voice.voice_turn_trace import VoiceTurnTrace, audit_writer

    # One latency record per spoken turn (observer + LLM bridge + browser report).
    # The bridge can move the turn to a new conversation; read it at write time.
    turn_trace = VoiceTurnTrace(
        writer=audit_writer(
            settings,
            org_id=org_id,
            user_id=user_id,
            conversation_id_getter=lambda: getattr(llm, "_conversation_id", None) or conversation_id,
        )
    )
    from app.services.pipecat_voice.playback_report_serializer import PlaybackReportingSerializer
    from app.services.pipecat_voice.voice_reply_playback import VoicePlaybackTracker

    # Per reply: labelled text (filler / progress / answer), audio sent, words
    # timed, and what the browser reports it played. Feeds first-audio-by-kind
    # latency and the heard-text rewrite after a barge-in.
    playback_tracker = VoicePlaybackTracker(
        reply_id_getter=lambda: voice_session.reply_id,
        on_first_audio=turn_trace.on_first_audio_of_kind,
    )
    playback_grounded = bool(getattr(settings, "voice_playback_grounded_history_v1", False))
    serializer = PlaybackReportingSerializer(
        playback_tracker=playback_tracker,
        turn_trace=turn_trace,
        session=voice_session,
        default_origin=voice_session.origin,
    )

    transport = BrowserAudioTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            # Limit the PCM already committed to one WebSocket send. The
            # SDK default batches 40 ms; stop cannot retract a sent frame.
            audio_out_10ms_chunks=1,
            audio_in_sample_rate=16000,
            audio_out_sample_rate=LIVE_VOICE_OUTPUT_SAMPLE_RATE,
            audio_in_channels=1,
            audio_out_channels=1,
            audio_in_filter=krisp_filter,
            serializer=serializer,
        ),
    )

    if stt_service is not None:
        stt, stt_info = stt_service, dict(stt_service_info or {})
    else:
        from app.services.voice_agent_profile import agent_voice_profile

        _agent_profile = agent_voice_profile(agent)
        stt, stt_info = build_pipecat_stt(
            settings,
            provider=stt_provider,
            fallback_from=stt_fallback_from,
            fallback_reason=stt_fallback_reason,
            keyterms=keyterms,
            language=_agent_profile.get("language"),
            turn_sensitivity=_agent_profile.get("turn_sensitivity"),
        )
        if stt_info.get("stt_provider_key") != STT_FLUX and not dg_key and stt_info.get("stt_provider_key") != "openai":
            raise RuntimeError("DEEPGRAM_API_KEY required for Pipecat voice")
    use_flux = stt_info.get("stt_provider_key") == STT_FLUX
    boundary_evidence = VoiceTurnAudioEvidence() if use_flux else None
    if use_flux and hasattr(stt, "partial_control_enabled"):
        stt.partial_control_enabled = lambda: bool(
            voice_session.work_active or voice_session.turn_state in {SPEAKING, WARMING}
        )

    # Voice-SLO follow-up (2026-09-05): shared LLMContext (so the speculative
    # path can read the same prior-turn history GravitreCognitiveLLMService
    # will eventually use) + one coordinator per session shared between the
    # two processors below. ProposedUserStoppedSpeakingFrame (the trigger for
    # speculative generation) is Flux-specific — no coordinator is wired for
    # non-Flux STT, so this is a genuine no-op there, not a silently-broken
    # feature.
    context = LLMContext()
    speculative_coordinator = SpeculativeGenerationCoordinator() if use_flux else None
    llm = GravitreCognitiveLLMService(
        app_settings=settings,
        org_id=org_id,
        user_id=user_id,
        agent=agent,
        conversation_id=conversation_id,
        speculative_coordinator=speculative_coordinator,
        require_history_access=require_history_access,
        environment_name=environment_name,
    )
    speculative = SpeculativePrefetchProcessor(
        app_settings=settings,
        org_id=org_id,
        user_id=user_id,
        agent=agent if isinstance(agent, dict) else None,
        conversation_id=conversation_id,
        llm_context=context,
        speculative_coordinator=speculative_coordinator,
        durable_context_provider=llm.speculative_durable_context,
        turn_inputs_provider=llm.shared_turn_inputs,
        environment_name=environment_name,
    )
    from app.services.pipecat_voice.tts_factory import build_live_tts_service

    # Opt-in per-agent expressiveness; defaults retain the established
    # provider baseline. Only known tiers are accepted, not arbitrary values.
    voice_profile = (agent or {}).get("voice_profile") or {}
    if not isinstance(voice_profile, dict):
        voice_profile = {}
    delivery_tier = str(voice_profile.get("delivery_tier") or "").lower()
    if delivery_tier not in {"light", "medium", "deep"}:
        delivery_tier = ""
    tts = tts_service if tts_service is not None else build_live_tts_service(
        api_key=el_key, voice_id=voice_id, model=str(model), app_settings=settings,
        sample_rate=LIVE_VOICE_OUTPUT_SAMPLE_RATE,
        delivery_tier=(
            delivery_tier or "light"
            if getattr(settings, "voice_expressive_tts_v1", False)
            else None
        ),
    )
    # Injected synthetic adapters retain their explicit test contract.
    strict_generation = tts_service is None or strict_injected_tts_generation
    if strict_generation:
        from app.services.pipecat_voice.tts_generation_binding import install_generation_binding
        install_generation_binding(tts, voice_session)
        serializer._strict_generation = True
    # Runtime updates must use the selected protocol's own settings type.
    llm._voice_tts_settings_type = getattr(tts, "Settings", ElevenLabsTTSService.Settings)
    polish_flags = resolve_conversational_polish_flags(settings)
    # The reporter sits upstream of tts (it needs LLMTextFrame), so it cannot see
    # TTSTextFrame. The tap below transport.output() feeds it real spoken text.
    spoken_ledger = SpokenTextLedger()
    interrupt_reporter = ElevenLabsInterruptReporter(
        reconcile_played_audio_enabled=polish_flags["played_audio_reconcile_v1"],
        settings=settings,
        org_id=org_id,
        user_id=user_id,
        conversation_id=conversation_id,
        spoken_ledger=spoken_ledger,
        tts_service=tts,
        speculative_coordinator=speculative_coordinator,
        voice_session=voice_session,
        playback_tracker=playback_tracker,
        playback_grounded_history_enabled=playback_grounded,
    )
    # A barge-in that rewrites a stored reply also fixes the bridge's cached copy.
    interrupt_reporter.on_assistant_rewritten = llm.patch_live_assistant_row
    llm._playback_tracker = playback_tracker
    # voice_answer_first_v1: acknowledgement / tool lines wait for the audio
    # queued ahead of them (measured just before the output transport).
    answer_first = bool(getattr(settings, "voice_answer_first_v1", False))
    playout_processors: list[Any] = []
    if answer_first:
        from app.services.pipecat_voice.voice_answer_first import PlayoutClock, PlayoutClockProcessor

        playout_clock = PlayoutClock()
        llm._playout_clock = playout_clock
        playout_processors.append(PlayoutClockProcessor(playout_clock))

    # Share active durable turn identity so mid-generation interruption can
    # persist/update the exact current turn rather than targeting a prior row.
    llm._interrupt_reporter = interrupt_reporter
    # voice_explain_aside_v1: "what does that mean?" while work runs is
    # answered as an aside by the brain service; the turn strategy and the
    # transcript relay ask the session whether it applies.
    voice_session.explain_aside_enabled = bool(
        getattr(settings, "voice_interrupt_intents_v1", False)
        and getattr(settings, "voice_explain_aside_v1", False)
    )
    voice_session.aside_handler = llm.start_explain_aside
    voice_session.resume_handler = llm.resume_paused_reply
    llm._turn_trace = turn_trace
    llm._dispatch_diagnostic_sink = dispatch_diagnostic_sink
    speculative.before_run = interrupt_reporter.settle_barge_in

    # Flux: native EOT — do not stack Silero VAD turn machine alongside it.
    vad = None if use_flux else _optional_silero_vad()
    user_params_kwargs: dict[str, Any] = {"vad_analyzer": vad}
    if use_flux:
        async def note_classification(decision):
            sink = getattr(voice_session, 'interruption_timing_sink', None)
            if callable(sink):
                sink('classification', classification_timing(decision, stt))

        # Conversational-realism Phase 1 (backchannel vs. interruption):
        # Flux's own turn detection drives this via Proposed*SpeakingFrame,
        # normally resolved instantly by ExternalUserTurnStartStrategy
        # (Pipecat's stock behavior — confirmed live root cause of "agent
        # stops on every uh-huh"). Swap in the classifying strategy so a
        # short backchannel utterance overlapping agent speech never
        # triggers the barge-in; a real interruption/correction/question/
        # stop-command still does, matching Flux's own recommended
        # should_interrupt=True default (ExternalUserTurnStrategies).
        user_params_kwargs["user_turn_strategies"] = UserTurnStrategies(
            start=[
                BackchannelAwareUserTurnStartStrategy(
                    enable_interruptions=True,
                    gravitre_settings=settings,
                    gravitre_org_id=org_id,
                    gravitre_user_id=user_id,
                    gravitre_conversation_id=conversation_id,
                    voice_session=voice_session,
                    on_classification=note_classification,
                )
            ],
            stop=[TypedTextStopStrategy()],
        )
    if "empty_user_turn" in getattr(LLMUserAggregatorParams, "__dataclass_fields__", {}):
        # Pipecat's empty-turn recovery runs the LLM for a user turn with no
        # transcript (noise, a cough, a dropped filler), and counts any turn
        # before the bot's first reply as one that interrupted it -- so a breath
        # right after Talk opens ran a turn nobody asked for. Never answer
        # silence.
        user_params_kwargs["empty_user_turn"] = None
    user_agg, assistant_agg = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(**user_params_kwargs),
    )
    bind_turn_words(user_agg)

    # voice_onset_hold_v1 (Flux only): hold the reply on local speech onset;
    # the backchannel strategy's words decide whether it is cut or released.
    onset_gate: OnsetHoldGate | None = None
    onset_detector: SpeechOnsetDetector | None = None
    if use_flux and onset_hold_enabled(settings):
        onset_analyzer = make_silero_analyzer()
        if onset_analyzer is not None:
            from app.services.pipecat_voice.voice_audio_origin import (
                SPEAKING,
                get_turn_state,
            )

            onset_gate = OnsetHoldGate(voice_session=voice_session)
            # Audio already queued in the output transport is held too.
            onset_gate.pause_transport_output(transport.output())
            voice_session.onset_hold_active = False
            voice_session.onset_release_handler = onset_gate.release

            async def _hold_on_onset() -> None:
                onset_gate.hold()

            onset_detector = SpeechOnsetDetector(
                analyzer=onset_analyzer,
                reply_playing=lambda: get_turn_state(voice_session) == SPEAKING,
                on_onset=_hold_on_onset,
                on_quiet=onset_gate.release_if_wordless,
                on_speech=onset_gate.speech_resumed,
            )

    pipeline = Pipeline(
        [
            transport.input(),
            *([onset_detector] if onset_detector is not None else []),
            stt,
            # Before anything reads a final transcript: a cough, breath or "uh"
            # Flux finalizes as a turn must never reach the brain.
            UtteranceGateProcessor(app_settings=settings, org_id=org_id, voice_session=voice_session),
            # user_agg consumes TranscriptionFrame before transport.output(), so
            # the serializer never sees one and the client got no transcript at
            # all. Mirror finals as a message frame, which passes through.
            # With the Flux turn strategy, finals it will drop (backchannel,
            # echo, held while thinking) are marked so the client keeps the reply.
            TranscriptRelayProcessor(voice_session=voice_session if use_flux else None),
            TextTurnKickProcessor(),
            speculative,
            # Speculative eager STT is visible to prefetch, not to the
            # authoritative user-turn aggregator until a final transcript.
            *([CommittedTurnBarrierProcessor(
                evidence=boundary_evidence, voice_session=voice_session,
                dispatch_diagnostic_sink=dispatch_diagnostic_sink,
            )] if use_flux else []),
            user_agg,
            llm,
            interrupt_reporter,
            tts,
            # Binds each TTS context to the reply that generated it and drops
            # audio of a cut-off reply, so late frames never carry a new id.
            ReplyAudioStampProcessor(voice_session=voice_session, strict_generation=strict_generation),
            # Where each word starts in its reply's audio, in TTS output order
            # (maps the browser's played ms to heard text).
            GeneratedSpeechTapProcessor(playback_tracker, voice_session=voice_session),
            # Held frames have not been sent: everything after this sees only
            # audio that actually leaves for the client.
            *([onset_gate] if onset_gate is not None else []),
            *playout_processors,
            # Observe PCM at the last server-side hop, not as client-heard audio.
            *([OutboundAudioEvidenceProcessor(
                evidence=boundary_evidence, turn_trace=turn_trace,
            )] if boundary_evidence is not None else []),
            AccessRemovedNoticeProcessor(removed=lambda: llm.access_removed),
            transport.output(),
            # After the output transport: word-level TTSTextFrames ride the
            # transport clock queue, so this position tracks real playback rather
            # than queued-but-unplayed text.
            SpokenTextTapProcessor(spoken_ledger, playback=playback_tracker),
            assistant_agg,
        ]
    )

    latency_observer = GravitreVoiceLatencyObserver(turn_trace=turn_trace, voice_session=voice_session)
    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
        observers=[latency_observer],
    )

    # Provider liveness. A provider STT or TTS that can no longer work (its
    # socket dropped and it will not reconnect) reports itself unusable, and
    # Pipecat's default policy keeps running the pipeline around it: the socket
    # stays open, deaf (STT) or mute (TTS), the router never reaches its
    # fallback and the browser never reconnects. End the session with a
    # retryable error instead, so the browser's reconnect ladder runs.
    provider_unusable: dict[str, str] = {}
    unusable_notice = {
        "stt": ("stt_unavailable", "Speech recognition stopped working. Reconnecting."),
        "tts": ("tts_unavailable", "Voice output stopped working. Reconnecting."),
    }

    @task.event_handler("on_pipeline_error")
    async def _on_pipeline_error(_task, frame) -> None:
        processor = getattr(frame, "processor", None)
        role = "stt" if processor is stt else "tts" if processor is tts else None
        if role is None or provider_unusable or getattr(processor, "is_usable", True):
            return
        reason = str(getattr(frame, "error", "") or f"{role} unusable")[:200]
        provider_unusable.update(role=role, reason=reason)
        task.gravitre_provider_unusable = dict(provider_unusable)
        logger.warning(
            "pipecat_voice_provider_unusable role=%s provider=%s reason=%s",
            role, stt_info.get("stt_provider_key") if role == "stt" else type(tts).__name__, reason,
        )
        if playback_grounded:
            # A session the server ends never sees on_client_disconnected, so
            # cut the reply in flight to what was heard here, as a drop does.
            # Bounded: a hung store must not hold the session open and mute,
            # which is the failure this handler ends.
            try:
                await asyncio.wait_for(
                    interrupt_reporter.reconcile_on_disconnect(), timeout=PROVIDER_UNUSABLE_RECONCILE_TIMEOUT_S
                )
            except Exception:
                # The session ends either way.
                logger.warning("pipecat_provider_unusable_heard_reconcile_failed", exc_info=True)
        error_class, message = unusable_notice[role]
        try:
            await websocket.send_json({"type": "error", "error": message, "error_class": error_class})
        except Exception as exc:  # noqa: BLE001 - the session ends either way
            logger.warning("pipecat_voice_provider_unusable_notice_failed error=%s", exc)
        await task.cancel(reason=f"{role} unusable")

    task.gravitre_provider_unusable = None

    # on_latency_measured always fires (same synchronous handler call) just
    # before on_latency_breakdown for the same cycle — see
    # UserBotLatencyObserver._handle_bot_started_speaking. Stash it here so
    # one turn produces exactly one audit_events row, not two.
    _pending_e2e_ms: dict[str, int] = {}

    @latency_observer.event_handler("on_latency_measured")
    async def _on_voice_latency_measured(_observer, latency_seconds: float) -> None:
        _pending_e2e_ms["value"] = round(latency_seconds * 1000)

    @latency_observer.event_handler("on_latency_breakdown")
    async def _on_voice_latency_breakdown(_observer, breakdown) -> None:
        # Phase 6 (conversational-realism): real per-stage latency, one
        # sample per completed user->bot cycle. Fire-and-forget — must never
        # slow down or break the live voice turn it is reporting on.
        try:
            ttfb_by_processor_ms: dict[str, int] = {}
            for entry in breakdown.ttfb:
                key = str(entry.processor).split("#", 1)[0]
                ttfb_by_processor_ms[key] = round(entry.duration_secs * 1000)
            user_turn_finalization_ms = (
                round(breakdown.user_turn_secs * 1000)
                if breakdown.user_turn_secs is not None
                else None
            )
            # These are blocking Supabase inserts, and this fires the moment
            # the bot starts speaking: on the event loop they cut into the
            # first second of every reply's audio. Write from a worker thread.
            await asyncio.to_thread(
                record_voice_e2e_latency_sample,
                settings,
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                end_to_end_ms=_pending_e2e_ms.get("value"),
                user_turn_finalization_ms=user_turn_finalization_ms,
                ttfb_by_processor_ms=ttfb_by_processor_ms,
            )
            e2e_ms = _pending_e2e_ms.pop("value", None)
            # SLO Metric A (first speech) is written with the turn's
            # critical-path row by turn_trace: it times the first ANSWER audio,
            # which may come after the acknowledgement this event fires on.
            # The turn's critical-path row is written by turn_trace once the
            # whole turn (bridge + browser playback report) is in.
            turn_trace.on_observer_breakdown(
                e2e_ms=e2e_ms, ttfb_by_processor_ms=ttfb_by_processor_ms
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("pipecat_voice_latency_breakdown_sample_failed error=%s", exc)

    session_meta = {
        "architecture": "pipecat_deepgram_cognitive_elevenlabs",
        "cognitive_path": "CognitiveTurnKernel",
        "write_confirm_policy": "nl_yes_same_path_as_text",
        "org_id": org_id,
        "environment": environment_name,
        "conversation_id": conversation_id,
        "tts_model": str(model),
        "tts_transport": "websocket",
        "tts_protocol": "text_to_dialogue" if str(model).startswith("eleven_v3") else "text_to_speech",
        "tts_output_sample_rate": LIVE_VOICE_OUTPUT_SAMPLE_RATE,
        "tts_warmup": "elevenlabs_ws_preconnect",
        "tts_idle_expiry_s": 45,
        "barge_in": "elevenlabs_interrupt_report",
        "tts_context_cancel": "elevenlabs_close_context_keep_session",
        "media_transport": "websocket_pcm16_json",
        "strict_audio_generation": strict_generation,
        "webrtc_eval_production": False,
        "speak_v2": False,
        "speak_v2_note": "N/A — live TTS uses the selected ElevenLabs model, not Deepgram Speak v2",
        "acoustic_observation": {
            "enabled": False, "origin": None, "max_seconds": 0,
            "calibration_status": "not_run", "learning_eligible": False,
            "reason": "retired_from_live_pipeline",
        },
        "speculative_prefetch": "read_only_embed_knowledge_tool_docs",
        "speculative_generation": "probable_eot_cancelable_adopt_on_match" if use_flux else "disabled_non_flux_stt",
        **stt_info,
        **krisp_meta,
        **(keyterm_meta or {}),
        "tts_ab_eval": tts_ab.enabled,
        "tts_ab_model": tts_ab.model if tts_ab.enabled else None,
        "spoken_prompt_v2": polish_flags["spoken_prompt_v2"],
        "response_length_adapt_v1": polish_flags["response_length_adapt_v1"],
        "played_audio_reconcile_v1": polish_flags["played_audio_reconcile_v1"],
        # assistant_text deltas carry kind: filler | progress | answer.
        "spoken_segment_labels": True,
        # The browser sends playback.progress reports only when this is on.
        "playback_grounded_history_v1": playback_grounded,
        "answer_first_v1": answer_first,
        "playback_report_interval_ms": 500,
        "effective_flags": effective_voice_flags(settings),
        "effective_settings": effective_voice_settings(settings),
    }
    logger.info(
        "pipecat_voice_effective_flags conversation_id=%s on=%s settings=%s",
        conversation_id,
        sorted(k for k, v in session_meta["effective_flags"].items() if v),
        session_meta["effective_settings"],
    )
    idle_refresh_enabled = bool(getattr(settings, "voice_tts_idle_refresh_v1", False))
    idle_refresh_tasks: list[asyncio.Task[Any]] = []

    @transport.event_handler("on_client_connected")
    async def _on_client_connected(_transport, _websocket):
        # Claim before announcing readiness. A delayed cross-worker claim
        # refused by the shared owner must not warm TTS or recover old state.
        _claim_connection()
        if voice_session.superseded:
            return
        # Emit after the receive loop is up so early text ingress is not dropped.
        try:
            await websocket.send_json({"type": "session.ready", **session_meta})
        except Exception as exc:  # noqa: BLE001
            logger.warning("pipecat_session_ready_send_failed error=%s", exc)
        if voice_session.superseded:
            return
        _schedule_recovery()

        # Silent TTS warm-up — preconnect WS, no audible opener text.
        try:
            warm = await warm_elevenlabs_tts_connection(tts)
            session_meta["tts_warmed"] = bool(warm.get("ok"))
            if warm.get("ok"):
                try:
                    voice_session.mark_tts_warming()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    await websocket.send_json(
                        {"type": "tts.warmed", "method": warm.get("method"), "ok": True}
                    )
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            logger.warning("pipecat_tts_warmup_hook_failed error=%s", exc)
        if say_opening and playback_grounded:  # Without the browser's playback reports nobody knows whether it was heard.
            opening_tasks.append(asyncio.create_task(_say_opening()))
        if idle_refresh_enabled and not idle_refresh_tasks:
            from app.services.pipecat_voice.tts_warmup import TtsIdleRefresher

            refresher = TtsIdleRefresher(
                tts,
                last_activity=lambda: playback_tracker.last_audio_activity,
                busy=lambda: bool(
                    getattr(voice_session, "bot_speaking", False)
                    or getattr(voice_session, "assistant_generating", False)
                ),
            )
            idle_refresh_tasks.append(asyncio.create_task(refresher.run()))

    async def _say_opening() -> None:
        from app.services.pipecat_voice.voice_opening import say_voice_opening

        await say_voice_opening(llm, recovering=tuple(recovery_tasks))

    def _claim_connection() -> None:
        from app.services.pipecat_voice.voice_connection_recovery import claim_conversation

        loop = asyncio.get_running_loop()

        def _superseded() -> None:
            # Called from the newer connection's loop/thread: tell this client
            # its session was replaced, on this connection's own loop.
            async def _notify() -> None:
                try:
                    await websocket.send_json({"type": "session.superseded"})
                except Exception:  # noqa: BLE001 - the socket is usually gone already
                    logger.debug("pipecat_session_superseded_send_failed", exc_info=True)

            with contextlib.suppress(RuntimeError):  # this connection's loop is closed
                loop.call_soon_threadsafe(lambda: loop.create_task(_notify()))

        cid = getattr(llm, "_conversation_id", None) or conversation_id
        try:
            previous = claim_conversation(
                org_id, cid, voice_session, settings=settings, on_superseded=_superseded
            )
            llm.replaced_connection = bool(previous)
        except Exception as exc:  # noqa: BLE001 - ownership is best effort, never blocks Talk
            logger.warning("pipecat_voice_connection_claim_failed error=%s", exc)

    def _schedule_recovery() -> None:
        recover = getattr(llm, "prepare_connection_recovery", None)
        if callable(recover):
            task = asyncio.create_task(recover())
            recovery_tasks.append(task)
            # The first turn waits (briefly) for this, so a pending approval
            # and the recovery line are known before it is answered.
            llm.recovery_task = task

    recovery_tasks: list[asyncio.Task[Any]] = []
    opening_tasks: list[asyncio.Task[Any]] = []

    @transport.event_handler("on_client_disconnected")
    async def _on_client_disconnected(_transport, _websocket):
        voice_session.client_connected = False  # An opening still waiting to be heard sees this and gives its notice back.
        while idle_refresh_tasks:
            idle_refresh_tasks.pop().cancel()
        if playback_grounded:
            # A reply cut off by the drop is stored as heard, not in full.
            try:
                await interrupt_reporter.reconcile_on_disconnect()
            except Exception:  # noqa: BLE001 - the socket is closing either way
                logger.warning("pipecat_disconnect_heard_reconcile_failed", exc_info=True)

    # The router releases this socket's stop marker when the socket closes.
    task.gravitre_interrupt_reporter = interrupt_reporter
    task.gravitre_voice_session = voice_session
    return task, session_meta
