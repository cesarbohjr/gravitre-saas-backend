import { useCallback, useEffect, useRef, useState } from "react"
import { useStore } from "../store"

export type VoiceState = "checking" | "unavailable" | "idle" | "listening" | "thinking" | "speaking"

export type VoiceTurn = { who: "you" | "agent"; text: string; at: string }

type Options = {
  /** Existing conversation to continue, or null to start one on the first turn. */
  conversationId: string | null
  agentId: string | null
  onConversation?: (id: string) => void
  onTurn?: (turn: VoiceTurn) => void
  /**
   * The conversation's messages so far, when Voice is opened inside one that is already on screen
   * (Ask). Each spoken turn sends them as history, as a typed message would. Without it, Voice keeps
   * its own history from its own turns.
   */
  history?: () => { role: "user" | "assistant"; text: string }[]
}

/** Push-to-talk: tap to record, tap again to send; the answer is spoken back. */
export function useVoice({ conversationId, agentId, onConversation, onTurn, history }: Options) {
  const { api, prefs, toast, scopeCheck } = useStore()
  const [state, setState] = useState<VoiceState>("checking")
  const [reason, setReason] = useState<string | null>(null)
  const [muted, setMuted] = useState(false)
  const [turns, setTurns] = useState<VoiceTurn[]>([])
  const recorder = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const stream = useRef<MediaStream | null>(null)
  const audio = useRef<HTMLAudioElement | null>(null)
  const convRef = useRef<string | null>(conversationId)
  convRef.current = conversationId ?? convRef.current
  const historyRef = useRef<{ role: "user" | "assistant"; text: string }[]>([])
  const historyFrom = useRef(history)
  historyFrom.current = history
  const stateRef = useRef(state)
  stateRef.current = state
  // Each turn gets a number; ending Voice or closing it moves the number on, so a step that
  // comes back for an older turn stops there: no next request, no transcript line, no sound.
  const turnRef = useRef(0)

  useEffect(() => {
    let alive = true
    api
      .voiceStatus()
      .then((s) => {
        if (!alive) return
        setReason(s.reason)
        setState(s.enabled ? "idle" : "unavailable")
      })
      .catch(() => alive && (setReason("Voice isn't reachable right now."), setState("unavailable")))
    return () => {
      alive = false
    }
  }, [api])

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

  useEffect(
    () => () => {
      turnRef.current++
      // Closing Voice (including by a workspace switch or sign-out) drops the recording unsent.
      if (recorder.current?.state === "recording") {
        recorder.current.onstop = () => releaseMic()
        recorder.current.stop()
      }
      releaseMic()
      stopAudio()
    },
    [],
  )

  const push = useCallback(
    (turn: VoiceTurn) => {
      setTurns((t) => [...t, turn])
      onTurn?.(turn)
    },
    [onTurn],
  )

  const answer = useCallback(
    async (blob: Blob) => {
      const turn = ++turnRef.current
      const inScope = scopeCheck()
      // Requests go out with the session current when they are sent: after a switch that is
      // another workspace, so a stale turn must not take its next step.
      const live = () => turn === turnRef.current && inScope()
      if (!live()) return
      setState("thinking")
      try {
        const heard = await api.transcribe(blob, convRef.current)
        if (!live()) return
        if (!heard) {
          setReason("Didn't catch that. Tap the orb and try again.")
          setState("idle")
          return
        }
        // Taken before this turn's own line is added, so the question isn't sent twice.
        const before = historyFrom.current ? historyFrom.current().slice(-20) : historyRef.current
        push({ who: "you", text: heard, at: new Date().toISOString() })
        if (!convRef.current) {
          const conv = await api.createConversation(heard)
          if (!live()) return
          convRef.current = conv.id
          onConversation?.(conv.id)
        }
        const reply = await api.chat({
          history: before,
          message: heard,
          conversationId: convRef.current,
          agentId,
          spoken: true,
        })
        if (!live()) return
        historyRef.current = [...historyRef.current, { role: "user" as const, text: heard }, { role: "assistant" as const, text: reply.text }].slice(-20)
        const said = reply.text || "Done."
        push({ who: "agent", text: said, at: new Date().toISOString() })
        setReason(null)
        setState("speaking")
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
      } catch (err) {
        if (!live()) return
        setReason(err instanceof Error ? err.message : "Voice stopped.")
        setState("idle")
      }
    },
    [agentId, api, onConversation, push, scopeCheck],
  )

  const start = useCallback(async () => {
    if (muted || stateRef.current === "unavailable" || stateRef.current === "checking" || stateRef.current === "thinking") return
    stopAudio()
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: prefs.micId ? { deviceId: { exact: prefs.micId } } : true,
      })
      stream.current = media
      const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported?.(t))
      const rec = new MediaRecorder(media, type ? { mimeType: type } : undefined)
      chunks.current = []
      rec.ondataavailable = (e) => e.data.size && chunks.current.push(e.data)
      rec.onstop = () => {
        releaseMic()
        const blob = new Blob(chunks.current, { type: rec.mimeType || "audio/webm" })
        if (blob.size < 1200) {
          setReason("That was too short. Tap the orb, speak, then tap again.")
          setState("idle")
          return
        }
        void answer(blob)
      }
      recorder.current = rec
      rec.start()
      setReason(null)
      setState("listening")
    } catch (err) {
      releaseMic()
      // Said in place (the status line) with the fix that matches the cause. A missing chosen
      // microphone is never swapped for another one: Voice records only from the one picked.
      const message = microphoneProblem(err, Boolean(prefs.micId))
      setReason(message)
      toast(message, "error")
      setState("idle")
    }
  }, [answer, muted, prefs.micId, toast])

  const stop = useCallback(() => {
    if (recorder.current?.state === "recording") recorder.current.stop()
  }, [])

  const toggle = useCallback(() => {
    const s = stateRef.current
    if (s === "listening") stop()
    else if (s === "idle" || s === "speaking") void start()
  }, [start, stop])

  const toggleMute = useCallback(() => {
    setMuted((m) => {
      if (!m && recorder.current?.state === "recording") {
        recorder.current.onstop = () => {
          releaseMic()
          setState("idle")
        }
        recorder.current.stop()
      }
      return !m
    })
  }, [])

  const end = useCallback(() => {
    turnRef.current++
    if (recorder.current?.state === "recording") {
      recorder.current.onstop = () => releaseMic()
      recorder.current.stop()
    }
    stopAudio()
    if (stateRef.current !== "unavailable") setState("idle")
  }, [])

  // The push-to-talk shortcut works from any app.
  useEffect(() => {
    const onPtt = () => toggle()
    window.addEventListener("gravitre:ptt", onPtt)
    return () => window.removeEventListener("gravitre:ptt", onPtt)
  }, [toggle])

  return { state, reason, muted, turns, start, stop, toggle, toggleMute, end }
}

/** What went wrong opening the microphone, in words that point to the right fix. */
export function microphoneProblem(err: unknown, chosen: boolean): string {
  const name = err && typeof err === "object" && "name" in err ? String((err as { name: unknown }).name) : ""
  if (chosen && (name === "OverconstrainedError" || name === "NotFoundError" || name === "ConstraintNotSatisfiedError")) {
    return "The microphone chosen in Settings isn't connected. Choose another one there, or plug it back in."
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") return "No microphone found. Connect one, then tap the orb again."
  if (name === "NotReadableError" || name === "TrackStartError") return "Another app is using the microphone. Close it, then tap the orb again."
  return "Gravitre can't use the microphone. Allow it in your system settings."
}
