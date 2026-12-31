"use client"

/**
 * Full-duplex voice session.
 *
 * Default product path (flag off): browser Deepgram STT → turn-taking →
 * POST /api/voice/session/turn → streaming MPEG TTS.
 *
 * When VOICE_PIPECAT_ENABLED (status.pipecat_enabled): browser PCM →
 * WS /api/voice/pipecat/ws (server Deepgram → CognitiveTurnKernel → ElevenLabs PCM).
 */

import { useCallback, useEffect, useRef, useState } from "react"
import { createAudioGenerationNegotiation, capturePlaybackRecovery, classifyVoiceInterruption } from "@/lib/voice-generation-fence"
import { createVoiceAnalyser, type VoiceAnalyserHandle } from "@/lib/voice-analyser"
import { createVoiceLive, type VoiceSound } from "@/lib/voice-live-sound"
import {
  ensureAudioOutputRunning,
  getSharedPlaybackContext,
  isResumableAudioState,
  preferPlayAndRecordAudioSession,
  unlockVoicePlayback,
} from "@/lib/voice-playback-unlock"
import {
  decideSocketFailure,
  isTerminalServerErrorClass,
  resolveFailureMessage,
  serverErrorMessage,
} from "@/lib/voice-socket-reconnect"
import {
  recordVoiceSocketFailure,
  redactVoiceWsUrl,
  type VoiceSocketDiagnostic,
} from "@/lib/voice-socket-diagnostics"
import type { VoicePresenceState } from "@/components/gravitre/assistant/voice-session-presence"
import {
  buildPipecatVoiceWsUrl,
  encodePipecatAudioMessage,
  encodePipecatInterrupt,
  createPcm16StreamDecoder,
  encodePipecatPlaybackStarted,
  inspectPcm16Energy,
  shouldUsePipecatVoice,
  voiceSessionInEnvironment,
} from "@/lib/pipecat-voice-client"
import {
  microphoneErrorMessage,
  acquireVoiceMicrophoneStream,
  createVoiceMicCapture,
  type VoiceMicProcessorHandle,
  EchoLeakMonitor,
  voiceMicPhase1FlagsFromStatus,
  voiceMicPhase2FlagsFromStatus,
  type MicEffectiveSettings,
  type MicLevelSnapshot,
  type VoiceMicPhase1Flags,
  type VoiceMicPhase2Flags,
} from "@/lib/voice-mic-capture"
import type { MicFieldProfile } from "@/lib/voice-mic-devices"
import { postMicDiagnostics } from "@/lib/voice-mic-telemetry-client"
import { postVoiceOutputDiagnostics } from "@/lib/voice-output-telemetry-client"
import {
  createBufferSourcePcmPlayer,
  createVoicePcmPlayer,
  normalizeVoicePcmRate,
  type VoicePcmPlayer,
  type VoicePcmPlayerOptions,
  type AcousticTimingEvent,
} from "@/lib/voice-pcm-player"
import { admitVoiceMicrophone, ownVoiceStartupResource, replayVoiceQueue } from "@/lib/voice-startup-ownership"
import { createOverlapDuckState } from "@/lib/voice-overlap-duck"
import { loadVoiceWorklet, MIC_WORKLET_MODULE } from "@/lib/voice-worklets"
import {
  PLAYBACK_PROGRESS_INTERVAL_MS,
  assistantTextKind,
  createPlaybackProgressTracker,
  encodePlaybackProgress,
  isAsideMessage,
  speechInterruptionKind,
  transcriptDisposition,
  type PlaybackProgressReason,
} from "@/lib/voice-playback-progress"
import {
  cancelVoiceSessionTurn,
  getVoiceStatus,
  getVoiceStatusToStart,
  mintDeepgramLiveTokenDetailed,
  postTurnTakingEvent,
  streamVoiceSessionTurn,
  type VoiceSessionEvent,
  type VoiceStatus,
} from "@/lib/tier1-voice-client"
import { pairAnswer } from "@/lib/voice-live-turn"

export type DuplexLatencyStages = {
  mic_open_to_first_partial_ms?: number
  partial_to_utterance_end_ms?: number
  endpoint_to_finalize_ms?: number
  finalize_to_session_request_ms?: number
  session_ttft_ms?: number
  session_ttfa_ms?: number
  e2e_speech_end_to_audio_start_ms?: number
  barge_in_cancel_ms?: number
  speculative_start_ms?: number
  speculative_restart_ms?: number
  speculative_saved_ms?: number
  /** Browser-side proof that audible playback was actually scheduled/started. */
  browser_audio_playback_started?: boolean
  /** The live duplex path owns delivery/recovery for this turn even before audio proof arrives. */
  duplex_transport_owned?: boolean
}

/** Content-free server notification receipt, aligned to the browser PCM clock. */
const ACOUSTIC_SERVER_STAGES = {
  audio: "transport_audio_received",
  "bot-started-speaking": "server_bot_speaking",
  "audio.reply": "server_reply_announced",
  "speech.duck": "server_speech_duck",
  "speech.unduck": "server_speech_unduck",
  "speech.interrupted": "server_interrupted",
} as const satisfies Record<string, AcousticTimingEvent["event"]>

export type DuplexTurnResult = {
  userText: string
  assistantText: string
  /**
   * The answer part of assistantText: without the acknowledgement ("One
   * moment.") or tool narration the server labelled filler / progress.
   */
  assistantAnswerText?: string
  conversationId: string | null
  turnId: string | null
  /** Asked while this one was being answered, and not answered yet. */
  next?: string
  cancelled: boolean
  events: VoiceSessionEvent[]
  latency: DuplexLatencyStages
}

/** Phase 5: barge-in reconciliation — what the user actually heard. */
export type SpeechInterruptedInfo = {
  reconciledText: string
  /** The answer part of what was heard (no filler or tool narration). */
  reconciledAnswerText?: string
  draftChars: number
  droppedChars: number
  playbackOffsetMs: number | null
}

export type SpeechStoppedInfo = {
  replyId: number | null
  /** The reply is still being generated; its text keeps arriving. */
  workContinues: boolean
}

export type AssistantNotice = {
  kind: string
  text: string
  replyId: number | null
}

type Options = {
  enabled?: boolean
  conversationId?: string | null
  agentId?: string | null
  sensitivity?: string
  /** Preferred mic device (Phase 1 selector). */
  micDeviceId?: string | null
  /** near_field | far_field | auto — Phase 1 near/far tuning. */
  micProfileOverride?: MicFieldProfile
  /** E2E harness / forced legacy path — skip Pipecat even when the flag is on. */
  forceHttpDuplex?: boolean
  /** Explicit test-only browser audio capture. The factory does not start recording. */
  acousticAcceptanceFactory?: (ctx: AudioContext) => Pick<VoicePcmPlayerOptions, "acceptanceOutputTap" | "onAcousticTiming">
  getHistory?: () => Array<{ role: string; content: string }>
  onUserFinal?: (text: string) => void
  /**
   * A final transcript the server will not treat as a turn ("yeah" over the
   * bot, an echo of the bot, "you there?" while it thinks). The reply on
   * screen is left as it is and no user message is added.
   */
  onBackchannel?: (text: string, reason: string) => void
  onAssistantDelta?: (text: string) => void
  onSpeechInterrupted?: (info: SpeechInterruptedInfo) => void
  /**
   * "Stop talking, keep working": the server silenced the reply's audio but its
   * text keeps streaming and is saved in full. The reply on screen is kept.
   */
  onSpeechStopped?: (info: SpeechStoppedInfo) => void
  /** A short one-time note from the server (e.g. "still working on it"). */
  onAssistantNotice?: (notice: AssistantNotice) => void
  onTurnComplete?:(result: DuplexTurnResult) => void
  onError?: (message: string, billing?: boolean) => void
  /**
   * Recovery path when Pipecat produces assistant text but no audio frames.
   * The caller may synthesize that exact reply through the existing HTTP TTS
   * path; late Pipecat PCM for that turn is ignored to prevent double speech.
   */
  onAudioMissing?: (assistantText: string) => void
  onConversationId?: (id: string) => void
}

function normalizeTranscript(text: string): string {
  return text.trim().toLowerCase().replace(/\s+/g, " ")
}

/** Legacy duplex endpointing: distinguish sentence completion from hesitation. */
function legacyEndpointDelayMs(text: string): number {
  const value = text.trim()
  if (!value) return 900
  // Explicit unfinished clauses, fillers and trailing conjunctions need time.
  if (/(?:[,;:]|\\b(?:and|but|because|so|if|when|while|although|or|to|that|um|uh|like))$/i.test(value)) return 1250
  if (/\\b(?:can you|could you|would you|i want to|i need to|the thing is|what if)$/i.test(value)) return 1250
  if (/[.!?]$/.test(value)) return 380
  // Short, unpunctuated segments are frequently incomplete.
  if (value.split(/\\s+/).length <= 4) return 850
  return 650
}

/** Short, explicit commands are legitimate interruptions, unlike acknowledgments. */
function legacyInterruptionIntent(transcript: string, confidence: number): boolean {
  const normalized = normalizeTranscript(transcript).replace(/[.!?,]/g, "")
  if (!normalized || confidence < 0.5) return false
  if (/^(stop|wait|pause|hold on|cancel|no stop|hang on)$/.test(normalized)) return true
  if (/^(yeah|yes|okay|ok|right|mm hmm|uh huh|sure|thanks)$/.test(normalized)) return false
  return normalized.split(/\\s+/).length >= 2
}

/** True when final meaningfully diverges from the speculative partial (restart needed). */
function speculativeTranscriptDiverged(partial: string, finalText: string): boolean {
  const a = normalizeTranscript(partial)
  const b = normalizeTranscript(finalText)
  if (!a || !b) return true
  if (a === b) return false
  // Final is a short extension of the partial — keep speculative turn.
  if (b.startsWith(a) && b.length - a.length <= 24) return false
  if (a.startsWith(b) && a.length - b.length <= 12) return false
  const wa = new Set(a.split(" ").filter(Boolean))
  const wb = new Set(b.split(" ").filter(Boolean))
  let inter = 0
  for (const w of wa) if (wb.has(w)) inter += 1
  const union = wa.size + wb.size - inter
  if (union === 0) return true
  return inter / union < 0.72
}

// Longest a barge-in mutes late frames of the reply it cancelled.
const INTERRUPTED_AUDIO_DROP_MS = 1500

