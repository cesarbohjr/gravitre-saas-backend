import { useCallback, useEffect, useRef, useState } from "react"
import type { Api, PendingTask } from "@companion/api"
import { approvalOutcomeUnknown, errorText } from "@companion/receipt"
import { onConnectivity } from "../lib/lifecycle"

export type VoiceState = "checking" | "unavailable" | "idle" | "listening" | "thinking" | "speaking"

export const VOICE_OFFLINE = "You're offline. Nothing was sent."
/** The question was heard and sent, but no answer came back: it may have reached Gravitre. */
export const VOICE_UNCONFIRMED =
  "The answer didn't come through, and Gravitre may still have received what you said. Check Ask and Approvals before saying it again."
export const VOICE_TOO_SHORT = "That was too short. Tap Talk, speak, then tap Send."
export const VOICE_NOT_HEARD = "Didn't catch that. Tap Talk and try again."
export const VOICE_NOT_PLAYED = "Couldn't play the answer. It's written above."
export const VOICE_MIC_BLOCKED = "Gravitre can't use the microphone. Allow it in your phone's settings."
/** Continuing an Ask conversation by voice, but its messages couldn't be read: Talk won't add to it blind. */
export const voiceNotContinued = (title: string) => `Couldn't load "${title}", so Talk will start a new conversation.`

type Line = { who: "you" | "agent"; text: string; pending?: PendingTask | null }

type Props = {
  api: Pick<Api, "voiceStatus" | "transcribe" | "createConversation" | "chat" | "speak" | "messages">
  stillCurrent: () => boolean
  openApprovals: () => void
  initiallyOnline?: boolean
  /** An Ask conversation to continue by voice. Without it, the first turn starts a new conversation. */
  continuing?: { id: string; title: string }
}

/**
 * Talking to Gravitre on the phone: tap Talk to record, Send to stop and send, and the answer is
 * written and spoken. Like Ask, a question is sent once and never again on its own. Each turn is
 * numbered: leaving Voice, switching workspace or signing out moves the number on, so a step that
 * comes back for an older turn stops there (no next request, no line, no sound). Going to the
 * background drops a recording unsent and stops playback.
 */
