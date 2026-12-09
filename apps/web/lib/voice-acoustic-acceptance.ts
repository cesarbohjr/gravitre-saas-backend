/**
 * Explicit user-consented browser acoustic acceptance capture.
 *
 * This module has no persistent storage, network calls or implicit activation.
 * The caller must invoke start() after a user gesture and pass the outputTap
 * and onAcousticTiming into createVoicePcmPlayer's options. The resulting Blob
 * is post-duck browser output, not a physical microphone/speaker recording.
 * For a speaker-level verdict, use a separately consented external recording.
 */
import type { AcousticTimingEvent } from "@/lib/voice-pcm-player"

export type AcousticAcceptanceManifest = {
  schema: "gravitre.acoustic-acceptance.v1"
  captured_audio_kind: "post_duck_browser_stream"
  started_monotonic_ms: number
  duration_ms: number
  mime_type: string
  audio_sha256: string
  audio_context_sample_rate: number
  observations: Array<AcousticTimingEvent | {
    event: "context_state"
    monotonic_ms: number
    audio_context_s: number
    state: string
  }>
  limits: {
    observations_truncated: boolean
    browser_stream_not_physical_speaker: true
    provider_tts_generation_times_not_measured: true
  }
}

const MAX_OBSERVATIONS = 12000
// A missing MediaRecorder event is an invalid capture, not a measured timing.
const RECORDER_FINALIZE_TIMEOUT_MS = 4000

export function createAcousticAcceptanceCapture(ctx: AudioContext) {
  const output = ctx.createMediaStreamDestination()
  let recorder: MediaRecorder | null = null
  let startedAt: number | null = null
  let records: AcousticAcceptanceManifest["observations"] = []
  let blobs: Blob[] = []
  let truncated = false
  let disposed = false
  let stopping = false
  let finishStop: ((error?: Error) => void) | null = null

  const release = (current: MediaRecorder) => {
    if (recorder !== current) return
    current.ondataavailable = null
    ctx.removeEventListener("statechange", onContextState)
    recorder = null
    startedAt = null
    stopping = false
    records = []
    blobs = []
    truncated = false
  }

  const record = (entry: AcousticAcceptanceManifest["observations"][number]) => {
    if (startedAt === null || stopping) return
    if (records.length >= MAX_OBSERVATIONS) { truncated = true; return }
    records.push(entry)
  }
  const onContextState = () => record({
    event: "context_state",
    monotonic_ms: performance.now(),
    audio_context_s: ctx.currentTime,
    state: ctx.state,
  })

  return {
    /** Connect to VoicePcmPlayerOptions.acceptanceOutputTap. */
    outputTap: output as AudioNode,
    /** Connect to VoicePcmPlayerOptions.onAcousticTiming. */
    onAcousticTiming: (observation: AcousticTimingEvent) => record(observation),
    start() {
      if (disposed) throw new Error("Acoustic capture disposed")
      if (startedAt !== null) throw new Error("Acoustic capture already started")
      if (typeof MediaRecorder === "undefined") throw new Error("MediaRecorder is unavailable")
      const selected = typeof MediaRecorder.isTypeSupported === "function"
        ? ["audio/webm;codecs=opus", "audio/mp4", ""]
            .find((mime) => !mime || MediaRecorder.isTypeSupported(mime))
        : ""
      if (selected === undefined) throw new Error("No supported audio recorder")
      recorder = selected ? new MediaRecorder(output.stream, { mimeType: selected }) : new MediaRecorder(output.stream)
      records = []
      blobs = []
      truncated = false
      const current = recorder
      current.ondataavailable = (event) => {
        if (recorder === current && !disposed && event.data.size) blobs.push(event.data)
      }
      startedAt = performance.now()
      ctx.addEventListener("statechange", onContextState)
      onContextState()
      try {
        current.start(1000)
      } catch (error) {
        release(current)
        throw error
      }
    },
    async stop(): Promise<{ audio: Blob; manifest: AcousticAcceptanceManifest }> {
      const current = recorder
      if (!current || startedAt === null) throw new Error("No active acoustic capture")
      if (stopping) throw new Error("Acoustic capture is already stopping")
      if (current.state === "inactive") {
        release(current)
        throw new Error("Recorder was already stopped")
      }
      const began = startedAt
      const ended = performance.now()
      stopping = true
      ctx.removeEventListener("statechange", onContextState)
      try {
        await new Promise<void>((resolve, reject) => {
          const stopped = () => settle()
          const failed = () => settle(new Error("Acoustic recording failed"))
          const timer = setTimeout(() => settle(new Error("Acoustic recording finalization timed out")), RECORDER_FINALIZE_TIMEOUT_MS)
          const settle = (error?: Error) => {
            if (finishStop !== settle) return
            finishStop = null
            clearTimeout(timer)
            current.removeEventListener("stop", stopped)
            current.removeEventListener("error", failed)
            if (error) reject(error)
            else resolve()
          }
          finishStop = settle
          current.addEventListener("stop", stopped)
          current.addEventListener("error", failed)
          try { current.stop() } catch { failed() }
        })
        if (disposed) throw new Error("Acoustic capture disposed")
        const mime = current.mimeType || "application/octet-stream"
        const audio = new Blob(blobs, { type: mime })
        if (!audio.size) throw new Error("Acoustic recording contains no audio")
        if (!globalThis.crypto?.subtle) throw new Error("Acoustic capture requires a secure browser context")
        const digest = await globalThis.crypto.subtle.digest("SHA-256", await audio.arrayBuffer())
        if (disposed) throw new Error("Acoustic capture disposed")
        const audioSha256 = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("")
        const manifest: AcousticAcceptanceManifest = {
          schema: "gravitre.acoustic-acceptance.v1",
          captured_audio_kind: "post_duck_browser_stream",
          started_monotonic_ms: began,
          duration_ms: Math.max(0, ended - began),
          mime_type: mime,
          audio_sha256: audioSha256,
          audio_context_sample_rate: ctx.sampleRate,
          observations: records.slice(),
          limits: {
            observations_truncated: truncated,
            browser_stream_not_physical_speaker: true,
            provider_tts_generation_times_not_measured: true,
          },
        }
        return { audio, manifest }
      } finally {
        release(current)
      }
    },
    dispose() {
      if (disposed) return
      disposed = true
      finishStop?.(new Error("Acoustic capture disposed"))
      const current = recorder
      if (current) {
        release(current)
        try {
          if (current.state !== "inactive") current.stop()
        } catch {
          // Device tracks must still be stopped even when the recorder fails.
        }
      }
      for (const track of output.stream.getTracks()) track.stop()
    },
  }
}