export function useVoiceDuplexSession(options: Options) {
  const [presence, setPresence] = useState<VoicePresenceState>("idle")
  // RAF callbacks read the latest presence without capturing a stale render.
  const presenceRef = useRef(presence)
  presenceRef.current = presence
  const [liveSound] = useState(() => createVoiceLive<VoiceSound>(null))
  const [provisionalTranscript, setProvisionalTranscript] = useState("")
  const [latency, setLatency] = useState<DuplexLatencyStages>({})
  const [isActive, setIsActive] = useState(false)
  // Browser autoplay gate tripped mid-session (e.g. a slow cold turn outlives the
  // "Talk" tap's user-activation window). The reply audio is kept queued rather
  // than dropped — see playNext's catch — until a fresh gesture calls
  // resumeBlockedPlayback(). Root cause of "no audio, no visible error": this used
  // to silently discard the blob and suppress its own toast with nothing else
  // surfacing it, so the orb looked normal forever with zero sound.
  const [playbackBlocked, setPlaybackBlocked] = useState(false)
  const [orchestration, setOrchestration] = useState<"http" | "pipecat">("http")
  // Mic muted while the session stays connected. Previously the mic button called
  // toggle(), which tore the whole session down -- so "mute" ended the call, and the
  // orb was left reading "voice paused" beside "voice channel is live".
  const [micMuted, setMicMuted] = useState(false)
  const [liveMicLevels] = useState(() => createVoiceLive<MicLevelSnapshot | null>(null))
  const [micEffective, setMicEffective] = useState<MicEffectiveSettings | null>(null)
  const [micProfile, setMicProfile] = useState<string | null>(null)
  // Read by emitMicDiagnostics through refs so its identity never changes. If it
  // depended on this state, every level update would re-create teardownMic and
  // re-run the unmount cleanup below, tearing down a live session.
  const micEffectiveRef = useRef<MicEffectiveSettings | null>(null)
  const micProfileRef = useRef<string | null>(null)
  micEffectiveRef.current = micEffective
  micProfileRef.current = micProfile
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatus | null>(null)

  const optsRef = useRef(options)
  optsRef.current = options

  const phase1FlagsRef = useRef<VoiceMicPhase1Flags>(voiceMicPhase1FlagsFromStatus(null))
  const phase2FlagsRef = useRef<VoiceMicPhase2Flags>(voiceMicPhase2FlagsFromStatus(null))
  const echoLeakRef = useRef(new EchoLeakMonitor())
  const voiceStatusRef = useRef<VoiceStatus | null>(null)
  const micSessionIdRef = useRef<string | null>(null)
  const telemetryTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const micProcessorRef = useRef<VoiceMicProcessorHandle | null>(null)

  const wsRef = useRef<WebSocket | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const audioCtxSharedRef = useRef(false)
  const processorRef = useRef<AudioNode | null>(null)
  const analyserRef = useRef<VoiceAnalyserHandle | null>(null)
  const rafRef = useRef<number | null>(null)
  const turnStateRef = useRef<Record<string, unknown> | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const turnIdRef = useRef<string | null>(null)
  const agentSpeakingRef = useRef(false)
  const audioElRef = useRef<HTMLAudioElement | null>(null)
  const playbackWiredRef = useRef(false)
  const audioQueueRef = useRef<Blob[]>([])
  // Preload the next encoded segment while the current one plays. Switching
  // a single HTMLAudioElement at ended incurs an extra network/media decode
  // turn; the standby element is already decoded enough to begin immediately.
  const standbyAudioRef = useRef<HTMLAudioElement | null>(null)
  const standbyBlobRef = useRef<Blob | null>(null)
  const standbyUrlRef = useRef<string | null>(null)
  const playingUrlRef = useRef<string | null>(null)
  const playbackGenerationRef = useRef(0)
  // Legacy HTTP TTS: decoded MP3 phrases are placed on a single WebAudio
  // sample clock, instead of starting a new HTML media player at each boundary.
  const scheduledTtsSourcesRef = useRef<AudioBufferSourceNode[]>([])
  const scheduledTtsUntilRef = useRef(0)
  const ttsDecodeChainRef = useRef<Promise<void>>(Promise.resolve())
  const ttsDecodedModeRef = useRef(false)
  const ttsHtmlFallbackRef = useRef(false)
  const playingRef = useRef(false)
  const playbackBlockedRef = useRef(false)
  const marksRef = useRef<Record<string, number>>({})
  const activeRef = useRef(false)
  const micMutedRef = useRef(false)
  // Set before any deliberate ws.close(). Closing a CONNECTING socket fires
  // `onerror` (measured -- see scripts/probe-ws-error-conditions.mjs), which is how
  // a user-requested hangup surfaced as "Voice connection interrupted".
  const intentionalCloseRef = useRef(false)
  const reconnectAttemptRef = useRef(0)
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const socketOpenedRef = useRef(false)
  // One failure can raise both `error` and `close`; this collapses them to a single
  // decision so a retry is not scheduled twice.
  const failureHandledRef = useRef(false)
  // The user wants a session. Distinct from activeRef, which only turns true once
  // the socket opens -- so a refused first connect would otherwise look like nobody
  // was waiting and be silently swallowed.
  const sessionWantedRef = useRef(false)
  // Prevent overlapping async start() calls before the socket becomes active.
  const startingRef = useRef(false)
  // Invalidates asynchronous startup continuations after stop/unmount.
  const startupEpochRef = useRef(0)
  // Re-entry points for a retry, assigned once the callbacks below exist.
  const startPipecatRef = useRef<(() => Promise<void>) | null>(null)
  const teardownMicRef = useRef<(() => void) | null>(null)
  // Mute survives a reconnect: it is the user's standing choice, not session state.
  const pendingMuteRestoreRef = useRef(false)
  // Retryable refusals (service_failure) explain themselves in an error frame and
  // are then followed by a close. Hold that explanation so the end of the ladder
  // can repeat it instead of replacing it with the generic string.
  const lastServerErrorRef = useRef<string | null>(null)
  // Mirrored into state as well as the ref: the ref is what the retry ladder
  // reads, but a ref cannot re-render the orb, and the orb is where a person
  // actually finds out why voice stopped. Without this the surface had no access
  // to the server's explanation at all.
  const [lastServerError, setLastServerError] = useState<string | null>(null)
  const lastServerErrorBillingRef = useRef(false)
  // Held for diagnostics only. Always pass it through redactVoiceWsUrl before it
  // leaves this module: the access token rides in the query string.
  const wsUrlRef = useRef<string | null>(null)
  const orchestrationRef = useRef<"http" | "pipecat">("http")
  // Pipecat reply playback (AudioWorklet player, or the buffer-source fallback).
  const pcmPlayerRef = useRef<VoicePcmPlayer | null>(null)
  const pendingPcmStartupRef = useRef<ReturnType<typeof ownVoiceStartupResource<VoicePcmPlayer>> | null>(null)
  const pcmBlockedQueueRef = useRef<Array<{ pcm: Int16Array; sampleRate: number; replyId?: number }>>([])
  // One decoder per reply stream, so a sample split across two messages survives.
  const pcmDecoderRef = useRef(createPcm16StreamDecoder())
  const assistantTextRef = useRef("")
  // Answer-labelled text only (no filler / tool narration), for the turn result.
  const assistantAnswerTextRef = useRef("")
  // What the player actually played, per reply id, reported to the server when
  // session.ready says playback-grounded history is on.
  const playbackTrackerRef = useRef(createPlaybackProgressTracker())
  const playbackReportsEnabledRef = useRef(false)
  const playbackReportTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const continuityLastSentRef = useRef(-Infinity)
  const acousticAcceptancePlayerOptionsRef = useRef<Pick<VoicePcmPlayerOptions, "acceptanceOutputTap" | "onAcousticTiming">>({})
  const lastUserFinalRef = useRef("")
  // A question is being answered: from its words until the answer is complete or cut off.
  const answeringRef = useRef(false)
  // The agent this session was opened for, once the server has let the person in. Undefined until then.
  const readyForAgentRef = useRef<string | null | undefined>(undefined)
  const reopenRef = useRef<() => void>(() => {})
  const reopenWantedRef = useRef(false)
  // Pipecat keeps one websocket alive across many turns. Completion is per turn,
  // not per socket. This guard prevents a close event from re-dispatching a turn
  // already committed by the explicit assistant_turn.complete marker.
  const pipecatTurnCompletionDispatchedRef = useRef(false)
  // Physical-output watchdog: a healthy text turn with zero audio frames is not
  // a successful voice turn. Keep this separate from autoplay blocking: that
  // path has audio but cannot play it; this path means TTS/audio transport never
  // delivered anything to the browser.
  const audioReplyWatchdogRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  // After a barge-in, audio frames of the cancelled reply can still be on the
  // wire. They are dropped until the user's next turn starts, so the stopped
  // reply never resumes or replays.
  // After a barge-in, late frames of the cancelled reply are dropped until the
  // user's next final transcript, or for a short window at most, so a
  // transcript/interrupt arriving out of order can never mute the next answer.
  const dropAudioUntilRef = useRef(0)
  const droppingInterruptedAudio = () => performance.now() < dropAudioUntilRef.current
  // Newer servers tag every audio frame and the interruption with the reply
  // they belong to; frames of an interrupted reply are dropped by that id,
  // and the time window above only covers servers that send no id.
  const interruptedReplyIdRef = useRef<number | null>(null)
  const strictAudioGenerationRef = useRef(false)
  const audioGenerationNegotiationRef = useRef(createAudioGenerationNegotiation())
  const highestAudioReplyRef = useRef(-1)
  // A PCM-only cut does not cancel the independent HTTP TTS pipeline, but
  // must revoke any pending sound unlock for the previous PCM queue.
  const pcmRecoveryEpochRef = useRef(0)
  const generationFaultRef = useRef(false)
  // voice_overlap_duck_v1: the reply is ducked while the server classifies a
  // user turn that overlaps it (speech.duck / speech.unduck).
  const overlapDuckRef = useRef(createOverlapDuckState())
  // Local duck is deliberately provisional: server intent classification owns
  // interruption/cancellation. Never infer an intent from microphone amplitude.
  const localDuckSinceRef = useRef<number | null>(null)
  const localDuckActiveRef = useRef(false)
  const localDuckLastLoudRef = useRef(0)
  const endOverlapDuck = () => {
    if (overlapDuckRef.current.reset() && !localDuckActiveRef.current) pcmPlayerRef.current?.setDuck(false)
  }
  // The current reply was silenced by a "stop talking" (speech_stop) while its
  // text keeps streaming: no HTTP TTS fallback may speak it again.
  const speechMutedRef = useRef(false)
  // An explain aside answering now, while the running reply's work goes on.
  const asideRef = useRef<{ userText: string; text: string } | null>(null)
  const appendAsideText = (delta: string) => {
    const aside = asideRef.current ?? { userText: "", text: "" }
    aside.text += delta
    asideRef.current = aside
    optsRef.current.onAssistantDelta?.(aside.text)
  }
  // Server notices already shown, by kind and reply id (each is one-time).
  const noticesShownRef = useRef(new Set<string>())
  const isInterruptedReplyAudio = (replyId: unknown): boolean => {
    if (typeof replyId === "number") {
      const cut = interruptedReplyIdRef.current
      return cut !== null && replyId <= cut
    }
    return droppingInterruptedAudio()
  }
  const audioFramesReceivedRef = useRef(0)
  // performance.now() of the reply's first audio frame, for the playback.started report.
  const firstAudioReceivedAtRef = useRef<number | null>(null)
  // A non-empty PCM frame can still be digital silence. Keep transport receipt
  // separate from audible-energy receipt so silent provider output cannot disable
  // the recovery watchdog.
  const audibleAudioFramesRef = useRef(0)
  const maxPcmPeakRef = useRef(0)
  // Do not confuse server/provider TTFA with browser playback. This flag flips
  // only after WebAudio/HTMLAudio successfully starts on the client.
  const browserAudioPlaybackStartedRef = useRef(false)
  // Once the no-audio watchdog hands the turn to HTTP TTS, suppress any late
  // Pipecat PCM for that same turn so two voices never speak the reply at once.
  const audioFallbackTriggeredRef = useRef(false)
  // Output-path diagnostics stay browser-local. A running AudioContext can still
  // be suspended by the browser after the initial Talk gesture; listen for that
  // transition so the UI surfaces Enable sound instead of silently losing audio.
  const outputContextStateHandlerRef = useRef<(() => void) | null>(null)
  const outputFailureNotifiedRef = useRef(false)
  const speculativeRef = useRef<{
    text: string
    turnId: string
    startedAt: number
  } | null>(null)

  const clearAudioReplyWatchdog = useCallback(() => {
    if (audioReplyWatchdogRef.current) {
      clearTimeout(audioReplyWatchdogRef.current)
      audioReplyWatchdogRef.current = null
    }
  }, [])

  // Report how much of each reply the player has played. Called on a timer
  // while audio plays, when the player drains, and (with interrupted) right
  // before playback is cut, so the server can cut history to what was heard.
  const sendPlaybackProgress = useCallback(
    (reason: PlaybackProgressReason, options?: { interrupted?: boolean; replyId?: unknown }) => {
      if (!playbackReportsEnabledRef.current || orchestrationRef.current !== "pipecat") return
      const ws = wsRef.current
      if (!ws || ws.readyState !== WebSocket.OPEN) return
      const played = pcmPlayerRef.current?.playedSeconds() ?? 0
      const reports = playbackTrackerRef.current.reports(played, {
        reason,
        interrupted: options?.interrupted,
        ensureReplyId: options?.replyId,
      })
      // One bounded content-free snapshot per five seconds, never per audio
      // frame. These counters are observations, not proof of audible defects.
      const now = performance.now()
      const diagnostics = pcmPlayerRef.current?.diagnostics?.()
      if (reports.length && diagnostics && now - continuityLastSentRef.current >= 5000) {
        continuityLastSentRef.current = now
        void postVoiceOutputDiagnostics({
          event: "playback_continuity",
          session_id: micSessionIdRef.current,
          turn_id: turnIdRef.current,
          orchestration: "pipecat",
          reply_id: reports[reports.length - 1]?.reply_id ?? null,
          audio_context_state: audioCtxRef.current?.state ?? null,
          pcm_diagnostics: diagnostics,
        })
      }
      for (const report of reports) {
        try {
          ws.send(encodePlaybackProgress(report))
        } catch {
          /* best effort: the server falls back to its own estimate */
        }
      }
      return reports
    },
    [],
  )

  const stopPlaybackReportTimer = useCallback(() => {
    if (playbackReportTimerRef.current) {
      clearInterval(playbackReportTimerRef.current)
      playbackReportTimerRef.current = null
    }
  }, [])

  const emitOutputDiagnostic = useCallback(
    (
      event:
        | "audio_missing"
        | "audio_silent"
        | "output_unavailable"
        | "playback_blocked"
        | "playback_started"
        | "playback_recovered",
    ) => {
      const ctx = audioCtxRef.current
      void postVoiceOutputDiagnostics({
        session_id: micSessionIdRef.current,
        turn_id: turnIdRef.current,
        orchestration: orchestrationRef.current,
        event,
        audio_context_state: ctx?.state ?? null,
        pcm_frames_received: audioFramesReceivedRef.current,
        audible_pcm_frames: audibleAudioFramesRef.current,
        max_pcm_peak: maxPcmPeakRef.current,
        fallback_triggered: audioFallbackTriggeredRef.current,
        playback_blocked: playbackBlockedRef.current,
        browser_audio_playback_started: browserAudioPlaybackStartedRef.current,
        pcm_diagnostics: pcmPlayerRef.current?.diagnostics?.(),
      })
    },
    [],
  )


  const armAudioReplyWatchdog = useCallback(() => {
    clearAudioReplyWatchdog()
    audioReplyWatchdogRef.current = setTimeout(() => {
      audioReplyWatchdogRef.current = null
      if (
        !speechMutedRef.current &&
        sessionWantedRef.current &&
        activeRef.current &&
        assistantTextRef.current.trim() &&
        audibleAudioFramesRef.current === 0
      ) {
        const assistantText = assistantTextRef.current.trim()
        emitOutputDiagnostic(
          audioFramesReceivedRef.current > 0 ? "audio_silent" : "audio_missing",
        )
        const recover = optsRef.current.onAudioMissing
        if (recover && !audioFallbackTriggeredRef.current) {
          audioFallbackTriggeredRef.current = true
          // Keep the duplex mic's normal echo/barge-in behavior active while
          // HTTP TTS owns audible output for this turn.
          agentSpeakingRef.current = true
          setPresence("speaking")
          recover(assistantText)
          return
        }
        setPresence("error")
        optsRef.current.onError?.(
          "Voice reply arrived, but audible audio was not received. Try again.",
        )
      }
    }, 5000)
  }, [clearAudioReplyWatchdog, emitOutputDiagnostic])

  const stopPcmPlayback = useCallback(() => {
    pcmRecoveryEpochRef.current += 1
    // Short fade-out in the player rather than a hard stop: cutting a waveform
    // mid-cycle is itself a click.
    pcmPlayerRef.current?.flush()
    // The flush also restores the player's gain, so no duck is left pending.
    overlapDuckRef.current.reset()
    // A flushed reply must not carry a provisional microphone duck into
    // the next reply. Fresh microphone activity can establish a new hold.
    localDuckActiveRef.current = false
    localDuckSinceRef.current = null
    localDuckLastLoudRef.current = 0
    // The player's played count restarts at the flush; so does the timeline.
    playbackTrackerRef.current.reset()
    pcmBlockedQueueRef.current = []
    pcmDecoderRef.current.reset()
  }, [])

  const stopPlayback = useCallback(() => {
    clearAudioReplyWatchdog()
    audioFramesReceivedRef.current = 0
    audibleAudioFramesRef.current = 0
    maxPcmPeakRef.current = 0
    browserAudioPlaybackStartedRef.current = false
    audioFallbackTriggeredRef.current = false
    playbackGenerationRef.current += 1
    for (const source of scheduledTtsSourcesRef.current) {
      try { source.stop() } catch { /* source already finished */ }
      source.disconnect()
    }
    scheduledTtsSourcesRef.current = []
    scheduledTtsUntilRef.current = 0
    ttsDecodeChainRef.current = Promise.resolve()
    ttsDecodedModeRef.current = false
    ttsHtmlFallbackRef.current = false
    playingRef.current = false
    audioQueueRef.current = []
    const standby = standbyAudioRef.current
    if (standby) { standby.pause(); standby.removeAttribute("src") }
    if (standbyUrlRef.current) URL.revokeObjectURL(standbyUrlRef.current)
    standbyAudioRef.current = null
    standbyBlobRef.current = null
    standbyUrlRef.current = null
    if (playingUrlRef.current) URL.revokeObjectURL(playingUrlRef.current)
    playingUrlRef.current = null
    playbackWiredRef.current = false
    playbackBlockedRef.current = false
    setPlaybackBlocked(false)
    stopPcmPlayback()
    const el = audioElRef.current
    if (el) {
      el.onended = null
      el.onerror = null
      try {
        el.pause()
        el.removeAttribute("src")
        el.load()
      } catch {
        /* ignore */
      }
    }
    audioElRef.current = null
  }, [clearAudioReplyWatchdog, stopPcmPlayback])

  const stopMicTelemetry = useCallback(() => {
    if (telemetryTimerRef.current) {
      clearInterval(telemetryTimerRef.current)
      telemetryTimerRef.current = null
    }
  }, [])

  const emitMicDiagnostics = useCallback(
    (event: "session_start" | "periodic" | "session_end" | "echo_test") => {
      const flags = phase1FlagsRef.current
      if (!flags.micTelemetry && event !== "echo_test") return
      if (event === "echo_test" && !phase2FlagsRef.current.echoTestMode) return
      const levels = micProcessorRef.current?.getLastLevels() || liveMicLevels.now()
      const micEffective = micEffectiveRef.current
      const micProfile = micProfileRef.current
      if (!levels && event === "periodic") return
      const echoLeak =
        event === "echo_test" ? echoLeakRef.current.reset() : undefined
      void postMicDiagnostics({
        session_id: micSessionIdRef.current || undefined,
        orchestration: orchestrationRef.current,
        mic_profile: micProfile || undefined,
        device_label: micEffective?.label,
        effective_settings: micEffective || undefined,
        metrics: {
          ...(levels || {}),
          ...(echoLeak ? { echo_leak: echoLeak } : {}),
        },
        event: event === "echo_test" ? "echo_test" : event,
      })
    },
    [liveMicLevels],
  )

  // The player drained (or was flushed): the bot is no longer audible.
  const handlePcmActiveChange = useCallback(
    (playing: boolean) => {
      if (playing) return
      sendPlaybackProgress("drained")
      agentSpeakingRef.current = false
      if (phase2FlagsRef.current.echoTestMode) {
        emitMicDiagnostics("echo_test")
      }
      if (activeRef.current) setPresence("listening")
    },
    [emitMicDiagnostics, sendPlaybackProgress],
  )

  const handleConfirmedPcmStart = useCallback((ctx: AudioContext, frameTime: number) => {
    if (audioCtxRef.current !== ctx || ctx.state !== "running" || browserAudioPlaybackStartedRef.current) return
    const receivedAt = firstAudioReceivedAtRef.current
    if (receivedAt === null || !Number.isFinite(frameTime)) return
    browserAudioPlaybackStartedRef.current = true
    emitOutputDiagnostic("playback_started")
    setLatency((prev) => ({ ...prev, browser_audio_playback_started: true }))
    const ws = wsRef.current
    if (orchestrationRef.current !== "pipecat" || ws?.readyState !== WebSocket.OPEN) return
    // Relate the renderer's frame position to this document's monotonic clock.
    // Cap translation to time since receipt, never add a predicted buffer lead.
    const noticeAt = performance.now()
    const renderAt = Math.max(receivedAt, noticeAt - Math.max(0, ctx.currentTime - frameTime) * 1000)
    const message = encodePipecatPlaybackStarted(renderAt - receivedAt)
    try { if (message) ws.send(message) } catch { /* best-effort timing metric */ }
  }, [emitOutputDiagnostic])

  const enqueuePcm = useCallback(
    (pcm: Int16Array, sampleRate: number, replyId?: number) => {
      if (strictAudioGenerationRef.current && (generationFaultRef.current || typeof replyId !== "number" || !Number.isSafeInteger(replyId) || replyId < highestAudioReplyRef.current || replyId <= (interruptedReplyIdRef.current ?? -1))) return
      const ctx = audioCtxRef.current
      if (pcm.length === 0) return
      if (!ctx) {
        if (!outputFailureNotifiedRef.current) {
          outputFailureNotifiedRef.current = true
          emitOutputDiagnostic("output_unavailable")
          setPresence("error")
          optsRef.current.onError?.(
            "Voice audio output is unavailable in this browser. End the call and try again.",
          )
        }
        return
      }
      if (ctx.state !== "running" || playbackBlockedRef.current) {
        if (!playbackBlockedRef.current) emitOutputDiagnostic("playback_blocked")
        // Pipecat uses WebAudio PCM, not HTMLAudioElement.play(). Browsers can
        // suspend an AudioContext without throwing, which previously meant audio
        // frames were scheduled onto a silent clock and the user heard nothing.
        // Keep a bounded copy and surface the same explicit "Enable sound" recovery
        // used by the HTTP TTS path.
        pcmBlockedQueueRef.current.push({
          pcm: new Int16Array(pcm),
          sampleRate: sampleRate || 16000,
          replyId,
        })
        if (pcmBlockedQueueRef.current.length > 80) {
          pcmBlockedQueueRef.current.splice(0, pcmBlockedQueueRef.current.length - 80)
        }
        playbackBlockedRef.current = true
        setPlaybackBlocked(true)
        return
      }
      // Normally created with the session; the fallback covers a frame that
      // arrives before that (or a player lost to a context swap).
      let player = pcmPlayerRef.current
      if (!player) {
        player = createBufferSourcePcmPlayer(ctx, {
          onActiveChange: handlePcmActiveChange,
          ...acousticAcceptancePlayerOptionsRef.current,
        })
        pcmPlayerRef.current = player
      }
      try {
        player.enqueue(pcm, sampleRate || 16000, replyId)
        // The worklet confirms start from its render thread. The scheduled
        // buffer-source fallback has no render receipt; do not emit one.
      } catch {
        // A WebAudio scheduling failure used to drop this chunk silently even
        // though the server had delivered valid PCM. Hold the chunk and move the
        // session into the explicit sound-unlock recovery path instead.
        pcmBlockedQueueRef.current.unshift({
          pcm: new Int16Array(pcm),
          sampleRate: sampleRate || 16000,
          replyId,
        })
        playbackBlockedRef.current = true
        setPlaybackBlocked(true)
        if (!outputFailureNotifiedRef.current) {
          outputFailureNotifiedRef.current = true
          optsRef.current.onError?.(
            "Voice audio could not start. Tap Enable sound, then try again.",
          )
        }
        return
      }
      agentSpeakingRef.current = true
      setPresence("speaking")
    },
    [emitOutputDiagnostic, handlePcmActiveChange],
  )

  const clearStandbyAudio = useCallback(() => {
    const standby = standbyAudioRef.current
    if (standby) {
      standby.onended = null
      standby.onerror = null
      standby.pause()
      standby.removeAttribute("src")
    }
    if (standbyUrlRef.current) URL.revokeObjectURL(standbyUrlRef.current)
    standbyAudioRef.current = null
    standbyBlobRef.current = null
    standbyUrlRef.current = null
  }, [])

  const preloadNextAudio = useCallback(() => {
    if (standbyAudioRef.current || playbackBlockedRef.current) return
    const next = audioQueueRef.current[0]
    if (!next) return
    const el = new Audio()
    const url = URL.createObjectURL(next)
    el.preload = "auto"
    el.src = url
    el.load()
    standbyAudioRef.current = el
    standbyBlobRef.current = next
    standbyUrlRef.current = url
  }, [])

  const playNext = useCallback(async () => {
    if (playingRef.current) return
    // Autoplay gate is open — wait for resumeBlockedPlayback() (a fresh user
    // gesture) instead of burning through the queue on every arriving chunk,
    // each of which would fail the same way and previously got silently dropped.
    if (playbackBlockedRef.current) return
    const next = audioQueueRef.current.shift()
    if (!next) return
    playingRef.current = true
    const generation = playbackGenerationRef.current

    await unlockVoicePlayback()
    if (generation !== playbackGenerationRef.current) return

    // A prepared element avoids a decode/startup gap at segment boundaries.
    const standbyMatches = standbyBlobRef.current === next
    if (standbyMatches && standbyAudioRef.current) {
      audioElRef.current = standbyAudioRef.current
      playingUrlRef.current = standbyUrlRef.current
      standbyAudioRef.current = null
      standbyBlobRef.current = null
      standbyUrlRef.current = null
      playbackWiredRef.current = false
    } else if (standbyAudioRef.current) {
      clearStandbyAudio()
    }

    if (!audioElRef.current) audioElRef.current = new Audio()
    const el = audioElRef.current
    const ownsElement = () => generation === playbackGenerationRef.current && audioElRef.current === el
    const releaseElement = () => {
      el.onended = null
      el.onerror = null
      playingRef.current = false
      if (playingUrlRef.current) URL.revokeObjectURL(playingUrlRef.current)
      playingUrlRef.current = null
      audioElRef.current = null
      playbackWiredRef.current = false
    }
    el.onended = () => {
      if (!ownsElement()) return
      releaseElement()
      void playNext()
    }
    el.onerror = () => {
      if (!ownsElement()) return
      releaseElement()
      optsRef.current.onError?.("Audio playback failed during voice reply")
      void playNext()
    }
    const url = playingUrlRef.current || URL.createObjectURL(next)
    playingUrlRef.current = url
    if (analyserRef.current && !playbackWiredRef.current) {
      try {
        analyserRef.current.connectElement(el)
        playbackWiredRef.current = true
      } catch {
        /* analyser optional — still attempt audible playback */
      }
    }
    if (el.src !== url && !el.src.endsWith(url)) el.src = url
    try {
      await el.play()
      if (!ownsElement()) return
      preloadNextAudio()
      if (!browserAudioPlaybackStartedRef.current) {
        emitOutputDiagnostic("playback_started")
      }
      browserAudioPlaybackStartedRef.current = true
      setLatency((prev) => ({ ...prev, browser_audio_playback_started: true }))
    } catch (err) {
      if (!ownsElement()) return
      releaseElement()
      const blocked =
        err instanceof DOMException && (err.name === "NotAllowedError" || err.name === "AbortError")
      if (blocked) {
        emitOutputDiagnostic("playback_blocked")
        // Keep the reply — put it back at the front of the queue rather than
        // discarding it, and stop draining until a real gesture unlocks output.
        // Immediately retrying here would just fail identically on repeat, so
        // the queue would silently empty out with the user hearing nothing.
        audioQueueRef.current.unshift(next)
        playbackBlockedRef.current = true
        setPlaybackBlocked(true)
        optsRef.current.onError?.(
          "Audio playback is blocked. Tap Talk once to enable sound, then try again.",
        )
        return
      }
      optsRef.current.onError?.("Audio playback failed during voice reply")
      void playNext()
    }
  }, [clearStandbyAudio, emitOutputDiagnostic, preloadNextAudio])

  /** Fresh user gesture (tap "Enable sound" / mic) — retry the held-back reply. */
  const resumeBlockedPlayback = useCallback(async () => {
    if (!playbackBlockedRef.current) return
    const stillCurrent = capturePlaybackRecovery(() => ({
      socket: wsRef.current, context: audioCtxRef.current, epoch: startupEpochRef.current,
    }))
    const generation = playbackGenerationRef.current
    const pcmRecoveryEpoch = pcmRecoveryEpochRef.current
    const ownsRecovery = () => stillCurrent() && generation === playbackGenerationRef.current
      && pcmRecoveryEpoch === pcmRecoveryEpochRef.current
    const ctx = audioCtxRef.current
    await unlockVoicePlayback()
    if (!ownsRecovery()) return
    if (ctx && isResumableAudioState(ctx.state)) {
      await ensureAudioOutputRunning(ctx)
      if (!ownsRecovery()) return
    }
    const outputRunning = !ctx || ctx.state === "running"
    if (!outputRunning) {
      setPlaybackBlocked(true)
      return
    }
    playbackBlockedRef.current = false
    outputFailureNotifiedRef.current = false
    setPlaybackBlocked(false)
    emitOutputDiagnostic("playback_recovered")
    const recovered = replayVoiceQueue(pcmBlockedQueueRef.current, chunk => {
      enqueuePcm(chunk.pcm, chunk.sampleRate, chunk.replyId)
      return !playbackBlockedRef.current
    })
    if (!recovered) return
    void playNext()
  }, [emitOutputDiagnostic, enqueuePcm, playNext])
  const resumeBlockedPlaybackRef = useRef(resumeBlockedPlayback)
  resumeBlockedPlaybackRef.current = resumeBlockedPlayback

  const scheduleDecodedTts = useCallback(async (
    bytes: Uint8Array,
    generation: number,
  ): Promise<boolean> => {
    const ctx = audioCtxRef.current
    if (!ctx || ctx.state !== "running") return false
    let decoded: AudioBuffer
    try {
      // Each server audio.delta contains a complete MP3 phrase, not an
      // arbitrary MP3 transport fragment. Decode before committing its slot.
      decoded = await ctx.decodeAudioData(bytes.buffer.slice(
        bytes.byteOffset, bytes.byteOffset + bytes.byteLength,
      ) as ArrayBuffer)
    } catch {
      return false
    }
    if (generation !== playbackGenerationRef.current) return true
    const source = ctx.createBufferSource()
    source.buffer = decoded
    source.connect(ctx.destination)
    const startAt = Math.max(ctx.currentTime + 0.012, scheduledTtsUntilRef.current)
    scheduledTtsUntilRef.current = startAt + decoded.duration
    scheduledTtsSourcesRef.current.push(source)
    source.onended = () => {
      scheduledTtsSourcesRef.current = scheduledTtsSourcesRef.current.filter((item) => item !== source)
      source.disconnect()
    }
    source.start(startAt)
    agentSpeakingRef.current = true
    setPresence("speaking")
    if (!browserAudioPlaybackStartedRef.current) {
      browserAudioPlaybackStartedRef.current = true
      emitOutputDiagnostic("playback_started")
      setLatency((prev) => ({ ...prev, browser_audio_playback_started: true }))
    }
    return true
  }, [emitOutputDiagnostic])

  const enqueueAudio = useCallback(
    (b64: string, contentType?: string) => {
      const raw = atob(b64)
      const bytes = new Uint8Array(raw.length)
      for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
      const blob = new Blob([bytes], { type: contentType || "audio/mpeg" })
      // Keep existing HTMLAudioElement path as a compatibility fallback when
      // MP3 decoding is unsupported or the shared AudioContext is suspended.
      // Promise serialization preserves the text/TTS phrase order even if
      // decoding the later phrase is faster.
      const generation = playbackGenerationRef.current
      ttsDecodeChainRef.current = ttsDecodeChainRef.current.then(async () => {
        if (generation !== playbackGenerationRef.current) return
        const decoded = !ttsHtmlFallbackRef.current && await scheduleDecodedTts(bytes, generation)
        if (generation !== playbackGenerationRef.current) return
        if (decoded) {
          ttsDecodedModeRef.current = true
          return
        }
        // Do not mix two independently timed output clocks within one reply.
        // The first failed decode selects HTML playback for the whole turn.
        if (ttsDecodedModeRef.current) {
          optsRef.current.onError?.("Voice audio decoding interrupted; please retry.")
          return
        }
        ttsHtmlFallbackRef.current = true
        audioQueueRef.current.push(blob)
        if (playingRef.current) preloadNextAudio()
        void playNext()
      }).catch(() => {
        if (generation === playbackGenerationRef.current) {
          optsRef.current.onError?.("Voice audio decoding failed.")
        }
      })
    },
    [playNext, preloadNextAudio, scheduleDecodedTts],
  )

  const stopRaf = () => {
    if (rafRef.current != null) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
  }

  const startMicTelemetry = useCallback(() => {
    stopMicTelemetry()
    const flags = phase1FlagsRef.current
    if (!flags.micTelemetry) return
    emitMicDiagnostics("session_start")
    telemetryTimerRef.current = setInterval(() => emitMicDiagnostics("periodic"), 5000)
  }, [emitMicDiagnostics, stopMicTelemetry])

  const setupVoiceMicrophone = useCallback(
    async (stillOwnsAttempt: () => boolean) => {
      const flags = phase1FlagsRef.current
      preferPlayAndRecordAudioSession()
      const { stream, effective, tuning, profile } = await acquireVoiceMicrophoneStream({
        flags,
        deviceId: optsRef.current.micDeviceId,
        profileOverride: optsRef.current.micProfileOverride,
      })
      const admitted = admitVoiceMicrophone(stream, stillOwnsAttempt)
      if (!admitted) return null
      streamRef.current = admitted
      setMicEffective(effective)
      setMicProfile(profile)
      return { stream, tuning, profile, prerollEnabled: flags.prerollV2 }
    },
    [],
  )

  const startRaf = () => {
    stopRaf()
    const tick = () => {
      const a = analyserRef.current
      if (a && activeRef.current) {
        const amplitude = a.getAmplitude()
        liveSound.set({ levels: a.getLevels(), amplitude })
        // Require sustained, relatively strong microphone input to reduce
        // accidental ducks from ambient noise. Only Pipecat PCM playback is
        // controlled; the server still determines whether to interrupt.
        const now = performance.now()
        // Speaker playback can leak into the mic despite browser echo cancellation.
        // Do not locally duck while output is audible until a separate
        // echo-discriminating speech signal is available. Server VAD/intent
        // still owns overlap ducking in that situation.
        const player = pcmPlayerRef.current
        const localPlaybackInProgress = player?.kind === "buffer-source" && player.isActive()
        const playbackAudible = presenceRef.current === "speaking" &&
          (browserAudioPlaybackStartedRef.current || localPlaybackInProgress)
        const eligible = orchestrationRef.current === "pipecat" &&
          !micMutedRef.current && player !== null && !playbackAudible
        if (eligible && amplitude >= 0.38) {
          localDuckLastLoudRef.current = now
          localDuckSinceRef.current ??= now
          if (!localDuckActiveRef.current && now - localDuckSinceRef.current >= 90) {
            localDuckActiveRef.current = true
            pcmPlayerRef.current?.setDuck(true)
          }
        } else {
          localDuckSinceRef.current = null
          if (localDuckActiveRef.current && now - localDuckLastLoudRef.current >= 350) {
            localDuckActiveRef.current = false
            if (!overlapDuckRef.current.isDucked()) pcmPlayerRef.current?.setDuck(false)
          }
        }
      }
      rafRef.current = requestAnimationFrame(tick)
    }
    rafRef.current = requestAnimationFrame(tick)
  }

  /** Mute/unmute the mic without dropping the session or the WebSocket. */
  const applyMicMuted = useCallback((next: boolean) => {
    micMutedRef.current = next
    setMicMuted(next)
    // Disabling the track is what actually stops capture; the send guard below is
    // belt-and-braces so muted silence is never fed to STT, where a long run of it
    // can otherwise read as end-of-turn.
    streamRef.current?.getAudioTracks().forEach((track) => {
      track.enabled = !next
    })
    if (next) {
      liveSound.set(null)
      liveMicLevels.set(null)
    }
  }, [liveMicLevels, liveSound])

  const toggleMicMute = useCallback(() => {
    applyMicMuted(!micMutedRef.current)
  }, [applyMicMuted])

  const cancelReconnect = useCallback(() => {
    if (reconnectTimerRef.current != null) {
      clearTimeout(reconnectTimerRef.current)
      reconnectTimerRef.current = null
    }
  }, [])

  /**
   * Single decision point for a socket that errored or closed.
   *
   * A deliberate hangup is ignored outright -- that is the "Voice connection
   * interrupted" fix. A genuine fault is retried a bounded number of times before
   * the user is told anything.
   */
  const handlePipecatSocketFailure = useCallback((diag?: VoiceSocketDiagnostic) => {
    if (failureHandledRef.current) return
    failureHandledRef.current = true

    // Why this logs instead of staying silent: the remaining unexplained report of
    // this toast could not be diagnosed from code alone, because the two facts that
    // separate the candidate causes -- the actual socket URL and the actual close
    // code -- exist only in the browser at the moment of failure. Recording them
    // means the next occurrence explains itself instead of requiring the user to
    // read DevTools by hand.
    recordVoiceSocketFailure({
      event: diag?.event ?? "error",
      url: redactVoiceWsUrl(wsUrlRef.current),
      code: diag?.code,
      reason: diag?.reason,
      wasClean: diag?.wasClean,
      everOpened: socketOpenedRef.current,
      attempt: reconnectAttemptRef.current,
      intentional: intentionalCloseRef.current,
      sessionWanted: sessionWantedRef.current,
      lastServerError: lastServerErrorRef.current,
    })

    const decision = decideSocketFailure({
      intentional: intentionalCloseRef.current,
      sessionActive: sessionWantedRef.current,
      attempt: reconnectAttemptRef.current,
      everOpened: socketOpenedRef.current,
    })

    if (decision.action === "ignore") return

    if (decision.action === "reconnect") {
      reconnectAttemptRef.current = decision.attempt
      // Presence is left alone here on purpose: retries are sub-second, and
      // flashing "disconnected" for a blip the user never notices is its own bug.
      cancelReconnect()
      reconnectTimerRef.current = setTimeout(() => {
        reconnectTimerRef.current = null
        if (!sessionWantedRef.current) return
        // Release the dead socket, mic and AudioContext first: startPipecat
        // allocates fresh ones and would otherwise leak the old set every retry.
        // Mute is the user's standing choice, so it survives the reconnect.
        const wasMuted = micMutedRef.current
        teardownMicRef.current?.()
        pendingMuteRestoreRef.current = wasMuted
        void startPipecatRef.current?.()
      }, decision.delayMs)
      return
    }

    setPresence("disconnected")
    optsRef.current.onError?.(
      resolveFailureMessage(lastServerErrorRef.current),
      lastServerErrorBillingRef.current,
    )
  }, [cancelReconnect])

  const teardownMic = useCallback(() => {
    // Everything below is a deliberate teardown, so mark intent before closing the
    // socket. Without this the close() below re-enters the failure handler.
    intentionalCloseRef.current = true
    cancelReconnect()
    stopRaf()
    localDuckSinceRef.current = null
    localDuckActiveRef.current = false
    localDuckLastLoudRef.current = 0
    overlapDuckRef.current.reset()
    stopMicTelemetry()
    emitMicDiagnostics("session_end")
    micProcessorRef.current?.dispose()
    micProcessorRef.current = null
    micSessionIdRef.current = null
    try {
      processorRef.current?.disconnect()
    } catch {
      /* ignore */
    }
    processorRef.current = null
    stopPlaybackReportTimer()
    playbackReportsEnabledRef.current = false
    pendingPcmStartupRef.current?.abandon()
    pendingPcmStartupRef.current = null
    pcmPlayerRef.current?.dispose()
    pcmPlayerRef.current = null
    try {
      const outputCtx = audioCtxRef.current
      const stateHandler = outputContextStateHandlerRef.current
      if (outputCtx && stateHandler) {
        outputCtx.removeEventListener("statechange", stateHandler)
      }
      outputContextStateHandlerRef.current = null
      if (!audioCtxSharedRef.current) {
        outputCtx?.close()
      }
    } catch {
      /* ignore */
    }
    audioCtxRef.current = null
    audioCtxSharedRef.current = false
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    try {
      wsRef.current?.close()
    } catch {
      /* ignore */
    }
    wsRef.current = null
    analyserRef.current?.disconnect()
    analyserRef.current = null
    liveSound.set(null)
    liveMicLevels.set(null)
    setMicEffective(null)
    setMicProfile(null)
    // A new session must never start silently muted.
    micMutedRef.current = false
    setMicMuted(false)
  }, [cancelReconnect, emitMicDiagnostics, stopMicTelemetry, stopPlaybackReportTimer, liveMicLevels, liveSound])

  const bargeIn = useCallback(async () => {
    const t0 = performance.now()
    answeringRef.current = false
    const player = pcmPlayerRef.current
    const rendered = player ? Math.max(0, Math.round(player.playedSeconds() * 1000)) : undefined
    setPresence("interrupted")
    agentSpeakingRef.current = false
    // Use the per-reply confirmation when available, not elapsed context time.
    const reports = sendPlaybackProgress("barge_in", { interrupted: true })
    const playbackOffsetMs = reports?.at(-1)?.played_ms ?? rendered
    // The player fences scheduled audio on cut. Also fence the client-side
    // reply here: blocked chunks may not have reached the player at all, and
    // frames can arrive before Pipecat acknowledges the interruption.
    const replyId = highestAudioReplyRef.current
    if (strictAudioGenerationRef.current && replyId >= 0) {
      interruptedReplyIdRef.current = Math.max(interruptedReplyIdRef.current ?? -1, replyId)
    }
    stopPlayback()
    abortRef.current?.abort()
    abortRef.current = null
    if (orchestrationRef.current === "pipecat") {
      const ws = wsRef.current
      if (ws && ws.readyState === WebSocket.OPEN) {
        try {
          ws.send(encodePipecatInterrupt({ playbackOffsetMs }))
        } catch {
          /* ignore */
        }
      }
    } else {
      const tid = turnIdRef.current
      if (tid) {
        await cancelVoiceSessionTurn({
          turnId: tid,
          conversationId: optsRef.current.conversationId,
          reason: "barge_in",
        }).catch(() => false)
      }
    }
    const ms = Math.round(performance.now() - t0)
    setLatency((prev) => ({ ...prev, barge_in_cancel_ms: ms }))
    if (activeRef.current) setPresence("listening")
  }, [sendPlaybackProgress, stopPlayback])

  const runSessionTurn = useCallback(
    async (finalText: string, opts?: { speculative?: boolean }) => {
      const text = finalText.trim()
      if (!text) return
      // Avoid stacking a second turn while speculative reasoning is already in flight
      // for the same (or near-same) transcript.
      if (!opts?.speculative && speculativeRef.current) {
        const spec = speculativeRef.current
        if (!speculativeTranscriptDiverged(spec.text, text)) {
          const saved = Math.round(performance.now() - spec.startedAt)
          setLatency((p) => ({ ...p, speculative_saved_ms: saved }))
          speculativeRef.current = null
          return
        }
        // Final diverged — cancel speculative via existing Redis-backed cancel path.
        const restartAt = performance.now()
        abortRef.current?.abort()
        await cancelVoiceSessionTurn({
          turnId: spec.turnId,
          conversationId: optsRef.current.conversationId,
          reason: "speculative_transcript_mismatch",
        }).catch(() => false)
        stopPlayback()
        speculativeRef.current = null
        setLatency((p) => ({
          ...p,
          speculative_restart_ms: Math.round(performance.now() - restartAt),
        }))
      }
      if (!opts?.speculative) {
        optsRef.current.onUserFinal?.(text)
      }
      setPresence("thinking")
      const turnId =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `vt-${Date.now()}`
      turnIdRef.current = turnId
      if (opts?.speculative) {
        speculativeRef.current = { text, turnId, startedAt: performance.now() }
        setLatency((p) => ({
          ...p,
          speculative_start_ms: Math.round(performance.now() - (marksRef.current.first_partial || performance.now())),
        }))
      }
      const abort = new AbortController()
      abortRef.current = abort
      const tReq = performance.now()
      marksRef.current.finalize_to_session = tReq
      const utteranceEnd = marksRef.current.utterance_end
      if (utteranceEnd && !opts?.speculative) {
        setLatency((prev) => ({
          ...prev,
          endpoint_to_finalize_ms: Math.round(tReq - utteranceEnd),
          finalize_to_session_request_ms: 0,
        }))
      }

      let assistantText = ""
      let conversationId = optsRef.current.conversationId || null
      let cancelled = false
      let completionDispatched = false
      let sawTextDelta = false
      const events: VoiceSessionEvent[] = []
      const stage: DuplexLatencyStages = { browser_audio_playback_started: false }
      browserAudioPlaybackStartedRef.current = false

      const dispatchTurnComplete = () => {
        if (completionDispatched) return
        completionDispatched = true
        stage.browser_audio_playback_started = browserAudioPlaybackStartedRef.current
        optsRef.current.onTurnComplete?.({
          userText: text,
          assistantText: assistantText.trim(),
          conversationId,
          turnId,
          cancelled: cancelled || abort.signal.aborted,
          events: [...events],
          latency: stage,
        })
      }

      const result = await streamVoiceSessionTurn({
        text,
        conversationId,
        agentId: optsRef.current.agentId,
        history: optsRef.current.getHistory?.() || [],
        turnId,
        signal: abort.signal,
        onEvent: (event) => {
          events.push(event)
          if (typeof event.conversation_id === "string" && event.conversation_id) {
            conversationId = event.conversation_id
            optsRef.current.onConversationId?.(event.conversation_id)
          }
          if (event.type === "voice.ttft" && typeof event.ms === "number") {
            stage.session_ttft_ms = event.ms
            setLatency((p) => ({ ...p, session_ttft_ms: event.ms as number }))
          }
          if (event.type === "voice.ttfa" && typeof event.ms === "number") {
            stage.session_ttfa_ms = event.ms
            const e2e =
              utteranceEnd != null
                ? Math.round(performance.now() - utteranceEnd)
                : undefined
            stage.e2e_speech_end_to_audio_start_ms = e2e
            setLatency((p) => ({
              ...p,
              session_ttfa_ms: event.ms as number,
              e2e_speech_end_to_audio_start_ms: e2e,
            }))
          }
          if (event.type === "voice.agent_speech.start") {
            agentSpeakingRef.current = true
            setPresence("speaking")
          }
          if (event.type === "voice.audio.delta" && typeof event.audio_base64 === "string") {
            enqueueAudio(
              event.audio_base64,
              typeof event.content_type === "string" ? event.content_type : undefined,
            )
          }
          if (event.type === "voice.turn.cancelled") {
            cancelled = true
            stopPlayback()
          }
          if (event.type === "voice.turn.complete" || event.type === "voice.session.ended") {
            if (typeof event.text === "string") assistantText = event.text
            if (typeof event.transcript === "string" && !assistantText) {
              assistantText = event.transcript
            }
            if (event.cancelled) cancelled = true
          }
          if (event.type === "voice.turn.complete") {
            dispatchTurnComplete()
          }
          if (event.type === "voice.text.delta" && typeof event.delta === "string") {
            sawTextDelta = true
            assistantText += String(event.delta)
            optsRef.current.onAssistantDelta?.(assistantText)
          }
          if (event.type === "voice.audio.delta" && typeof event.text_chunk === "string") {
            if (!sawTextDelta) {
              optsRef.current.onAssistantDelta?.(String(event.text_chunk))
            }
          }
          if (event.type === "voice.error") {
            const billing = Boolean((event as { billing_issue?: boolean }).billing_issue)
            optsRef.current.onError?.(
              String((event as { detail?: string }).detail || "Voice turn failed"),
              billing,
            )
            setPresence(billing ? "error" : "error")
          }
        },
      })

      if (speculativeRef.current?.turnId === turnId) {
        speculativeRef.current = null
      }

      if (!result.ok && !abort.signal.aborted) {
        optsRef.current.onError?.(result.error || "Voice session failed")
        setPresence("error")
      }

      const completeEv = result.events.find((e) => e.type === "voice.turn.complete")
      const finalAssistant =
        assistantText ||
        (typeof completeEv?.text === "string" ? completeEv.text : "") ||
        ""
      if (!completionDispatched) {
        stage.browser_audio_playback_started = browserAudioPlaybackStartedRef.current
        optsRef.current.onTurnComplete?.({
          userText: text,
          assistantText: finalAssistant,
          conversationId,
          turnId,
          // A reply cut off mid-stream is not a finished answer: marked like a cancelled one.
          cancelled: cancelled || abort.signal.aborted || result.truncated === true,
          events: result.events.length ? result.events : events,
          latency: stage,
        })
      }

      agentSpeakingRef.current = false
      turnIdRef.current = null
      abortRef.current = null
      if (activeRef.current && !cancelled) setPresence("listening")
      else if (activeRef.current) setPresence("listening")
    },
    [enqueueAudio, stopPlayback],
  )

  // Keep a brief thinking pause open instead of answering every final STT segment.
  // This is only for the legacy HTTP duplex path; Pipecat owns its own endpointing.
  const pendingFinalRef = useRef<string>("")
  const finalTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const clearPendingFinal = useCallback(() => {
    if (finalTimerRef.current) clearTimeout(finalTimerRef.current)
    finalTimerRef.current = null
    pendingFinalRef.current = ""
  }, [])
  const scheduleFinal = useCallback((segment: string) => {
    if (!segment.trim()) return
    if (finalTimerRef.current) clearTimeout(finalTimerRef.current)
    const previous = pendingFinalRef.current.trim()
    const next = segment.trim()
    // Deepgram may repeat the accumulated transcript; avoid duplication.
    // Some STT providers emit repeated finals, others emit only the new
    // segment. Preserve both cases without duplicating previously heard words.
    const previousNorm = normalizeTranscript(previous)
    const nextNorm = normalizeTranscript(next)
    pendingFinalRef.current = !previous ? next
      : nextNorm === previousNorm || previousNorm.endsWith(nextNorm) ? previous
      : nextNorm.startsWith(previousNorm) ? next
      : previous + " " + next
    const capturedEpoch = startupEpochRef.current
    const text = pendingFinalRef.current
    // Longer pause after conjunctions or incomplete clauses; shorter at sentence end.
    const delay = legacyEndpointDelayMs(text)
    finalTimerRef.current = setTimeout(() => {
      finalTimerRef.current = null
      if (capturedEpoch !== startupEpochRef.current || !sessionWantedRef.current) return
      const ready = pendingFinalRef.current.trim()
      pendingFinalRef.current = ""
      if (!ready) return
      lastUserFinalRef.current = ready
      marksRef.current.first_partial = 0
      setProvisionalTranscript("")
      void runSessionTurn(ready)
    }, delay)
  }, [runSessionTurn])

  const handleDeepgramMessage = useCallback(
    async (raw: MessageEvent) => {
      let data: Record<string, unknown>
      try {
        data = JSON.parse(String(raw.data)) as Record<string, unknown>
      } catch {
        return
      }
      const type = String(data.type || "")
      // Deepgram Results — alternatives expose transcript + confidence; some models
      // also emit stability on interim Results (used for speculative reasoning).
      const channel = data.channel as
        | {
            alternatives?: Array<{
              transcript?: string
              confidence?: number
              stability?: number
            }>
          }
        | undefined
      const alt = channel?.alternatives?.[0]
      const transcript = String(alt?.transcript || "").trim()
      const confidence = Number(alt?.confidence ?? data.confidence ?? 0)
      const stability = Number(data.stability ?? alt?.stability ?? 0)
      const isFinal = Boolean(data.is_final || data.speech_final)
      // Ignore a repeated final transcript already submitted to the model.
      // Duplicate STT finals otherwise trigger two answers over each other.
      if (isFinal && transcript && normalizeTranscript(transcript) === normalizeTranscript(lastUserFinalRef.current)) {
        return
      }

      if (type === "SpeechStarted" || type === "speech_started") {
        if (finalTimerRef.current) { clearTimeout(finalTimerRef.current); finalTimerRef.current = null }
        // Acoustic activity alone may be speaker echo, a breath, or a backchannel.
        // Keep the assistant's floor until the transcript supplies speech evidence.
        marksRef.current.speech_started = performance.now()
        if (!agentSpeakingRef.current) setPresence("listening")
      }

      // Require meaningful recognized speech before cutting playback. This
      // prevents a one-word backchannel or echo transient from ending a reply.
      // Explicit manual interruption remains immediate through bargeIn().
      const interruptionWords = transcript.split(/\\s+/).filter(Boolean)
      if (agentSpeakingRef.current && legacyInterruptionIntent(transcript, confidence)) {
        await bargeIn()
      }

      if (transcript) {
        if (!marksRef.current.first_partial) {
          marksRef.current.first_partial = performance.now()
          const micOpen = marksRef.current.mic_open
          if (micOpen) {
            setLatency((p) => ({
              ...p,
              mic_open_to_first_partial_ms: Math.round(marksRef.current.first_partial! - micOpen),
            }))
          }
        }
        setProvisionalTranscript(transcript)
      }

      // Phase 2 — speculative reasoning on high-confidence interim STT before final.
      if (
        transcript &&
        !isFinal &&
        !agentSpeakingRef.current &&
        !speculativeRef.current &&
        !abortRef.current
      ) {
        const words = transcript.split(/\s+/).filter(Boolean)
        const highConfidence = confidence >= 0.85 || stability >= 0.9
        if (highConfidence && words.length >= 5) {
          void runSessionTurn(transcript, { speculative: true })
        }
      }

      if (type === "UtteranceEnd" || type === "utterance_end" || (isFinal && transcript)) {
        marksRef.current.utterance_end = performance.now()
        if (marksRef.current.first_partial) {
          setLatency((p) => ({
            ...p,
            partial_to_utterance_end_ms: Math.round(
              marksRef.current.utterance_end! - marksRef.current.first_partial!,
            ),
          }))
        }
        setPresence("understanding")
      }

      const eventPayload: Record<string, unknown> = {
        type:
          type === "UtteranceEnd" || type === "utterance_end"
            ? "utterance_end"
            : type === "SpeechStarted" || type === "speech_started"
              ? "speech_started"
              : "transcript",
        transcript,
        is_final: isFinal,
        speech_final: Boolean(data.speech_final),
        confidence,
        stability,
      }

      const tt = await postTurnTakingEvent({
        sensitivity: optsRef.current.sensitivity || "normal",
        event: eventPayload,
        state: turnStateRef.current,
      })
      if (!tt) {
        if (isFinal && transcript) {
          marksRef.current.first_partial = 0
          setProvisionalTranscript("")
          await runSessionTurn(transcript)
        }
        return
      }
      turnStateRef.current = tt.state
      const finalized = tt.finalized_transcript || (isFinal ? transcript : "")
      if (finalized) {
        marksRef.current.first_partial = 0
        setProvisionalTranscript("")
        await runSessionTurn(finalized)
      }
    },
    [bargeIn, runSessionTurn],
  )

  const startPipecat = useCallback(async (startupEpoch = startupEpochRef.current) => {
    const isCurrentStartup = () => startupEpoch === startupEpochRef.current && sessionWantedRef.current
    // getVoiceStatus() already can't throw (internally caught). buildPipecatVoiceWsUrl()
    // returns `{ error }` for the expected auth/org gaps, but getSelectedOrgFromStorage()
    // reading corrupted localStorage — or anything else unforeseen — is still a bare
    // `await` with no catch of its own. Belt-and-suspenders: the outer try below (which
    // already wraps the mic/WS setup) now wraps this too, so no path through
    // startPipecat() can throw silently past `void start()`'s caller.
    const status = await getVoiceStatus(true)
    if (!isCurrentStartup()) return
    voiceStatusRef.current = status
    setVoiceStatus(status)
    phase1FlagsRef.current = voiceMicPhase1FlagsFromStatus(status)
    phase2FlagsRef.current = voiceMicPhase2FlagsFromStatus(status)
    // Either can change while the microphone is being allowed: this is what the session is opened with.
    const agentId = optsRef.current.agentId || null
    const joinedChat = Boolean(optsRef.current.conversationId)
    const built = await buildPipecatVoiceWsUrl({
      status,
      agentId: optsRef.current.agentId,
      conversationId: optsRef.current.conversationId,
      opening: reconnectAttemptRef.current === 0,
    })
    if (!isCurrentStartup()) return
    if ("error" in built) {
      setPresence("error")
      optsRef.current.onError?.(built.error)
      return
    }

    let startupPlayer: ReturnType<typeof ownVoiceStartupResource<VoicePcmPlayer>> | undefined
    try {
      const AC =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      if (!AC) throw new Error("AudioContext unavailable")

      // Reuse the output context that was unlocked synchronously from the user's
      // Talk gesture in start(). The old path created a second AudioContext only
      // after status/auth awaits; on Safari/iOS that second context can remain
      // suspended even though microphone capture and the websocket are healthy.
      const sharedOutput = getSharedPlaybackContext()
      const ctx = sharedOutput ?? new AC()
      audioCtxSharedRef.current = Boolean(sharedOutput && ctx === sharedOutput)
      audioCtxRef.current = ctx
      outputFailureNotifiedRef.current = false
      const ownsOutput = () => isCurrentStartup() && audioCtxRef.current === ctx
      const onOutputStateChange = () => {
        if (!ownsOutput()) return
        if (ctx.state === "running") {
          // iOS hands output back after an interruption (mic start, call, route
          // change) without a tap; recover on our own instead of waiting for one.
          if (playbackBlockedRef.current) void resumeBlockedPlaybackRef.current?.()
          return
        }
        // Try to resume before asking for a tap: an "interrupted" context usually
        // resumes by itself, and only a real autoplay gate needs Enable sound.
        void ensureAudioOutputRunning(ctx).then((running) => {
          if (running || !ownsOutput()) return
          playbackBlockedRef.current = true
          setPlaybackBlocked(true)
        })
      }
      outputContextStateHandlerRef.current = onOutputStateChange
      ctx.addEventListener("statechange", onOutputStateChange)
      await ensureAudioOutputRunning(ctx)
      if (!ownsOutput()) return
      pcmDecoderRef.current.reset()
      pcmPlayerRef.current?.dispose()
      pcmPlayerRef.current = null
      // The worklet module loads while the mic permission prompt is up.
      continuityLastSentRef.current = -Infinity
      // Acceptance capture is injected only by the non-production harness.
      // No audio recording, telemetry upload or session behavior is activated
      // unless a test explicitly supplies the factory.
      acousticAcceptancePlayerOptionsRef.current = optsRef.current.acousticAcceptanceFactory?.(ctx) ?? {}
      // Start the independent mic module during permission, rather than paying
      // its load after the socket opens.
      void loadVoiceWorklet(ctx, MIC_WORKLET_MODULE)
      startupPlayer = ownVoiceStartupResource(createVoicePcmPlayer(ctx, {
        ...acousticAcceptancePlayerOptionsRef.current,
        onActiveChange: (active) => {
          if (!ownsOutput()) return
          handlePcmActiveChange(active)
        },
        onStarted: (at) => {
          if (!ownsOutput() || pcmPlayerRef.current?.kind !== "worklet") return
          handleConfirmedPcmStart(ctx, at)
        },
      }), (player) => player.dispose())
      pendingPcmStartupRef.current?.abandon()
      pendingPcmStartupRef.current = startupPlayer

      const microphone = await setupVoiceMicrophone(ownsOutput)
      if (!microphone) return
      const { stream, tuning, prerollEnabled } = microphone
      if (!ownsOutput()) {
        stream.getTracks().forEach((track) => track.stop())
        if (streamRef.current === stream) streamRef.current = null
        return
      }
      // Opening the mic is what interrupts output on iOS. Resume after it, and
      // only then decide whether the person has to tap Enable sound.
      if (!(await ensureAudioOutputRunning(ctx)) && ownsOutput()) {
        playbackBlockedRef.current = true
        setPlaybackBlocked(true)
      }
      const player = await startupPlayer.claim(ownsOutput)
      if (!player || !ownsOutput()) {
        // Torn down while we waited: release what this attempt acquired.
        player?.dispose()
        // This attempt's mic is ours to stop even if a newer start already
        // replaced streamRef; only clear the ref when it still points here.
        stream.getTracks().forEach((t) => t.stop())
        if (streamRef.current === stream) streamRef.current = null
        return
      }
      pcmPlayerRef.current = player
      // Re-apply a mute the user set before a reconnect dropped the old track.
      if (pendingMuteRestoreRef.current) {
        pendingMuteRestoreRef.current = false
        applyMicMuted(true)
      }
      analyserRef.current = createVoiceAnalyser()
      analyserRef.current.connectStream(stream)
      startRaf()
      startMicTelemetry()

      wsUrlRef.current = built.url
      const ws = new WebSocket(built.url)
      readyForAgentRef.current = undefined
      answeringRef.current = false
      wsRef.current = ws
      // Per-attempt state. `intentionalCloseRef` must be cleared here: a previous
      // teardown (including the one a reconnect performs) leaves it set, which would
      // make the next genuine fault look deliberate and be silently ignored.
      intentionalCloseRef.current = false
      failureHandledRef.current = false
      socketOpenedRef.current = false
      assistantTextRef.current = ""
      assistantAnswerTextRef.current = ""
      speechMutedRef.current = false
      asideRef.current = null
      noticesShownRef.current = new Set()
      lastUserFinalRef.current = ""
      // Reply ids restart with every server session.
      interruptedReplyIdRef.current = null
      strictAudioGenerationRef.current = false
      audioGenerationNegotiationRef.current = createAudioGenerationNegotiation()
      highestAudioReplyRef.current = -1
      generationFaultRef.current = false
      overlapDuckRef.current = createOverlapDuckState()
      playbackTrackerRef.current = createPlaybackProgressTracker()
      playbackReportsEnabledRef.current = false
      stopPlaybackReportTimer()
      dropAudioUntilRef.current = 0

      ws.onopen = () => {
        if (wsRef.current !== ws || !isCurrentStartup()) {
          ws.close()
          return
        }
        activeRef.current = true
        socketOpenedRef.current = true
        // A clean open retires the retry ladder, so a later unrelated blip gets its
        // own full budget instead of inheriting a spent one.
        reconnectAttemptRef.current = 0
        // A live socket also retires the previous attempt's explanation; keeping
        // it would let a stale reason surface after an unrelated later failure.
        lastServerErrorRef.current = null
        setLastServerError(null)
        lastServerErrorBillingRef.current = false
        setIsActive(true)
        setPresence("listening")
      }

      ws.onmessage = (ev) => {
        // Ignore delayed frames from a socket replaced during recovery.
        if (wsRef.current !== ws || !isCurrentStartup()) return
        let msg: Record<string, unknown>
        try {
          msg = JSON.parse(String(ev.data)) as Record<string, unknown>
        } catch {
          return
        }
        if (msg.type === "session.ready" && !voiceSessionInEnvironment(msg, built.environment)) {
          // An older server would answer from Production. End it rather than let it.
          msg = { type: "error", error_class: "forbidden", error: "Voice can't use Staging right now, so it's off. You can still type here." }
          ws.close(1000)
        }
        const kind = String(msg.type || "")
        const acousticSink = acousticAcceptancePlayerOptionsRef.current.onAcousticTiming
        if (acousticSink) {
          const stage = ACOUSTIC_SERVER_STAGES[kind as keyof typeof ACOUSTIC_SERVER_STAGES]
          if (stage) {
            try {
              acousticSink({
                event: stage, monotonic_ms: performance.now(), audio_context_s: ctx.currentTime,
                ...(typeof msg.reply_id === "number" ? { reply_id: msg.reply_id } : {}),
              })
            } catch { /* acoustic instrumentation never blocks live voice */ }
          }
        }
        if (kind === "session.ready") {
          const mode = audioGenerationNegotiationRef.current.ready(msg.strict_audio_generation)
          if (mode === "fault") {
            generationFaultRef.current = true
            stopPcmPlayback()
            return
          }
          strictAudioGenerationRef.current = mode === "strict"
          const cid = typeof msg.conversation_id === "string" ? msg.conversation_id : null
          if (!joinedChat && cid && optsRef.current.conversationId && cid !== optsRef.current.conversationId) {
            // They typed the first message of a new chat while Voice was connecting. Join that chat instead of starting another.
            reopenRef.current()
            return
          }
          if (cid) optsRef.current.onConversationId?.(cid)
          readyForAgentRef.current = agentId
          playbackReportsEnabledRef.current = msg.playback_grounded_history_v1 === true
          stopPlaybackReportTimer()
          if (playbackReportsEnabledRef.current) {
            const interval =
              typeof msg.playback_report_interval_ms === "number" && msg.playback_report_interval_ms >= 100
                ? msg.playback_report_interval_ms
                : PLAYBACK_PROGRESS_INTERVAL_MS
            playbackReportTimerRef.current = setInterval(() => {
              if (pcmPlayerRef.current?.isActive() && playbackTrackerRef.current.hasOpenReplies()) {
                sendPlaybackProgress("periodic")
              }
            }, interval)
          }
          return
        }
        if (kind === "error") {
          const err = serverErrorMessage(msg)
          const billing = String(msg.error_class || "") === "billing"
          answeringRef.current = false
          // A refusal (bad token, no seat, voice off) is settled: the close that
          // follows must not be retried, or the user waits out the whole ladder
          // before seeing an answer that will not change.
          if (isTerminalServerErrorClass(msg.error_class)) {
            sessionWantedRef.current = false
            cancelReconnect()
            // The session is over, so release the microphone and audio now. The
            // close that follows is ignored as "session ended", so nothing else
            // would, and the mic would stay open after Core refused the session.
            activeRef.current = false
            setIsActive(false)
            stopPlaybackRef.current()
            teardownMicRef.current?.()
          } else {
            // Retryable, so a close is coming and the ladder will run. Keep the
            // reason so the final toast repeats it rather than degrading to
            // "Voice connection interrupted".
            lastServerErrorRef.current = err
            setLastServerError(err)
            lastServerErrorBillingRef.current = billing
          }
          optsRef.current.onError?.(err, billing)
          setPresence("error")
          return
        }
        if (kind === "transcript") {
          const text = String(msg.text || "").trim()
          if (!text) return
          const disposition = transcriptDisposition(msg)
          if (disposition === "aside") {
            // Answered as its own short exchange; the running reply keeps its
            // place on screen and finishes after it.
            asideRef.current = { userText: text, text: "" }
            return
          }
          if (disposition === "backchannel") {
            // The server dropped it ("yeah" over the reply, an echo, "you
            // there?" while thinking): not a new user turn. Keep the reply on
            // screen and its audio playing, and add no user message.
            optsRef.current.onBackchannel?.(text, String(msg.turn_taking || "backchannel"))
            return
          }
          setProvisionalTranscript(text)
          if (disposition === "final") {
            dropAudioUntilRef.current = 0
            asideRef.current = null
            lastUserFinalRef.current = text
            answeringRef.current = true
            browserAudioPlaybackStartedRef.current = false
            audioFallbackTriggeredRef.current = false
            setLatency((prev) => ({ ...prev, browser_audio_playback_started: false }))
            optsRef.current.onUserFinal?.(text)
            setProvisionalTranscript("")
            setPresence("thinking")
            clearAudioReplyWatchdog()
            audioFramesReceivedRef.current = 0
            firstAudioReceivedAtRef.current = null
            audibleAudioFramesRef.current = 0
            maxPcmPeakRef.current = 0
            assistantTextRef.current = ""
            assistantAnswerTextRef.current = ""
            speechMutedRef.current = false
            turnIdRef.current = null
            pipecatTurnCompletionDispatchedRef.current = false
          } else if (agentSpeakingRef.current) {
            void bargeIn()
          }
          return
        }
        if (kind === "assistant_text") {
          const delta = String(msg.delta || "")
          if (!delta) return
          if (isAsideMessage(msg)) return appendAsideText(delta)
          const firstAssistantText = assistantTextRef.current.length === 0
          assistantTextRef.current += delta
          if (assistantTextKind(msg) === "answer") assistantAnswerTextRef.current += delta
          // Armed even inside the post-interrupt drop window: if that window
          // swallows the start of the next reply, the HTTP fallback still
          // speaks it. The interrupted reply's watchdog was cleared already.
          if (firstAssistantText && audibleAudioFramesRef.current === 0) {
            armAudioReplyWatchdog()
          }
          // While an aside is answering, the live preview shows the aside.
          if (!asideRef.current) optsRef.current.onAssistantDelta?.(assistantTextRef.current)
          return
        }
        if (kind === "assistant_turn.complete" && isAsideMessage(msg)) {
          const aside = asideRef.current
          asideRef.current = null
          const asideUser = (aside?.userText || String(msg.user_text || "")).trim()
          const asideText = (aside?.text || String(msg.text || "")).trim()
          if (asideUser && asideText) {
            const asideConversationId =
              typeof msg.conversation_id === "string" && msg.conversation_id.trim()
                ? msg.conversation_id.trim()
                : optsRef.current.conversationId || null
            optsRef.current.onTurnComplete?.({
              userText: asideUser,
              assistantText: asideText,
              assistantAnswerText: asideText,
              conversationId: asideConversationId,
              turnId: String(msg.turn_id || "").trim() || null,
              cancelled: msg.cancelled === true,
              events: [],
              latency: {
                browser_audio_playback_started: browserAudioPlaybackStartedRef.current,
                duplex_transport_owned: true,
              },
            })
          }
          // Back to the running reply, which finishes after the aside.
          if (assistantTextRef.current) optsRef.current.onAssistantDelta?.(assistantTextRef.current)
          return
        }
        if (kind === "assistant_turn.ended") {
          // That question is over without an answer: an echo, a cut-off, or half a request that waits for the rest.
          const over = pairAnswer({ asked: String(msg.user_text || ""), last: lastUserFinalRef.current, streamed: "", full: "", shown: false })
          if (over?.earlier) return // The one they asked since is still to be answered.
          answeringRef.current = false
          return
        }
        if (kind === "assistant_turn.complete") {
          const fallbackText = String(msg.text || "").trim()
          const pair = pairAnswer({
            asked: String(msg.user_text || ""),
            last: lastUserFinalRef.current,
            streamed: assistantTextRef.current.trim(),
            full: fallbackText,
            shown: pipecatTurnCompletionDispatchedRef.current,
          })
          if (!pair) return
          answeringRef.current = pair.earlier
          const turnId = String(msg.turn_id || "").trim() || null
          const completedConversationId =
            typeof msg.conversation_id === "string" && msg.conversation_id.trim()
              ? msg.conversation_id.trim()
              : optsRef.current.conversationId || null
          if (completedConversationId && completedConversationId !== optsRef.current.conversationId) {
            optsRef.current.conversationId = completedConversationId
            optsRef.current.onConversationId?.(completedConversationId)
          }
          turnIdRef.current = turnId
          pipecatTurnCompletionDispatchedRef.current = !pair.earlier
          const answerText = pair.earlier ? pair.answer : assistantAnswerTextRef.current.trim() || fallbackText
          if (pair.earlier) assistantTextRef.current = assistantAnswerTextRef.current = ""
          optsRef.current.onTurnComplete?.({
            userText: pair.said,
            assistantText: pair.answer,
            assistantAnswerText: answerText,
            ...(pair.earlier ? { next: lastUserFinalRef.current } : {}),
            conversationId: completedConversationId,
            turnId,
            cancelled: false,
            events: [],
            latency: {
              browser_audio_playback_started: browserAudioPlaybackStartedRef.current,
              duplex_transport_owned: true,
            },
          })
          return
        }
        if (kind === "assistant_notice") {
          const text = String(msg.text || "").trim()
          if (!text) return
          const replyId = typeof msg.reply_id === "number" ? msg.reply_id : null
          const noticeKind = String(msg.kind || "notice")
          const key = `${noticeKind}:${replyId ?? ""}`
          if (noticesShownRef.current.has(key)) return
          noticesShownRef.current.add(key)
          optsRef.current.onAssistantNotice?.({ kind: noticeKind, text, replyId })
          return
        }
        if (kind === "speech.duck" || kind === "speech.unduck") {
          // Overlap ducking: lower the reply while the server decides whether
          // the person is interrupting; restore it when they were not. A real
          // interruption arrives as speech.interrupted and cuts instead.
          if (kind === "speech.duck") {
            if (typeof msg.reply_id === "number" && isInterruptedReplyAudio(msg.reply_id)) return
            if (overlapDuckRef.current.duck(msg.reply_id)) pcmPlayerRef.current?.setDuck(true)
          } else if (overlapDuckRef.current.unduck(msg.reply_id)) {
            // The server has released its hold, but a provisional local
            // microphone hold may still be active. Restore only when both
            // independent duck sources have cleared.
            if (!localDuckActiveRef.current) pcmPlayerRef.current?.setDuck(false)
          }
          return
        }
        if (kind === "speech.interrupted") {
          const relevance = classifyVoiceInterruption(
            strictAudioGenerationRef.current, msg.reply_id, highestAudioReplyRef.current,
          )
          // A delayed control applies to neither the new audio nor its transcript.
          if (relevance === "stale") return
          if (relevance === "invalid") {
            generationFaultRef.current = true
            stopPcmPlayback()
            return
          }
        }
        if (kind === "speech.interrupted" && speechInterruptionKind(msg) === "speech_stop") {
          // "Stop talking, keep working": silence this reply and drop the rest
          // of its audio by reply id, but keep its text. It keeps streaming
          // and is saved in full, so nothing is reset or trimmed here, and no
          // playback report is sent (there is no cut to ground history on).
          clearAudioReplyWatchdog()
          speechMutedRef.current = true
          const replyId = typeof msg.reply_id === "number" ? msg.reply_id : null
          if (replyId !== null) {
            interruptedReplyIdRef.current = Math.max(interruptedReplyIdRef.current ?? -1, replyId)
          } else {
            dropAudioUntilRef.current = performance.now() + INTERRUPTED_AUDIO_DROP_MS
          }
          stopPcmPlayback()
          endOverlapDuck()
          agentSpeakingRef.current = false
          const workContinues = msg.work_continues === true
          if (activeRef.current) setPresence(workContinues ? "thinking" : "listening")
          optsRef.current.onSpeechStopped?.({ replyId, workContinues })
          return
        }
        if (kind === "speech.interrupted") {
          answeringRef.current = false
          // The server only sends this for a real barge-in. Drop the audio
          // already queued here (up to the jitter lead) so the bot stops the
          // moment the user cuts in, not after the buffer drains.
          // The cancelled reply must not come back: no fallback replay of its
          // full text, and no late frames of it.
          clearAudioReplyWatchdog()
          // Played position at the cut, before the flush resets it.
          sendPlaybackProgress("interrupted", { interrupted: true, replyId: msg.reply_id })
          if (typeof msg.reply_id === "number") {
            interruptedReplyIdRef.current = Math.max(interruptedReplyIdRef.current ?? -1, msg.reply_id)
          } else {
            dropAudioUntilRef.current = performance.now() + INTERRUPTED_AUDIO_DROP_MS
          }
          if (strictAudioGenerationRef.current || agentSpeakingRef.current || pcmPlayerRef.current?.isActive()) {
            stopPcmPlayback()
            agentSpeakingRef.current = false
            if (activeRef.current) setPresence("listening")
          }
          // The flush already restored the gain; this covers an idle player.
          endOverlapDuck()
          // Phase 5: reconcile the visible/stored assistant text down to the
          // portion that was actually spoken aloud. Without this the drafted
          // tail the user never heard is replayed as history next turn.
          if (msg.reconcile_played_audio !== true) return
          const reconciled = String(msg.reconciled_text ?? "")
          const reconciledAnswer =
            typeof msg.reconciled_answer_text === "string" ? msg.reconciled_answer_text : undefined
          if (reconciledAnswer !== undefined) assistantAnswerTextRef.current = reconciledAnswer
          if (reconciled.length >= assistantTextRef.current.length) return
          assistantTextRef.current = reconciled
          optsRef.current.onAssistantDelta?.(reconciled)
          optsRef.current.onSpeechInterrupted?.({
            reconciledText: reconciled,
            reconciledAnswerText: reconciledAnswer,
            draftChars: Number(msg.draft_chars) || 0,
            droppedChars: Number(msg.dropped_chars) || 0,
            playbackOffsetMs:
              typeof msg.playback_offset_ms === "number" ? msg.playback_offset_ms : null,
          })
          return
        }
        if (kind === "audio" && typeof msg.pcm16_b64 === "string") {
          if (!audioGenerationNegotiationRef.current.acceptsAudio()) return
          // HTTP TTS owns this turn after the no-audio watchdog fires. A late
          // provider frame must not create overlapping speech.
          if (audioFallbackTriggeredRef.current) return
          if (isInterruptedReplyAudio(msg.reply_id)) return
          const pcmRate = normalizeVoicePcmRate(msg.sample_rate)
          if (pcmRate === null) return
          const replyId = typeof msg.reply_id === "number" && Number.isSafeInteger(msg.reply_id) && msg.reply_id >= 0 ? msg.reply_id : undefined
          if (strictAudioGenerationRef.current) {
            if (generationFaultRef.current || replyId === undefined || replyId < highestAudioReplyRef.current) return
            if (replyId > highestAudioReplyRef.current) {
              if (highestAudioReplyRef.current >= 0) stopPcmPlayback()
              highestAudioReplyRef.current = replyId
            }
          }
          // A newer reply never plays ducked.
          if (overlapDuckRef.current.audio(msg.reply_id)) {
            // A newer reply releases the server's previous duck, but must
            // not override an active local microphone hold.
            if (!localDuckActiveRef.current) pcmPlayerRef.current?.setDuck(false)
          }
          const pcm = pcmDecoderRef.current.decode(msg.pcm16_b64)
          if (pcm.length > 0) {
            if (firstAudioReceivedAtRef.current == null) {
              firstAudioReceivedAtRef.current = performance.now()
            }
            audioFramesReceivedRef.current += 1
            const energy = inspectPcm16Energy(pcm)
            maxPcmPeakRef.current = Math.max(maxPcmPeakRef.current, energy.peak)
            if (energy.audible) {
              audibleAudioFramesRef.current += 1
              clearAudioReplyWatchdog()
            }
            playbackTrackerRef.current.noteReceived(
              msg.reply_id,
              pcm.length,
              pcmRate,
            )
          }
          enqueuePcm(pcm, pcmRate, strictAudioGenerationRef.current ? replyId : undefined)
        }
      }

      // error and close share one handler because which of them fires is not a
      // reliable signal (Node's ws and browsers disagree on unclean teardown), and
      // both can fire for a single failure. Intent decides, and this runs once.
      ws.onerror = () => {
        if (wsRef.current !== ws || !isCurrentStartup()) return
        handlePipecatSocketFailure({ event: "error" })
      }
      ws.onclose = (ev) => {
        // An obsolete socket must never retry or complete a newer session.
        if (wsRef.current !== ws || !isCurrentStartup()) return
        const wasIntentional = intentionalCloseRef.current
        // The close code is the fact that separates the remaining candidate
        // causes, and it exists nowhere else, so hand it to the diagnostic.
        handlePipecatSocketFailure({
          event: "close",
          code: ev.code,
          reason: ev.reason,
          wasClean: ev.wasClean,
        })
        // A completed turn is still worth reporting when the user hung up; on a
        // failure being retried it would end the turn mid-reconnect.
        if (
          !pipecatTurnCompletionDispatchedRef.current &&
          (wasIntentional || reconnectTimerRef.current == null) &&
          (lastUserFinalRef.current || assistantTextRef.current)
        ) {
          optsRef.current.onTurnComplete?.({
            userText: lastUserFinalRef.current,
            assistantText: assistantTextRef.current.trim(),
            assistantAnswerText: assistantAnswerTextRef.current.trim(),
            conversationId: optsRef.current.conversationId || null,
            turnId: null,
            cancelled: false,
            events: [],
            latency: {
              browser_audio_playback_started: browserAudioPlaybackStartedRef.current,
            },
          })
        }
      }

      const ownsMicSocket = () => ownsOutput() && wsRef.current === ws
      const mic = await createVoiceMicCapture({
        ctx,
        stream,
        tuning,
        prerollEnabled,
        silentTapV2: phase2FlagsRef.current.silentTapV2,
        onPcm: (pcm) => {
          if (!ownsMicSocket() || micMutedRef.current || ws.readyState !== WebSocket.OPEN) return
          try {
            ws.send(encodePipecatAudioMessage(pcm, 16000, 1))
          } catch {
            /* ignore */
          }
        },
        onLevels: (snapshot) => {
          if (!ownsMicSocket()) return
          liveMicLevels.set(snapshot)
          if (phase2FlagsRef.current.echoTestMode && agentSpeakingRef.current) {
            echoLeakRef.current.observe(snapshot.rms)
          }
        },
        // Pipecat owns acoustic interruption classification server-side.
        // Do not let raw browser energy stop playback before Flux +
        // BackchannelAwareUserTurnStartStrategy can distinguish "mm-hm" from
        // a genuine interruption. Manual UI bargeIn() remains available.
        agentSpeaking: () => agentSpeakingRef.current,
      })
      if (!ownsMicSocket()) {
        mic.dispose()
        stream.getTracks().forEach((t) => t.stop())
        if (streamRef.current === stream) streamRef.current = null
        return
      }
      micProcessorRef.current = mic
      processorRef.current = mic.processor
    } catch (err) {
      if (!isCurrentStartup()) return
      // A throw here is a local setup failure (mic permission, AudioContext), not a
      // transport fault, so it is reported directly and never retried.
      sessionWantedRef.current = false
      teardownMic()
      activeRef.current = false
      setIsActive(false)
      setPresence("error")
      const reason = err instanceof Error ? err.message : microphoneErrorMessage(err)
      setLastServerError(reason)
      optsRef.current.onError?.(reason)
    } finally {
      startupPlayer?.abandon()
      if (pendingPcmStartupRef.current === startupPlayer) pendingPcmStartupRef.current = null
    }
  }, [applyMicMuted, armAudioReplyWatchdog, bargeIn, cancelReconnect, clearAudioReplyWatchdog, enqueuePcm, handleConfirmedPcmStart, handlePcmActiveChange, handlePipecatSocketFailure, sendPlaybackProgress, setupVoiceMicrophone, startMicTelemetry, stopPcmPlayback, stopPlaybackReportTimer, teardownMic, liveMicLevels])

  // Assigned after definition so handlePipecatSocketFailure can re-enter these
  // without a circular useCallback dependency.
  startPipecatRef.current = startPipecat
  teardownMicRef.current = teardownMic

  const start = useCallback(async () => {
    if (activeRef.current || startingRef.current) return
    if (options.enabled === false) return
    startingRef.current = true
    const startupEpoch = ++startupEpochRef.current
    // Outer guard for the whole function: toggle() invokes this as `void start()`,
    // so any uncaught throw anywhere below — a slow/erroring getVoiceStatus,
    // mintDeepgramLiveTokenDetailed, buildPipecatVoiceWsUrl, or unlockVoicePlayback —
    // used to vanish completely: no presence change, no onError, no console trace a
    // typical user would notice. The orb just sat there looking normal, connected to
    // nothing. This is the single top-level safety net; the inner try below (mic +
    // WebSocket setup) still owns its own specific error messaging and is unchanged.
    try {
      // The user has asked for a session. Set before any await so a connect that
      // fails before the socket opens is still recognised as wanted, and retried,
      // rather than read as an orphaned failure and dropped in silence.
      sessionWantedRef.current = true
      reconnectAttemptRef.current = 0
      pendingMuteRestoreRef.current = false
      await unlockVoicePlayback()
      if (startupEpoch !== startupEpochRef.current || !sessionWantedRef.current) return
      marksRef.current = { mic_open: performance.now() }
      turnStateRef.current = null
      micSessionIdRef.current =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `mic-${Date.now()}`

      const status = options.forceHttpDuplex
        ? null
        : await getVoiceStatusToStart(() => startupEpoch === startupEpochRef.current && sessionWantedRef.current)
      if (startupEpoch !== startupEpochRef.current || !sessionWantedRef.current) return
      voiceStatusRef.current = status
      setVoiceStatus(status)
      phase1FlagsRef.current = voiceMicPhase1FlagsFromStatus(status)
      phase2FlagsRef.current = voiceMicPhase2FlagsFromStatus(status)
      const usePipecat = !options.forceHttpDuplex && shouldUsePipecatVoice(status)
      orchestrationRef.current = usePipecat ? "pipecat" : "http"
      setOrchestration(orchestrationRef.current)

      if (usePipecat) {
        await startPipecat(startupEpoch)
        return
      }

      const tokenResult = await mintDeepgramLiveTokenDetailed()
      if (startupEpoch !== startupEpochRef.current || !sessionWantedRef.current) return
      if (!tokenResult.ok) {
        setPresence("error")
        optsRef.current.onError?.(tokenResult.detail)
        return
      }
      const creds = tokenResult.creds

      try {
        const AC =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
        if (!AC) throw new Error("AudioContext unavailable")
        const sharedOutput = getSharedPlaybackContext()
        const ctx = sharedOutput ?? new AC()
        audioCtxSharedRef.current = Boolean(sharedOutput && ctx === sharedOutput)
        audioCtxRef.current = ctx
        await ensureAudioOutputRunning(ctx)
        if (startupEpoch !== startupEpochRef.current || !sessionWantedRef.current) return

        const ownsOutput = () => startupEpoch === startupEpochRef.current && sessionWantedRef.current && audioCtxRef.current === ctx
        const microphone = await setupVoiceMicrophone(ownsOutput)
        if (!microphone) return
        const { stream, tuning, prerollEnabled } = microphone
        if (!ownsOutput()) {
          stream.getTracks().forEach((track) => track.stop())
          if (streamRef.current === stream) streamRef.current = null
          return
        }
        if (!(await ensureAudioOutputRunning(ctx)) && ownsOutput()) {
          playbackBlockedRef.current = true
          setPlaybackBlocked(true)
        }
        if (!ownsOutput()) return
        analyserRef.current = createVoiceAnalyser()
        analyserRef.current.connectStream(stream)
        startRaf()
        startMicTelemetry()

        // Temporary JWT from /v1/auth/grant uses bearer subprotocol (not Token master key).
        const ws = new WebSocket(creds.ws_url, ["bearer", creds.access_token])
        ws.binaryType = "arraybuffer"
        wsRef.current = ws

        ws.onopen = () => {
          if (startupEpoch !== startupEpochRef.current || !sessionWantedRef.current) {
            ws.close()
            return
          }
          activeRef.current = true
          setIsActive(true)
          setPresence("listening")
        }
        ws.onmessage = (ev) => {
          // handleDeepgramMessage now degrades gracefully on its own internal
          // failures (postTurnTakingEvent is hardened not to throw), but this
          // .catch is a second, cheaper-than-nothing safety net: anything still
          // unforeseen surfaces as a real error instead of a dropped turn.
          handleDeepgramMessage(ev).catch((err) => {
            optsRef.current.onError?.(
              err instanceof Error ? err.message : "Voice turn failed unexpectedly",
            )
          })
        }
        ws.onerror = () => {
          // Same intent guard as the Pipecat path: closing this socket while it is
          // still CONNECTING raises `error`, and a hangup the user asked for must
          // not be reported as a fault.
          //
          // No reconnect ladder here on purpose. This leg talks straight to Deepgram
          // with a short-lived minted token, so a retry needs a fresh mint through
          // start() rather than a socket re-dial. Pipecat is the production path
          // (VOICE_PIPECAT_ENABLED=true); this is the legacy fallback.
          if (intentionalCloseRef.current || !sessionWantedRef.current) return
          setPresence("disconnected")
          optsRef.current.onError?.("Voice connection interrupted")
        }
        ws.onclose = () => {
          if (activeRef.current) setPresence("disconnected")
        }

        const mic = await createVoiceMicCapture({
          ctx,
          stream,
          tuning,
          prerollEnabled,
          silentTapV2: phase2FlagsRef.current.silentTapV2,
          onPcm: (pcm) => {
            if (micMutedRef.current) return
            if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
            wsRef.current.send(pcm.buffer)
          },
          onLevels: (snapshot) => {
            liveMicLevels.set(snapshot)
            if (phase2FlagsRef.current.echoTestMode && agentSpeakingRef.current) {
              echoLeakRef.current.observe(snapshot.rms)
            }
          },
        })
        if (startupEpoch !== startupEpochRef.current || !sessionWantedRef.current || audioCtxRef.current !== ctx) {
          mic.dispose()
          return
        }
        micProcessorRef.current = mic
        processorRef.current = mic.processor
      } catch (err) {
        if (startupEpoch !== startupEpochRef.current) return
        teardownMic()
        activeRef.current = false
        setIsActive(false)
        setPresence("error")
        const reason = err instanceof Error ? err.message : microphoneErrorMessage(err)
        setLastServerError(reason)
        optsRef.current.onError?.(reason)
      }
    } catch (err) {
      if (startupEpoch !== startupEpochRef.current) return
      teardownMic()
      activeRef.current = false
      setIsActive(false)
      setPresence("error")
      optsRef.current.onError?.(
        err instanceof Error ? err.message : "Voice session failed to start. Try again.",
      )
    } finally {
      startingRef.current = false
      if (reopenWantedRef.current) {
        reopenWantedRef.current = false
        reopenRef.current()
      }
    }
  }, [handleDeepgramMessage, options.enabled, options.forceHttpDuplex, setupVoiceMicrophone, startMicTelemetry, startPipecat, teardownMic, liveMicLevels])

  const stop = useCallback(() => {
    // Clearing intent first is what makes the resulting ws.close() silent: the
    // failure handler sees a session nobody is waiting on and neither retries nor
    // toasts. This is the user-initiated half of the interrupted-toast fix.
    sessionWantedRef.current = false
    reopenWantedRef.current = false
    clearPendingFinal()
    startupEpochRef.current += 1
    reconnectAttemptRef.current = 0
    activeRef.current = false
    setIsActive(false)
    abortRef.current?.abort()
    stopPlayback()
    teardownMic()
    setPresence("idle")
    setProvisionalTranscript("")
  }, [clearPendingFinal, stopPlayback, teardownMic])

  const toggle = useCallback(() => {
    if (activeRef.current || startingRef.current) stop()
    else void start()
  }, [start, stop])

  reopenRef.current = () => {
    stop()
    if (startingRef.current) reopenWantedRef.current = true // Unless they stop or leave before that start is over.
    else void start()
  }

  /**
   * Ask in this session by typing. False when it can't take the question now: it isn't ready, it's still answering the last one,
   * or it was opened for another agent. Nothing was sent, so ask another way.
   */
  const submitTyped = (text: string, anyway = false): boolean => {
    const trimmed = text.trim()
    const ws = wsRef.current
    if (!trimmed || orchestrationRef.current !== "pipecat" || ws?.readyState !== WebSocket.OPEN) return false
    if (!anyway && (readyForAgentRef.current !== (optsRef.current.agentId || null) || answeringRef.current)) return false
    answeringRef.current = true
    pipecatTurnCompletionDispatchedRef.current = false
    ws.send(JSON.stringify({ type: "text", text: trimmed }))
    lastUserFinalRef.current = trimmed
    optsRef.current.onUserFinal?.(trimmed)
    setPresence("thinking")
    assistantTextRef.current = ""
    assistantAnswerTextRef.current = ""
    speechMutedRef.current = false
    return true
  }

  const stopPlaybackRef = useRef(stopPlayback)
  stopPlaybackRef.current = stopPlayback

  // Unmount only. Through refs, with no deps: if this cleanup were keyed on the
  // callbacks, any change in their identity would run it mid-session and kill
  // the live mic and socket.
  useEffect(() => {
    return () => {
      // Unmount is deliberate: no retry, no toast on the way out.
      reopenWantedRef.current = false
      sessionWantedRef.current = false
      clearPendingFinal()
      startupEpochRef.current += 1
      activeRef.current = false
      abortRef.current?.abort()
      stopPlaybackRef.current()
      teardownMicRef.current?.()
    }
  }, [clearPendingFinal])

  return {
    presence,
    lastServerError,
    liveSound,
    provisionalTranscript,
    latency,
    isActive,
    playbackBlocked,
    orchestration,
    liveMicLevels,
    micEffective,
    micProfile,
    voiceStatus,
    micMuted,
    toggleMicMute,
    setMicMuted: applyMicMuted,
    start,
    stop,
    toggle,
    bargeIn,
    resumeBlockedPlayback,
    submitTyped,
    /** Inject a finalized utterance (tests / recovery). */
    submitFinalTranscript: async (text: string, opts?: { speculative?: boolean }) => {
      if (orchestrationRef.current === "pipecat") {
        submitTyped(text, true)
        return
      }
      await runSessionTurn(text, opts)
    },
  }
}