export function Voice({ api, stillCurrent, openApprovals, initiallyOnline, continuing }: Props) {
  const [state, setState] = useState<VoiceState>("checking")
  const [reason, setReason] = useState<string | null>(null)
  const [lines, setLines] = useState<Line[]>([])
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const onlineRef = useRef(online)
  onlineRef.current = online
  const stateRef = useRef(state)
  stateRef.current = state
  const recorder = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const stream = useRef<MediaStream | null>(null)
  const audio = useRef<HTMLAudioElement | null>(null)
  const convRef = useRef<string | null>(null)
  const history = useRef<{ role: "user" | "assistant"; text: string }[]>([])
  const turn = useRef(0)

  useEffect(() => onConnectivity(setOnline), [])

  // Talk stays on "Checking…" until Voice answers and, when continuing, the conversation is read,
  // so the first turn goes to Core with that conversation's id and recent history.
  const continuingId = continuing?.id ?? null
  const continuingTitle = continuing?.title ?? ""
  useEffect(() => {
    let alive = true
    const earlier: Promise<string | null> = continuingId
      ? api.messages(continuingId).then(
          (rows) => {
            history.current = rows
              .filter((m) => m.content)
              .map((m) => ({ role: m.role, text: m.content }))
              .slice(-20)
            convRef.current = continuingId
            return null
          },
          () => voiceNotContinued(continuingTitle),
        )
      : Promise.resolve(null)
    api
      .voiceStatus()
      .then(async (s) => {
        const why = await earlier
        if (!alive || !stillCurrent()) return
        setReason(s.enabled ? (why ?? s.reason) : s.reason)
        setState(s.enabled ? "idle" : "unavailable")
      })
      .catch(() => alive && (setReason("Voice isn't reachable right now."), setState("unavailable")))
    return () => {
      alive = false
    }
  }, [api, stillCurrent, continuingId, continuingTitle])

  const releaseMic = () => {
    stream.current?.getTracks().forEach((t) => t.stop())
    stream.current = null
  }
  const stopAudio = () => {
    if (audio.current) {
      audio.current.pause()
      URL.revokeObjectURL(audio.current.src)
      audio.current = null
    }
  }
  /** Stops recording without sending what was recorded. */
  const dropRecording = () => {
    if (recorder.current?.state === "recording") {
      recorder.current.onstop = () => releaseMic()
      recorder.current.stop()
    }
    releaseMic()
  }

  useEffect(
    () => () => {
      turn.current++
      dropRecording()
      stopAudio()
    },
    [],
  )

  useEffect(() => {
    const hidden = () => {
      if (document.visibilityState !== "hidden") return
      const s = stateRef.current
      dropRecording()
      stopAudio()
      if (s === "listening" || s === "speaking") setState("idle")
    }
    document.addEventListener("visibilitychange", hidden)
    return () => document.removeEventListener("visibilitychange", hidden)
  }, [])

  const answer = useCallback(
    async (blob: Blob) => {
      const mine = ++turn.current
      const live = () => mine === turn.current && stillCurrent()
      if (!live()) return
      if (!onlineRef.current) {
        setReason(VOICE_OFFLINE)
        setState("idle")
        return
      }
      setReason(null)
      setState("thinking")
      let heard: string
      try {
        heard = await api.transcribe(blob, convRef.current)
      } catch (err) {
        // Only the recording was sent: nothing was asked yet.
        if (live()) (setReason(errorText(err, "Couldn't hear that")), setState("idle"))
        return
      }
      if (!live()) return
      if (!heard) {
        setReason(VOICE_NOT_HEARD)
        setState("idle")
        return
      }
      setLines((l) => [...l, { who: "you", text: heard }])
      let said: string
      try {
        if (!convRef.current) {
          // No surface yet: the phone opts in to "mobile" only after Core's migration (5a254420d) is applied and that API is released.
          const conv = await api.createConversation(heard, null)
          if (!live()) return
          convRef.current = conv.id
        }
        const reply = await api.chat({ history: history.current, message: heard, conversationId: convRef.current, agentId: null, spoken: true })
        if (!live()) return
        history.current = [...history.current, { role: "user" as const, text: heard }, { role: "assistant" as const, text: reply.text }].slice(-20)
        said = reply.text || (reply.pendingTask ? "That needs an approval first." : "Done.")
        setLines((l) => [...l, { who: "agent", text: said, pending: reply.pendingTask }])
      } catch (err) {
        if (!live()) return
        setReason(approvalOutcomeUnknown(err) ? VOICE_UNCONFIRMED : errorText(err, "Gravitre didn't take that."))
        setState("idle")
        return
      }
      setState("speaking")
      try {
        const sound = await api.speak(said)
        if (!live()) return
        stopAudio()
        const player = new Audio(URL.createObjectURL(sound))
        audio.current = player
        player.onended = () => {
          stopAudio()
          if (stateRef.current === "speaking") setState("idle")
        }
        await player.play()
      } catch {
        if (!live()) return
        stopAudio()
        setReason(VOICE_NOT_PLAYED)
        setState("idle")
      }
    },
    [api, stillCurrent],
  )

  const start = async () => {
    stopAudio()
    if (!onlineRef.current) {
      setReason(VOICE_OFFLINE)
      return
    }
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: true })
      stream.current = media
      const type = ["audio/mp4", "audio/webm;codecs=opus", "audio/webm", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported?.(t))
      const rec = new MediaRecorder(media, type ? { mimeType: type } : undefined)
      chunks.current = []
      rec.ondataavailable = (e) => {
        if (e.data.size) chunks.current.push(e.data)
      }
      rec.onstop = () => {
        releaseMic()
        const blob = new Blob(chunks.current, { type: rec.mimeType || type || "audio/webm" })
        if (blob.size < 1200) {
          setReason(VOICE_TOO_SHORT)
          setState("idle")
          return
        }
        void answer(blob)
      }
      recorder.current = rec
      rec.start()
      setReason(null)
      setState("listening")
    } catch {
      releaseMic()
      setReason(VOICE_MIC_BLOCKED)
      setState("idle")
    }
  }

  const tap = () => {
    const s = stateRef.current
    if (s === "listening") recorder.current?.stop()
    else if (s === "idle" || s === "speaking") void start()
  }

  const label =
    state === "listening" ? "Send" : state === "thinking" ? "Working…" : state === "speaking" ? "Talk again" : state === "checking" ? "Checking…" : "Talk"

  return (
    <section className="screen" aria-label="Talk">
      {continuing && state !== "unavailable" ? <p className="muted">Continuing "{continuing.title}"</p> : null}
      <ol className="list" aria-live="polite">
        {lines.map((line, i) => (
          <li key={i} className={`msg ${line.who === "you" ? "user" : "assistant"}`}>
            <span className="sr-only">{line.who === "you" ? "You said" : "Gravitre said"}: </span>
            {line.text}
            {line.pending ? (
              <p className="note">
                Waiting for approval: {line.pending.title}{" "}
                <button className="btn secondary" onClick={openApprovals}>Open Approvals</button>
              </p>
            ) : null}
          </li>
        ))}
      </ol>
      {reason ? <p role="status" className="note">{reason}</p> : null}
      {state === "unavailable" ? null : (
        <button className="btn" disabled={state === "checking" || state === "thinking"} aria-pressed={state === "listening"} onClick={tap}>
          {label}
        </button>
      )}
    </section>
  )
}
