/**
 * Tier 1 paid-provider voice client (ElevenLabs TTS / Deepgram STT via backend).
 * Falls back to browser Web Speech when providers are not configured.
 */

import { apiFetch } from "@/lib/fetcher"
import { parseTtsErrorBody, type TtsSynthesizeError } from "@/lib/tts-error"

export type { TtsSynthesizeError }
export { parseTtsErrorBody }

export type VoiceStatus = {
  tts_enabled: boolean
  stt_enabled: boolean
  default_voice?: string
  voices?: Array<{ key: string; id: string; label: string; description: string }>
  write_confirm_policy?: string
  architecture?: string
  /** Phase 1 Pipecat orchestration (flag-gated). */
  pipecat_enabled?: boolean
  pipecat_available?: boolean
  pipecat_ws_path?: string
  /** Absolute wss/ws origin (no path), e.g. wss://api.gravitre.app */
  pipecat_ws_hint?: string
  pipecat_ws_clients_accepted?: boolean
  default_orchestration?: "pipecat" | "http_session_turn" | string
  /** Voice 3.0 Phase 1 mic capture flags (server-gated). */
  phase1_mic_capture?: {
    agc_v2?: boolean
    mic_telemetry_v1?: boolean
    preroll_v2?: boolean
    preroll_ms?: number
    mic_selector_v1?: boolean
    near_far_v1?: boolean
  }
  phase2_echo_noise?: {
    mic_silent_tap_v2?: boolean
    echo_test_mode?: boolean
    krisp_enabled?: boolean
    krisp_configured?: boolean
  }
  /** Voice 3.0 Phase 3 contextual STT + Flux turn-mode presets (server-gated). */
  phase3_turn_stt?: {
    keyterms_v1?: boolean
    keyterms_max?: number
    flux_turn_mode?: string | null
    flux_turn_mode_valid?: boolean | null
    flux_eager_eot?: number | null
    flux_eot?: number | null
  }
  /** Voice 3.0 Phase 4 latency tuning (server-gated). */
  phase4_latency?: {
    speculative_v2?: boolean
    speculative_min_chars?: number
    speculative_prefix_adopt?: boolean
    speculative_prefix_max_words?: number
    tts_chunk_v2?: boolean
    tts_chunk_min_chars?: number
    tts_ab_v1?: boolean
    tts_ab_model?: string | null
    tts_ab_allowed_models?: string[]
  }
  phase5_conversational_polish?: {
    spoken_prompt_v2?: boolean
    response_length_adapt_v1?: boolean
    played_audio_reconcile_v1?: boolean
  }
}

let cachedStatus: VoiceStatus | null = null
let cachedAt = 0

export type VoiceStatusResult = {
  status: VoiceStatus | null
  /** HTTP status from /api/voice/status when the request completed. */
  httpStatus?: number
  blocked?: boolean
  reason?: string
}

/** QA-only header — honored only when backend unified_turn_qa_hooks_enabled. */
export const QA_FORCE_VOICE_ERROR_HEADER = "X-Gravitre-QA-Force-Voice-Error"

export type TtsSynthesizeOk = {
  ok: true
  blob: Blob
  latencyMs: number | null
}

export type TtsSynthesizeResult = TtsSynthesizeOk | TtsSynthesizeError

export type SynthesizeOptions = {
  voice?: string
  agentId?: string
  /** QA-only: force billing | service_failure | auth | rate_limit */
  qaForceError?: string | null
}

export async function getVoiceStatus(force = false): Promise<VoiceStatus | null> {
  const result = await getVoiceStatusDetailed(force)
  return result.status
}

