/// <reference types="vite/client" />
import { describe, expect, it, vi } from "vitest"
import { createAudioSessionController, readNativeEvent, type ActivateResult, type AudioSessionBridge, type NativeAudioEvent } from "../lib/audio-session"
import { startDrivingSession, type DrivingSocket, type SocketHandlers } from "../lib/driving-session"

const NATIVE = import.meta.glob(
  ["../../src-tauri/plugins/audio-session/**/*.{swift,kt,rs,toml,xml}", "../../src-tauri/Info.ios.plist", "../../src-tauri/capabilities/default.json", "../../src-tauri/src/lib.rs"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>
const file = (suffix: string) => {
  const k = Object.keys(NATIVE).find((p) => p.endsWith(suffix))
  if (!k) throw new Error(`missing ${suffix}`)
  return NATIVE[k]
}

const CAR = { output: "car", input: "car" } as const

/** The native plugin as the page sees it: queued activation answers, and events the test plays. */
function fakeBridge(answers: Array<ActivateResult | Promise<ActivateResult>> = []) {
  let handler: ((e: NativeAudioEvent) => void) | null = null
  const all: Array<(e: NativeAudioEvent) => void> = []
  const calls: string[] = []
  const bridge: AudioSessionBridge = {
    activate: vi.fn(async (): Promise<ActivateResult> => { calls.push("activate"); return answers.length ? await answers.shift()! : { ok: true, route: CAR } }),
    deactivate: vi.fn(async () => { calls.push("deactivate") }),
    listen: vi.fn(async (h) => { calls.push("listen"); handler = h; all.push(h); return () => { calls.push("unlisten"); handler = null } }),
  }
  // emitTo: a native listener that still fires after the page stopped listening (a late OS callback).
  return { bridge, calls, emit: (e: NativeAudioEvent) => handler?.(e), emitTo: (i: number, e: NativeAudioEvent) => all[i]?.(e), listening: () => handler !== null }
}

async function drive(answers?: Array<ActivateResult | Promise<ActivateResult>>) {
  const sockets: { sent: unknown[]; h: SocketHandlers }[] = []
  const open = (_u: string, _h: Record<string, string>, h: SocketHandlers): DrivingSocket => {
    const s = { sent: [] as unknown[], h }
    sockets.push(s)
    return { send: (t) => s.sent.push(JSON.parse(t)), close: () => {} }
  }
  const onFlush = vi.fn()
  const s = await startDrivingSession({ apiBase: "https://api.gravitre.test", token: async () => "tok", orgId: "org-a", open, onState: () => {}, onAudio: () => {}, onFlush })
  sockets[0].h.onMessage(JSON.stringify({ type: "session.ready", conversation_id: "c-1" }))
  const native = fakeBridge(answers)
  const onRoute = vi.fn()
  const audio = createAudioSessionController(native.bridge, s, { onRoute })
  const frames = () => sockets[0].sent.map((f) => (f as { pcm16_b64: string }).pcm16_b64)
  return { s, native, audio, onFlush, onRoute, frames, server: (f: unknown) => sockets[0].h.onMessage(JSON.stringify(f)) }
}

describe("audio session plugin: events from the native side", () => {
  it("accepts only the published event shapes", () => {
    expect(readNativeEvent({ type: "interruption", phase: "began", cause: "call" })).toEqual({ type: "interruption", phase: "began", cause: "call" })
    expect(readNativeEvent({ type: "interruption", phase: "ended", shouldResume: true })).toEqual({ type: "interruption", phase: "ended", shouldResume: true })
    expect(readNativeEvent({ type: "interruption", phase: "ended" })).toEqual({ type: "interruption", phase: "ended", shouldResume: false })
    expect(readNativeEvent({ type: "route", change: "lost", route: { output: "speaker" } })).toEqual({ type: "route", change: "lost", route: { output: "speaker", input: null } })
    expect(readNativeEvent({ type: "reset" })).toEqual({ type: "reset" })
    for (const bad of [
      null, "began", {}, { type: "interruption", phase: "began", cause: "siri" }, { type: "interruption", phase: "paused" },
      { type: "route", change: "lost" }, { type: "route", change: "lost", route: { output: "hdmi" } },
      { type: "route", change: "gone", route: CAR }, { type: "route", change: "added", route: { output: "car", input: 3 } }, { type: "volume" },
    ]) expect(readNativeEvent(bad)).toBeNull()
  })
})

describe("audio session plugin: the Driving session it pauses and resumes", () => {
  it("listens only once the session is held, and holds it only after listening for events", async () => {
    const { s, native, audio, frames } = await drive()
    expect(s.sendAudio("early")).toBe(false)
    expect(await audio.start()).toEqual({ ok: true, route: CAR })
    expect(native.calls).toEqual(["listen", "activate"])
    expect(s.machine().state).toBe("listening")
    expect(audio.route()).toEqual(CAR)
    expect(s.sendAudio("a1")).toBe(true)
    expect(frames()).toEqual(["a1"])
  })

  it("no microphone permission or a busy audio system: paused, never listening", async () => {
    const denied = await drive([{ ok: false, reason: "mic_denied" }])
    expect(await denied.audio.start()).toEqual({ ok: false, reason: "mic_denied" })
    expect(denied.s.machine()).toMatchObject({ state: "paused", pauseReason: "mic" })
    expect(denied.s.sendAudio("x")).toBe(false)

    const busy = await drive([{ ok: false, reason: "busy" }])
    await busy.audio.start()
    expect(busy.s.machine()).toMatchObject({ state: "paused", pauseReason: "audio" })
    expect(busy.frames()).toEqual([])
  })

  it("a call mid-answer: pauses, flushes, releases the session; no auto-resume; nothing captured meanwhile is sent later", async () => {
    const { s, native, audio, onFlush, frames, server } = await drive()
    await audio.start()
    s.sendAudio("before")
    server({ label: "rtvi-ai", type: "bot-started-speaking" })
    expect(s.machine().state).toBe("speaking")

    native.emit({ type: "interruption", phase: "began", cause: "call" })
    expect(s.machine()).toMatchObject({ state: "paused", pauseReason: "call" })
    expect(onFlush).toHaveBeenCalled()
    await Promise.resolve()
    expect(native.calls.at(-1)).toBe("deactivate")
    expect(s.sendAudio("during-call")).toBe(false)

    // The call ends and the system says audio may resume: Driving still waits for the driver.
    native.emit({ type: "interruption", phase: "ended", shouldResume: true })
    expect(s.machine().state).toBe("paused")
    expect(audio.mayResume()).toBe(true)
    expect(native.calls.filter((c) => c === "activate")).toHaveLength(1)

    expect(await audio.resume()).toEqual({ ok: true })
    expect(native.calls.filter((c) => c === "activate")).toHaveLength(2)
    expect(s.machine().state).toBe("listening")
    expect(audio.mayResume()).toBe(false)
    s.sendAudio("after")
    expect(frames()).toEqual(["before", "after"])
  })

  it("resume is refused while the interruption is still on, and when the session can't be held again", async () => {
    const { s, native, audio } = await drive([{ ok: true, route: CAR }, { ok: false, reason: "busy" }])
    await audio.start()
    native.emit({ type: "interruption", phase: "began", cause: "other" })
    expect(s.machine()).toMatchObject({ state: "paused", pauseReason: "audio" })
    expect(await audio.resume()).toEqual({ ok: false, reason: "interrupted" })
    expect(native.calls.filter((c) => c === "activate")).toHaveLength(1)

    native.emit({ type: "interruption", phase: "ended", shouldResume: false })
    expect(await audio.resume()).toEqual({ ok: false, reason: "busy" })
    expect(s.machine().state).toBe("paused")
    expect(s.sendAudio("x")).toBe(false)
  })

  it("a Siri or microphone interruption pauses with its own reason", async () => {
    const { s, native, audio } = await drive()
    await audio.start()
    native.emit({ type: "interruption", phase: "began", cause: "mic" })
    expect(s.machine()).toMatchObject({ state: "paused", pauseReason: "mic" })
  })

  it("the car or headset going away pauses and releases; a new device only updates the route", async () => {
    const { s, native, audio, onRoute } = await drive()
    await audio.start()
    native.emit({ type: "route", change: "added", route: { output: "bluetooth", input: "bluetooth" } })
    expect(s.machine().state).toBe("listening")
    expect(onRoute).toHaveBeenLastCalledWith({ output: "bluetooth", input: "bluetooth" })
    native.emit({ type: "route", change: "lost", route: { output: "speaker", input: "phone" } })
    expect(s.machine()).toMatchObject({ state: "paused", pauseReason: "audio" })
    await Promise.resolve()
    expect(native.calls.at(-1)).toBe("deactivate")
    expect(audio.route()).toEqual({ output: "speaker", input: "phone" })
    expect(s.sendAudio("x")).toBe(false)
  })

  it("an audio services reset pauses; resume holds a new session", async () => {
    const { s, native, audio } = await drive()
    await audio.start()
    native.emit({ type: "reset" })
    expect(s.machine()).toMatchObject({ state: "paused", pauseReason: "audio" })
    expect(await audio.resume()).toEqual({ ok: true })
    expect(s.machine().state).toBe("listening")
  })

  it("ending the drive releases the session; later events and a late activation change nothing", async () => {
    let grant: (r: ActivateResult) => void = () => {}
    const { s, native, audio } = await drive([new Promise<ActivateResult>((r) => { grant = r })])
    const starting = audio.start()
    await Promise.resolve(); await Promise.resolve()
    s.end()
    await audio.end()
    expect(native.calls).toContain("unlisten")
    grant({ ok: true, route: CAR })
    expect((await starting).ok).toBe(false)
    // What the system granted after the end is given back, and nothing listens.
    expect(native.calls.at(-1)).toBe("deactivate")
    expect(native.calls.filter((c) => c === "deactivate").length).toBeGreaterThanOrEqual(2)
    expect(s.machine().state).toBe("ended")
    native.emit({ type: "interruption", phase: "began", cause: "call" })
    expect(s.machine().state).toBe("ended")
    expect(await audio.resume()).toEqual({ ok: false, reason: "ended" })
  })

  it("Driving doesn't listen while the system is still deciding whether to grant the session", async () => {
    let grant: (r: ActivateResult) => void = () => {}
    const { s, audio } = await drive([new Promise<ActivateResult>((r) => { grant = r })])
    const starting = audio.start()
    await Promise.resolve(); await Promise.resolve()
    expect(s.machine().state).toBe("connecting")
    expect(s.sendAudio("too-early")).toBe(false)
    grant({ ok: true, route: CAR })
    await starting
    expect(s.machine().state).toBe("listening")
  })

  it("a late callback from an earlier start can't pause the current one", async () => {
    const { s, native, audio } = await drive()
    await audio.start()
    await audio.start()
    native.emitTo(0, { type: "interruption", phase: "began", cause: "call" })
    native.emitTo(0, { type: "route", change: "lost", route: { output: "speaker", input: "phone" } })
    expect(s.machine().state).toBe("listening")
    native.emitTo(1, { type: "interruption", phase: "began", cause: "call" })
    expect(s.machine()).toMatchObject({ state: "paused", pauseReason: "call" })
  })

  it("resume does nothing when the drive isn't paused", async () => {
    const { native, audio } = await drive()
    await audio.start()
    expect(await audio.resume()).toEqual({ ok: false, reason: "not_paused" })
    expect(native.calls.filter((c) => c === "activate")).toHaveLength(1)
  })
})

describe("audio session plugin: native code (read here; built and run only on a Mac or with the Android SDK)", () => {
  it("iOS: playAndRecord, voiceChat and Bluetooth hands-free; released for others; no background audio (D6)", () => {
    const swift = file("AudioSessionPlugin.swift")
    expect(swift).toMatch(/setCategory\(\.playAndRecord, mode: \.voiceChat, options: \[\.allowBluetooth, \.defaultToSpeaker\]\)/)
    expect(swift).toMatch(/setActive\(false, options: \.notifyOthersOnDeactivation\)/)
    expect(swift).toMatch(/interruptionNotification/)
    expect(swift).toMatch(/routeChangeNotification/)
    expect(swift).toMatch(/mediaServicesWereResetNotification/)
    expect(swift).toMatch(/@_cdecl\("init_plugin_gravitre_audio_session"\)/)
    expect(swift).not.toMatch(/AVAudioRecorder|AVAudioFile|write\(to:/)
    expect(file("Info.ios.plist")).not.toMatch(/UIBackgroundModes/)
  })

  it("Android: voice-communication focus, released on deactivate; install-time permissions only", () => {
    const kt = file("AudioSessionPlugin.kt")
    expect(kt).toMatch(/USAGE_VOICE_COMMUNICATION/)
    expect(kt).toMatch(/AUDIOFOCUS_GAIN_TRANSIENT/)
    expect(kt).toMatch(/abandonAudioFocusRequest/)
    expect(kt).toMatch(/clearCommunicationDevice/)
    expect(kt).toMatch(/ACTION_AUDIO_BECOMING_NOISY/)
    expect(kt).not.toMatch(/AudioRecord\b|MediaRecorder|FileOutputStream/)
    const manifest = file("audio-session/android/src/main/AndroidManifest.xml")
    expect(manifest.match(/uses-permission android:name="([^"]+)"/g)).toEqual([
      'uses-permission android:name="android.permission.MODIFY_AUDIO_SETTINGS"',
      'uses-permission android:name="android.permission.BLUETOOTH"',
    ])
  })

  it("the page can call only activate and deactivate, and the app registers and allows the plugin", () => {
    expect(file("audio-session/build.rs")).toMatch(/const COMMANDS: &\[&str\] = &\["activate", "deactivate"\];/)
    expect(file("audio-session/permissions/default.toml")).toMatch(/permissions = \["allow-activate", "allow-deactivate"\]/)
    expect(JSON.parse(file("capabilities/default.json")).permissions).toContain("gravitre-audio-session:default")
    expect(file("src-tauri/src/lib.rs")).toMatch(/\.plugin\(tauri_plugin_gravitre_audio_session::init\(\)\)/)
  })

  it("behind the gate: nothing in the app imports the controller yet", () => {
    const app = import.meta.glob(["../App.tsx", "../main.tsx", "../screens/*.tsx"], { query: "?raw", import: "default", eager: true }) as Record<string, string>
    for (const [f, src] of Object.entries(app)) expect(src, f).not.toMatch(/audio-session/)
  })
})
