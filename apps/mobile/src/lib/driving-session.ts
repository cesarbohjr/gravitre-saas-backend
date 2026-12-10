import { DRIVING_START, drive, frameToEvent, type DrivingEvent, type DrivingMachine } from "./driving-state"

/*
 * The Driving mode session with Voice's engine (docs/delivery/FRONT_007_DRIVING_VOICE_CONTRACT.md,
 * ff730e314): open, converse, close. Behind the gate: nothing in the app imports this file, and it
 * never starts the microphone or plays audio itself. The caller hands it microphone frames and
 * renders the audio it passes back. Activation stays blocked until Voice and Core enforce
 * waiting-only approvals on the server.
 *
 * The transport is supplied by the caller (`open`). The contract puts the bearer token in an
 * Authorization header, and a web view's WebSocket cannot set headers. So this file never puts the
 * token in the URL (the server would also accept `access_token` in the query, which can end up in
 * logs). The phone needs a native transport that can send the header; see the automotive doc.
 *
 * What it keeps:
 * - it sends only `audio` frames, and only while the session is listening, thinking or speaking:
 *   no text, no end-of-speech packet, no approval, no retry;
 * - reply audio for a cut reply is dropped (speech.interrupted), and a pause flushes playback;
 * - every socket is a generation; frames and closes from an older one are ignored;
 * - reconnect resumes only a conversation the server named in session.ready, never a guessed one;
 * - after the person ends, or the server refuses, nothing restarts it.
 */

export type SocketHandlers = { onMessage: (text: string) => void; onClose: (code: number, reason: string) => void }
export type DrivingSocket = { send: (text: string) => void; close: (code: number) => void }
export type OpenSocket = (url: string, headers: Record<string, string>, handlers: SocketHandlers) => DrivingSocket

export type ReplyAudio = { pcm16b64: string; sampleRate: number; channels: number; replyId: number | null }

export type DrivingSessionOptions = {
  apiBase: string
  token: () => Promise<string | null>
  orgId: string
  /** A conversation the person chose to continue; null starts a new one. */
  conversationId?: string | null
  open: OpenSocket
  onState: (m: DrivingMachine) => void
  onAudio: (a: ReplyAudio) => void
  /** Stop and drop whatever is queued for playback. */
  onFlush: () => void
}

export type DrivingSession = {
  /** The phone's microphone and audio route are ready. */
  localReady: () => void
  /** One 16 kHz mono PCM16 frame, base64. False when it wasn't sent. */
  sendAudio: (pcm16b64: string) => boolean
  playout: (active: boolean) => void
  nativePause: (reason: "call" | "audio" | "mic") => void
  nativeResume: () => void
  end: () => void
  /** A new socket for the same, known conversation. False when there is none to resume. */
  reconnect: () => Promise<boolean>
  machine: () => DrivingMachine
}

export const MIC_SAMPLE_RATE = 16000

export function drivingUrl(apiBase: string, orgId: string, conversationId: string | null): string {
  const u = new URL("/api/voice/pipecat/ws", apiBase)
  u.protocol = u.protocol === "http:" ? "ws:" : "wss:"
  u.searchParams.set("org_id", orgId)
  if (conversationId) u.searchParams.set("conversation_id", conversationId)
  return u.toString()
}

export async function startDrivingSession(o: DrivingSessionOptions): Promise<DrivingSession> {
  let m: DrivingMachine = DRIVING_START
  let socket: DrivingSocket | null = null
  let known: string | null = o.conversationId ?? null
  let cutUpTo = 0
  let highestReply = 0

  const set = (e: DrivingEvent) => {
    const before = m
    m = drive(m, e)
    if (m !== before) {
      if ((m.state === "paused" || m.state === "ended") && before.state !== m.state) o.onFlush()
      o.onState(m)
    }
  }
  const live = () => m.state === "listening" || m.state === "thinking" || m.state === "speaking"

  const connect = async (gen: number) => {
    const token = await o.token()
    if (gen !== m.gen || m.state === "ended") return
    if (!token) {
      set({ kind: "refused", errorClass: "auth", gen })
      return
    }
    cutUpTo = 0
    highestReply = 0
    socket = o.open(drivingUrl(o.apiBase, o.orgId, known), { Authorization: `Bearer ${token}` }, {
      onMessage: (text) => {
        if (gen !== m.gen || m.state === "ended") return
        let frame: unknown
        try { frame = JSON.parse(text) } catch { return }
        const f = frame as Record<string, unknown>
        if (f && f.type === "audio" && !("label" in f)) {
          if (!live()) return
          const replyId = typeof f.reply_id === "number" ? f.reply_id : null
          if (replyId !== null && replyId <= cutUpTo) return
          if (replyId !== null) highestReply = Math.max(highestReply, replyId)
          if (typeof f.pcm16_b64 !== "string") return
          o.onAudio({
            pcm16b64: f.pcm16_b64,
            sampleRate: typeof f.sample_rate === "number" ? f.sample_rate : 24000,
            channels: typeof f.num_channels === "number" ? f.num_channels : 1,
            replyId,
          })
          return
        }
        const e = frameToEvent(frame, gen)
        if (!e) return
        if (e.kind === "ready" && e.conversationId) known = e.conversationId
        if (e.kind === "interrupted") {
          cutUpTo = Math.max(cutUpTo, typeof f.reply_id === "number" ? f.reply_id : highestReply)
          o.onFlush()
        }
        set(e)
      },
      onClose: (code, reason) => set({ kind: "closed", code, reason: reason || null, gen }),
    })
  }

  await connect(m.gen)

  return {
    localReady: () => set({ kind: "local-ready", gen: m.gen }),
    sendAudio: (pcm16b64) => {
      if (!socket || !live()) return false
      socket.send(JSON.stringify({ type: "audio", pcm16_b64: pcm16b64, sample_rate: MIC_SAMPLE_RATE, num_channels: 1 }))
      return true
    },
    playout: (active) => set({ kind: "playout", active, gen: m.gen }),
    nativePause: (reason) => set({ kind: "native-pause", reason, gen: m.gen }),
    nativeResume: () => set({ kind: "native-resume", gen: m.gen }),
    end: () => {
      const s = socket
      socket = null
      set({ kind: "user-end", gen: m.gen })
      s?.close(1000)
    },
    reconnect: async () => {
      // Only a conversation the server named; and never after the person ended or the server refused.
      if (!known) return false
      if (m.state === "ended" && m.endedBy !== "closed") return false
      const old = socket
      socket = null
      const gen = m.gen + 1
      if (m.state === "ended") {
        m = { ...DRIVING_START, gen, saved: m.saved }
        o.onState(m)
      } else set({ kind: "reconnect", gen })
      old?.close(1000)
      await connect(gen)
      return true
    },
    machine: () => m,
  }
}