export async function getVoiceStatusDetailed(force = false): Promise<VoiceStatusResult> {
  const now = Date.now()
  if (!force && cachedStatus && now - cachedAt < 60_000) {
    return { status: cachedStatus, blocked: false }
  }
  try {
    // No-reply/no-audio regression (2026-09-06): a cold backend worker's first
    // pipecat import can take ~10s (now fixed server-side via app-startup
    // warmup — see backend `_import_pipecat_stack`), and this was previously a
    // hard 8s client timeout. This is deliberately generous headroom on top of
    // that server-side fix, not a substitute for it: a slow status check should
    // delay voice start, never silently mis-route the whole session onto the
    // less-robust legacy HTTP duplex path.
    const res = await apiFetch("/api/voice/status", { timeoutMs: 15_000 })
    if (!res.ok) {
      if (res.status === 403) {
        cachedStatus = null
        cachedAt = 0
        return {
          status: null,
          httpStatus: 403,
          blocked: true,
          reason: "Voice is turned off for this organization or not available for your seat.",
        }
      }
      return { status: force ? null : cachedStatus, httpStatus: res.status, blocked: false }
    }
    const data = (await res.json()) as VoiceStatus
    cachedStatus = data
    cachedAt = now
    return { status: data, httpStatus: 200, blocked: false }
  } catch {
    // Timeout/network failure on a *forced* refresh must not discard a
    // recently-known-good status just because this one call failed — that is
    // exactly the path that turned one slow `/api/voice/status` call into an
    // entire voice session silently downgraded to the legacy duplex fallback
    // (confirmed live root cause of "no reply / audio" + repeated "Audio
    // playback failed during voice reply"). Pipecat availability does not
    // flip from enabled to disabled moment-to-moment, so a still-fresh cached
    // value is strictly safer here than null.
    if (cachedStatus && now - cachedAt < 5 * 60_000) {
      return { status: cachedStatus, blocked: false }
    }
    return { status: force ? null : cachedStatus, blocked: false }
  }
}

export const VOICE_UNREACHABLE = "Voice couldn’t be reached. Check your connection and try again."

/**
 * The status a new session starts from. An answer decides how it connects; no answer decides nothing, so a check that fails
 * quickly is tried again, and then the person is told, instead of the session starting on the older HTTP path.
 */
export async function getVoiceStatusToStart(wanted: () => boolean): Promise<VoiceStatus> {
  const began = Date.now()
  let result = await getVoiceStatusDetailed(true)
  for (const wait of [300, 1_000]) {
    if (result.status || result.blocked || !wanted() || Date.now() - began > 5_000) break
    await new Promise((resolve) => setTimeout(resolve, wait))
    if (!wanted()) break
    result = await getVoiceStatusDetailed(true)
  }
  if (!result.status) throw new Error(result.reason ?? VOICE_UNREACHABLE)
  return result.status
}

/**
 * Same `/api/voice/tts` path used by main-chat Read aloud.
 * Returns structured ok/error so 402/billing is never silently swallowed.
 */
export async function synthesizeViaElevenLabsDetailed(
  text: string,
  options?: SynthesizeOptions,
): Promise<TtsSynthesizeResult> {
  const status = await getVoiceStatus()
  if (!status?.tts_enabled) {
    return {
      ok: false,
      status: 0,
      errorClass: null,
      billingIssue: false,
      detail: "TTS provider not configured",
      disabled: true,
    }
  }
  const headers: Record<string, string> = {
    "content-type": "application/json",
    accept: "audio/mpeg",
  }
  const qa = (options?.qaForceError || "").trim()
  if (qa) headers[QA_FORCE_VOICE_ERROR_HEADER] = qa

  const res = await apiFetch("/api/voice/tts", {
    method: "POST",
    headers,
    body: JSON.stringify({
      text,
      voice: options?.voice || status.default_voice || "sarah",
      ...(options?.agentId ? { agent_id: options.agentId } : {}),
    }),
    timeoutMs: 45_000,
  })
  if (!res.ok) {
    let parsed: unknown = null
    try {
      parsed = await res.json()
    } catch {
      parsed = null
    }
    return parseTtsErrorBody(parsed, res.status)
  }
  const blob = await res.blob()
  const latencyRaw = res.headers.get("x-voice-latency-ms")
  const latencyMs = latencyRaw ? Number(latencyRaw) : null
  return { ok: true, blob, latencyMs: Number.isFinite(latencyMs) ? latencyMs : null }
}

/** Compatibility wrapper for Read aloud — success blob or null (legacy callers). */
export async function synthesizeViaElevenLabs(
  text: string,
  voice?: string,
): Promise<{ blob: Blob; latencyMs: number | null } | null> {
  const result = await synthesizeViaElevenLabsDetailed(text, { voice })
  if (result.ok) return { blob: result.blob, latencyMs: result.latencyMs }
  return null
}

export type SttTranscribeOk = {
  ok: true
  transcript: string
  latencyMs: number | null
}

export type SttTranscribeError = {
  ok: false
  status: number
  detail: string
}

export type SttTranscribeResult = SttTranscribeOk | SttTranscribeError

