import type { DrivingState } from "../screens/Driving"

/*
 * Driving mode's state mapping, from Voice's contract (docs/delivery/FRONT_007_DRIVING_VOICE_CONTRACT.md,
 * "Phone state mapping"). Pure and offline: nothing here opens a socket, starts the microphone or
 * plays audio, and nothing in the app uses it yet. Activation stays blocked until Voice and Core
 * enforce waiting-only approvals on the server (the contract's "Activation status: blocked").
 *
 * Rules kept here:
 * - listen only after `session.ready` AND the phone's mic and audio route are ready;
 * - thinking follows bot-llm-started/stopped; speaking follows the server's markers AND local
 *   playout, since queued audio can outlast bot-stopped-speaking;
 * - pause and end override late speech or model markers;
 * - a nonfatal turn error ends the pending answer and is never read as delivered or approved;
 * - ended is final; every event carries its socket's generation and an old one is dropped.
 */

export type PhoneState = "connecting" | "listening" | "thinking" | "speaking" | "paused" | "ended"

type Marker =
  | "user-started-speaking"
  | "user-stopped-speaking"
  | "bot-llm-started"
  | "bot-llm-stopped"
  | "bot-started-speaking"
  | "bot-stopped-speaking"

const MARKERS: ReadonlySet<string> = new Set<Marker>([
  "user-started-speaking",
  "user-stopped-speaking",
  "bot-llm-started",
  "bot-llm-stopped",
  "bot-started-speaking",
  "bot-stopped-speaking",
])

export type DrivingEvent =
  | { kind: "ready"; conversationId: string | null; gen: number }
  | { kind: "local-ready"; gen: number }
  | { kind: "marker"; marker: Marker; gen: number }
  | { kind: "interrupted"; gen: number }
  | { kind: "turn-error"; fatal: boolean; gen: number }
  | { kind: "refused"; errorClass: string | null; gen: number }
  | { kind: "playout"; active: boolean; gen: number }
  | { kind: "native-pause"; reason: "call" | "audio" | "mic"; gen: number }
  | { kind: "native-resume"; gen: number }
  | { kind: "user-end"; gen: number }
  | { kind: "closed"; code: number | null; reason: string | null; gen: number }
  | { kind: "reconnect"; gen: number }

export type DrivingMachine = {
  state: PhoneState
  gen: number
  serverReady: boolean
  localReady: boolean
  thinking: boolean
  serverSpeaking: boolean
  playing: boolean
  pauseReason: "call" | "audio" | "mic" | null
  /** The last turn ended in an error: nothing was delivered, approved or retried. */
  lastTurnFailed: boolean
  /** Never set from a ready frame: the contract says ready alone doesn't establish a saved conversation. */
  saved: boolean
  endedBy: "user" | "closed" | "refused" | "error" | null
  closeCode: number | null
}

export const DRIVING_START: DrivingMachine = {
  state: "connecting",
  gen: 1,
  serverReady: false,
  localReady: false,
  thinking: false,
  serverSpeaking: false,
  playing: false,
  pauseReason: null,
  lastTurnFailed: false,
  saved: false,
  endedBy: null,
  closeCode: null,
}

/** One socket frame, already parsed, as a state event; null for anything that isn't state. */
export function frameToEvent(frame: unknown, gen: number): DrivingEvent | null {
  if (!frame || typeof frame !== "object") return null
  const f = frame as Record<string, unknown>
  if (f.label === "rtvi-ai") {
    if (typeof f.type === "string" && MARKERS.has(f.type)) return { kind: "marker", marker: f.type as Marker, gen }
    if (f.type === "error") {
      const data = (f.data && typeof f.data === "object" ? f.data : {}) as Record<string, unknown>
      return { kind: "turn-error", fatal: data.fatal === true, gen }
    }
    return null
  }
  if ("label" in f) return null
  if (f.type === "session.ready") return { kind: "ready", conversationId: typeof f.conversation_id === "string" ? f.conversation_id : null, gen }
  if (f.type === "speech.interrupted") return { kind: "interrupted", gen }
  if (f.type === "error") return { kind: "refused", errorClass: typeof f.error_class === "string" ? f.error_class : null, gen }
  return null
}

/** Where the flags put an open, unpaused session. */
function settle(m: DrivingMachine): DrivingMachine {
  if (m.state === "ended" || m.state === "paused") return m
  if (!m.serverReady || !m.localReady) return { ...m, state: "connecting" }
  if (m.serverSpeaking || m.playing) return { ...m, state: "speaking" }
  if (m.thinking) return { ...m, state: "thinking" }
  return { ...m, state: "listening" }
}

const quiet = { thinking: false, serverSpeaking: false, playing: false }

export function drive(m: DrivingMachine, e: DrivingEvent): DrivingMachine {
  if (m.state === "ended") return m
  if (e.kind === "reconnect") {
    if (e.gen <= m.gen) return m
    return { ...DRIVING_START, gen: e.gen, saved: m.saved }
  }
  // A callback from an older socket belongs to a session that no longer exists.
  if (e.gen !== m.gen) return m

  switch (e.kind) {
    case "user-end":
      return { ...m, ...quiet, state: "ended", endedBy: "user" }
    case "closed":
      return { ...m, ...quiet, state: "ended", endedBy: "closed", closeCode: e.code }
    case "refused":
      return { ...m, ...quiet, state: "ended", endedBy: "refused" }
    case "native-pause":
      return { ...m, ...quiet, state: "paused", pauseReason: e.reason }
    case "native-resume":
      return m.state === "paused" ? settle({ ...m, ...quiet, state: "connecting", pauseReason: null }) : m
    default:
      break
  }
  // Pause overrides late speech and model markers.
  if (m.state === "paused") return m

  switch (e.kind) {
    case "ready":
      return settle({ ...m, serverReady: true })
    case "local-ready":
      return settle({ ...m, localReady: true })
    case "playout":
      return settle({ ...m, playing: e.active })
    case "interrupted":
      // The reply was cut: flush it, and its pending answer with it. A cut reply sends no llm-stopped.
      return settle({ ...m, ...quiet })
    case "turn-error":
      if (e.fatal) return { ...m, ...quiet, state: "ended", endedBy: "error" }
      return settle({ ...m, ...quiet, lastTurnFailed: true })
    case "marker":
      switch (e.marker) {
        case "bot-llm-started":
          return settle({ ...m, thinking: true, lastTurnFailed: false })
        case "bot-llm-stopped":
          return settle({ ...m, thinking: false })
        case "bot-started-speaking":
          return settle({ ...m, serverSpeaking: true })
        case "bot-stopped-speaking":
          return settle({ ...m, serverSpeaking: false })
        default:
          // The user's turn boundaries don't change what the screen shows.
          return settle(m)
      }
  }
  return m
}

/** What the Driving layout shows: thinking and speaking are both "Answering"; nothing before ready or after end. */
export function screenState(m: DrivingMachine): DrivingState | null {
  switch (m.state) {
    case "listening":
      return "listening"
    case "thinking":
    case "speaking":
      return "answering"
    case "paused":
      return "paused"
    default:
      return null
  }
}
