import { afterEach, describe, expect, it, vi } from "vitest"
import { createAcousticAcceptanceCapture } from "@/lib/voice-acoustic-acceptance"

describe("explicit local acoustic acceptance capture", () => {
  afterEach(() => vi.unstubAllGlobals())

  it("records post-duck output and timing only after explicit start", async () => {
    const stopTrack = vi.fn()
    const stream = { getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream
    const stateListeners = new Set<() => void>()
    const ctx = {
      currentTime: 0.4, sampleRate: 48000, state: "running",
      createMediaStreamDestination: () => ({ stream }),
      addEventListener: (_type: string, callback: () => void) => stateListeners.add(callback),
      removeEventListener: (_type: string, callback: () => void) => stateListeners.delete(callback),
    } as unknown as AudioContext

    class Recorder {
      static isTypeSupported = (mime: string) => mime === "audio/webm;codecs=opus"
      mimeType = "audio/webm;codecs=opus"
      state: RecordingState = "inactive"
      ondataavailable: ((event: { data: Blob }) => void) | null = null
      private listeners: Record<string, Array<() => void>> = {}
      constructor(_stream: MediaStream, _options?: MediaRecorderOptions) {}
      start() { this.state = "recording" }
      addEventListener(type: string, callback: () => void) {
        ;(this.listeners[type] ??= []).push(callback)
      }
      removeEventListener(type: string, callback: () => void) {
        this.listeners[type] = (this.listeners[type] ?? []).filter((item) => item !== callback)
      }
      stop() {
        this.state = "inactive"
        this.ondataavailable?.({ data: new Blob(["acoustic fixture"]) })
        for (const listener of this.listeners.stop ?? []) listener()
      }
    }
    vi.stubGlobal("MediaRecorder", Recorder)
    const capture = createAcousticAcceptanceCapture(ctx)
    // No implicit recorder activity or observations.
    capture.onAcousticTiming({ event: "duck", monotonic_ms: 1, audio_context_s: 0.1 })
    capture.start()
    capture.onAcousticTiming({ event: "pcm_enqueue", monotonic_ms: 10, audio_context_s: 0.4, pcm_frames: 960, pcm_sample_rate: 24000 })
    capture.onAcousticTiming({ event: "duck", monotonic_ms: 20, audio_context_s: 0.42 })
    const { audio, manifest } = await capture.stop()
    expect(audio.size).toBeGreaterThan(0)
    expect(manifest.audio_sha256).toBe("2342d4a5767f7bd96405dfb109791c6d386482907fd023a34de1770f4939f1fd")
    expect(manifest.captured_audio_kind).toBe("post_duck_browser_stream")
    expect(manifest.observations.map((event) => event.event)).toEqual(["context_state", "pcm_enqueue", "duck"])
    expect(manifest.limits.browser_stream_not_physical_speaker).toBe(true)
    expect(manifest.limits.provider_tts_generation_times_not_measured).toBe(true)
    expect(stateListeners.size).toBe(0)
    capture.dispose()
    expect(stopTrack).toHaveBeenCalled()
  })

  it("does not silently restart an active recording", () => {
    const ctx = {
      currentTime: 0, sampleRate: 48000, state: "running",
      createMediaStreamDestination: () => ({ stream: { getTracks: () => [] } }),
      addEventListener() {}, removeEventListener() {},
    } as unknown as AudioContext
    class Recorder {
      static isTypeSupported = () => true
      state: RecordingState = "inactive"
      ondataavailable = null
      constructor(_stream: MediaStream, _opts?: MediaRecorderOptions) {}
      start() { this.state = "recording" }
      stop() { this.state = "inactive" }
    }
    vi.stubGlobal("MediaRecorder", Recorder)
    const capture = createAcousticAcceptanceCapture(ctx)
    capture.start()
    expect(() => capture.start()).toThrow("already started")
    capture.dispose()
  })
})

describe("acoustic capture evidence lifecycle", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  function interruptedRecorder() {
    const instances: Recorder[] = []
    class Recorder extends EventTarget {
      static isTypeSupported = () => true
      state: RecordingState = "inactive"
      mimeType = "audio/webm"
      ondataavailable: ((event: { data: Blob }) => void) | null = null
      constructor() { super(); instances.push(this) }
      start() { this.state = "recording" }
      stop() { this.state = "inactive" }
    }
    vi.stubGlobal("MediaRecorder", Recorder)
    const ctx = {
      sampleRate: 48000, state: "running", currentTime: 0,
      createMediaStreamDestination: () => ({ stream: { getTracks: () => [] } }),
      addEventListener() {}, removeEventListener() {},
    } as unknown as AudioContext
    return { capture: createAcousticAcceptanceCapture(ctx), instances }
  }

  it("clears an errored recording before the next explicit capture", async () => {
    const { capture, instances } = interruptedRecorder()
    capture.start()
    const firstStop = capture.stop()
    instances[0].dispatchEvent(new Event("error"))
    await expect(firstStop).rejects.toThrow("recording failed")
    expect(() => capture.start()).not.toThrow()
    const next = capture.stop()
    instances[1].ondataavailable?.({ data: new Blob(["new capture"]) })
    instances[1].dispatchEvent(new Event("stop"))
    expect((await next).audio.size).toBe(11)
    capture.dispose()
  })

  it("fails closed when the browser never finalizes the recording", async () => {
    vi.useFakeTimers()
    const { capture } = interruptedRecorder()
    capture.start()
    const result = expect(capture.stop()).rejects.toThrow("finalization timed out")
    await vi.advanceTimersByTimeAsync(5000)
    await result
    expect(() => capture.start()).not.toThrow()
    capture.dispose()
  })

  it("does not export empty audio or let a second stop replace the first", async () => {
    const { capture, instances } = interruptedRecorder()
    capture.start()
    const result = expect(capture.stop()).rejects.toThrow("contains no audio")
    instances[0].dispatchEvent(new Event("stop"))
    await expect(capture.stop()).rejects.toThrow("already stopping")
    await result
    expect(() => capture.start()).not.toThrow()
    capture.dispose()
  })

  it("cancels the outstanding stop if the session is disposed", async () => {
    const { capture } = interruptedRecorder()
    capture.start()
    const result = expect(capture.stop()).rejects.toThrow("capture disposed")
    capture.dispose()
    await result
    expect(() => capture.start()).toThrow("capture disposed")
  })
})