/** Deepgram STT via backend — structured errors for Voice modality Speak. */
export async function transcribeViaDeepgramDetailed(blob: Blob): Promise<SttTranscribeResult> {
  const status = await getVoiceStatus()
  if (!status?.stt_enabled) {
    return { ok: false, status: 0, detail: "Speech-to-text is not configured for this environment." }
  }
  const form = new FormData()
  const mime = blob.type || "audio/webm"
  const filename = mime.includes("wav") ? "audio.wav" : "audio.webm"
  form.append("file", new File([blob], filename, { type: mime }))
  const res = await apiFetch("/api/voice/stt", {
    method: "POST",
    body: form,
    timeoutMs: 45_000,
  })
  let payload: Record<string, unknown> = {}
  try {
    payload = (await res.json()) as Record<string, unknown>
  } catch {
    payload = {}
  }
  if (!res.ok) {
    const detail =
      (typeof payload.error === "string" && payload.error) ||
      (typeof payload.detail === "string" && payload.detail) ||
      (typeof (payload.detail as { error?: string } | undefined)?.error === "string"
        ? (payload.detail as { error: string }).error
        : null) ||
      `Transcription failed (HTTP ${res.status})`
    return { ok: false, status: res.status, detail: String(detail) }
  }
  return {
    ok: true,
    transcript: String(payload.transcript || "").trim(),
    latencyMs: typeof payload.latency_ms === "number" ? payload.latency_ms : null,
  }
}

export async function transcribeViaDeepgram(blob: Blob): Promise<{
  transcript: string
  latencyMs: number | null
} | null> {
  const result = await transcribeViaDeepgramDetailed(blob)
  if (!result.ok) return null
  return { transcript: result.transcript, latencyMs: result.latencyMs }
}

export type LiveSttCredentials = {
  ws_url: string
  access_token: string
  authorization: string
  expires_in_seconds: number
  encoding: string
  sample_rate: number
  provider: string
}

export type MintLiveTokenResult =
  | { ok: true; creds: LiveSttCredentials }
  | { ok: false; status: number; detail: string }

export async function mintDeepgramLiveTokenDetailed(): Promise<MintLiveTokenResult> {
  // Must never throw — apiFetch throws on timeout/network failure/429, and the
  // caller (useVoiceDuplexSession.start, invoked as `void start()`) has no
  // catch of its own, so an uncaught throw here previously vanished with zero
  // presence change and zero onError — the orb looked "listening" or idle
  // forever with nothing actually connected.
  let res: Response
  try {
    res = await apiFetch("/api/voice/stt/live-token", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: "{}",
      timeoutMs: 12_000,
    })
  } catch (err) {
    return {
      ok: false,
      status: 0,
      detail: err instanceof Error ? err.message : "Could not reach the voice service. Try again.",
    }
  }
  let payload: Record<string, unknown> = {}
  try {
    payload = (await res.json()) as Record<string, unknown>
  } catch {
    payload = {}
  }
  if (!res.ok) {
    const detail =
      (typeof payload.detail === "string" && payload.detail) ||
      (typeof payload.error === "string" && payload.error) ||
      `Live speech token failed (HTTP ${res.status})`
    return { ok: false, status: res.status, detail }
  }
  const creds = payload as LiveSttCredentials
  if (!creds.ws_url || !creds.access_token) {
    return {
      ok: false,
      status: res.status,
      detail: "Live speech token response was incomplete.",
    }
  }
  return { ok: true, creds }
}

export async function mintDeepgramLiveToken(): Promise<LiveSttCredentials | null> {
  const result = await mintDeepgramLiveTokenDetailed()
  return result.ok ? result.creds : null
}

export type TurnTakingEventResult = {
  state: Record<string, unknown>
  finalized_transcript: string | null
}

export async function postTurnTakingEvent(body: {
  sensitivity?: string
  event: Record<string, unknown>
  state?: Record<string, unknown> | null
}): Promise<TurnTakingEventResult | null> {
  // Must never throw: the caller treats `null` as "no turn-taking verdict,
  // finalize directly" and degrades gracefully. Before this guard, a timeout
  // or network blip here (apiFetch throws on both) propagated out of
  // handleDeepgramMessage, which the WS onmessage handler invokes via
  // `void` — the whole turn vanished with the user's speech transcribed
  // but never sent onward, no error, no audio, nothing.
  try {
    const res = await apiFetch("/api/voice/turn-taking/event", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
      timeoutMs: 8_000,
    })
    if (!res.ok) return null
    return (await res.json()) as TurnTakingEventResult
  } catch {
    return null
  }
}

export type VoiceSessionEvent = {
  type: string
  [key: string]: unknown
}

export type StreamVoiceSessionTurnOptions = {
  text: string
  conversationId?: string | null
  agentId?: string | null
  history?: Array<{ role: string; content: string }>
  voice?: string
  turnId?: string
  signal?: AbortSignal
  onEvent?: (event: VoiceSessionEvent) => void
}

export const VOICE_AGENT_UNAVAILABLE =
  "This agent's voice isn't available. Choose another agent or check its voice settings."

/**
 * Customer-safe text for a refused or failed voice turn. Core answers with JSON (for example
 * 404/503 "Agent voice unavailable", `66074dc41`), which must never reach a toast raw.
 */
export async function voiceTurnFailureText(res: Response): Promise<string> {
  if (!res.ok && res.status === 404) return VOICE_AGENT_UNAVAILABLE
  const raw = await res.text().catch(() => "")
  let body: unknown = raw
  try {
    body = raw ? JSON.parse(raw) : {}
  } catch {
    // Plain text: the parser below still returns fixed copy for anything technical.
  }
  return parseTtsErrorBody(body, res.status).detail
}

export async function streamVoiceSessionTurn(
  options: StreamVoiceSessionTurnOptions,
): Promise<{ ok: boolean; events: VoiceSessionEvent[]; error?: string; truncated?: boolean }> {
  let res: Response
  try {
    res = await apiFetch("/api/voice/session/turn", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        accept: "application/x-ndjson",
      },
      body: JSON.stringify({
        text: options.text,
        conversation_id: options.conversationId || undefined,
        agent_id: options.agentId || undefined,
        history: options.history || undefined,
        voice: options.voice || undefined,
        turn_id: options.turnId || undefined,
      }),
      timeoutMs: 180_000,
      signal: options.signal,
    })
  } catch (err) {
    if (options.signal?.aborted) {
      return { ok: true, events: [{ type: "voice.turn.cancelled", reason: "client_abort" }] }
    }
    return {
      ok: false,
      events: [],
      error: err instanceof Error ? err.message : "Voice session request failed",
    }
  }
  if (!res.ok || !res.body) {
    return { ok: false, events: [], error: await voiceTurnFailureText(res) }
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ""
  const events: VoiceSessionEvent[] = []
  while (true) {
    let chunk: ReadableStreamReadResult<Uint8Array>
    try {
      chunk = await reader.read()
    } catch {
      // The stream broke mid-reply. A barge-in or Stop is a cancellation; anything else cut the
      // reply off, and what arrived so far is not a finished answer.
      if (options.signal?.aborted) {
        return { ok: true, events: [...events, { type: "voice.turn.cancelled", reason: "client_abort" }] }
      }
      return { ok: false, events, error: VOICE_REPLY_CUT_OFF, truncated: true }
    }
    const { done, value } = chunk
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let nl = buffer.indexOf("\n")
    while (nl >= 0) {
      const line = buffer.slice(0, nl).trim()
      buffer = buffer.slice(nl + 1)
      if (line) {
        try {
          const event = JSON.parse(line) as VoiceSessionEvent
          events.push(event)
          options.onEvent?.(event)
        } catch {
          /* skip malformed */
        }
      }
      nl = buffer.indexOf("\n")
    }
  }
  // The server closed the stream without saying how the turn ended: treat it as cut off.
  if (!events.some((event) => VOICE_TURN_TERMINAL.has(event.type))) {
    if (options.signal?.aborted) {
      return { ok: true, events: [...events, { type: "voice.turn.cancelled", reason: "client_abort" }] }
    }
    return { ok: false, events, error: VOICE_REPLY_CUT_OFF, truncated: true }
  }
  return { ok: true, events }
}

export const VOICE_REPLY_CUT_OFF = "The voice reply was cut off before it finished."
const VOICE_TURN_TERMINAL = new Set(["voice.turn.complete", "voice.turn.cancelled", "voice.session.ended", "voice.error"])

export async function cancelVoiceSessionTurn(body: {
  turnId: string
  conversationId?: string | null
  reason?: string
}): Promise<boolean> {
  const res = await apiFetch("/api/voice/session/cancel", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      turn_id: body.turnId,
      conversation_id: body.conversationId || undefined,
      reason: body.reason || "barge_in",
    }),
    timeoutMs: 8_000,
  })
  return res.ok
}
