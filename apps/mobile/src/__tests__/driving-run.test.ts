import { describe, expect, it, vi } from "vitest"
import type { ActivateResult, AudioSessionBridge, NativeAudioEvent } from "../lib/audio-session"
import type { DrivingSocket, SocketHandlers } from "../lib/driving-session"
import { startDrivingRun } from "../lib/driving-run"
import type { MicCapture, PcmPlayer } from "../lib/pcm"

const flush = () => new Promise((r) => setTimeout(r, 0))

function world(opts: { activate?: ActivateResult[]; mic?: "ok" | "denied"; token?: string | null } = {}) {
  const log: string[] = []
  const sockets: { sent: Array<{ type: string; pcm16_b64?: string }>; closed: number | null; h: SocketHandlers }[] = []
  const open = (_u: string, _h: Record<string, string>, h: SocketHandlers): DrivingSocket => {
    const s = { sent: [] as Array<{ type: string; pcm16_b64?: string }>, closed: null as number | null, h }
    sockets.push(s)
    return { send: (t) => s.sent.push(JSON.parse(t)), close: (c) => { s.closed = c } }
  }
  let native: ((e: NativeAudioEvent) => void) | null = null
  const answers = [...(opts.activate ?? [])]
  const audio: AudioSessionBridge = {
    activate: async () => { log.push("activate"); return answers.shift() ?? { ok: true, route: { output: "car", input: "car" } } },
    deactivate: async () => { log.push("deactivate") },
    listen: async (h) => { native = h; return () => { native = null } },
  }
  const mics: Array<{ frame: (b: string) => void; stopped: boolean }> = []
  const startMic = vi.fn(async (onFrame: (b: string) => void): Promise<MicCapture | null> => {
    log.push("mic")
    if (opts.mic === "denied") return null
    const m = { frame: onFrame, stopped: false }
    mics.push(m)
    return { stop: () => { m.stopped = true; log.push("mic-stop") } }
  })
  let playout: (a: boolean) => void = () => {}
  const played: string[] = []
  const player = (onPlayout: (a: boolean) => void): PcmPlayer => {
    playout = onPlayout
    return {
      enqueue: (a) => { played.push(a.pcm16b64); return true },
      flush: () => { log.push("player-flush") },
      close: () => { log.push("player-close") },
    }
  }
  const states: string[] = []
  const run = startDrivingRun({
    apiBase: "https://api.gravitre.app", token: async () => (opts.token === undefined ? "tok" : opts.token), orgId: "org-a",
    open, audio, startMic, player, onState: (m) => states.push(m.state),
  })
  const server = (f: unknown) => sockets[0].h.onMessage(JSON.stringify(f))
  const frames = () => sockets[0]?.sent.filter((f) => f.type === "audio").map((f) => f.pcm16_b64) ?? []
  return { run, log, sockets, server, frames, mics, startMic, played, playout: (a: boolean) => playout(a), native: (e: NativeAudioEvent) => native?.(e), states }
}

describe("a hands-free drive, behind the gate", () => {
  it("starts listening with no taps: audio session, then ready, then the microphone; frames go out", async () => {
    const w = world()
    const run = await w.run
    expect(w.log).toEqual(["activate"])
    expect(w.startMic).not.toHaveBeenCalled()
    w.server({ type: "session.ready", conversation_id: "c-1" })
    await flush()
    expect(run.machine().state).toBe("listening")
    expect(w.log).toEqual(["activate", "mic"])
    w.mics[0].frame("f1")
    expect(w.frames()).toEqual(["f1"])
  })

  it("plays replies, reports playout to the session, and mute sends nothing while on", async () => {
    const w = world()
    const run = await w.run
    w.server({ type: "session.ready" })
    await flush()
    w.server({ type: "audio", pcm16_b64: "R1", sample_rate: 24000, num_channels: 1, reply_id: 1 })
    expect(w.played).toEqual(["R1"])
    w.playout(true)
    expect(run.machine().state).toBe("speaking")
    w.playout(false)
    expect(run.machine().state).toBe("listening")
    run.setMuted(true)
    w.mics[0].frame("muted")
    run.setMuted(false)
    w.mics[0].frame("f2")
    expect(w.frames()).toEqual(["f2"])
    expect(w.mics[0].stopped).toBe(false)
  })

  it("a call: the microphone is released, nothing from the pause is sent, resume opens a fresh capture", async () => {
    const w = world()
    const run = await w.run
    w.server({ type: "session.ready" })
    await flush()
    w.mics[0].frame("before")
    w.native({ type: "interruption", phase: "began", cause: "call" })
    expect(run.machine()).toMatchObject({ state: "paused", pauseReason: "call" })
    expect(w.mics[0].stopped).toBe(true)
    w.mics[0].frame("during-call")
    expect(await run.resume()).toEqual({ ok: false, reason: "interrupted" })
    expect(w.mics).toHaveLength(1)
    w.native({ type: "interruption", phase: "ended", shouldResume: true })
    await flush()
    expect(run.machine().state).toBe("paused")
    expect(await run.resume()).toEqual({ ok: true })
    await flush()
    expect(w.mics).toHaveLength(2)
    w.mics[1].frame("after")
    w.mics[0].frame("late-from-the-old-capture")
    expect(w.frames()).toEqual(["before", "after"])
  })

  it("no microphone: the drive pauses instead of pretending to listen", async () => {
    const w = world({ mic: "denied" })
    const run = await w.run
    w.server({ type: "session.ready" })
    await flush()
    expect(run.machine()).toMatchObject({ state: "paused", pauseReason: "mic" })
  })

  it("the audio session isn't granted: paused, and the microphone never opens", async () => {
    const w = world({ activate: [{ ok: false, reason: "busy" }] })
    const run = await w.run
    w.server({ type: "session.ready" })
    await flush()
    expect(run.machine()).toMatchObject({ state: "paused", pauseReason: "audio" })
    expect(w.startMic).not.toHaveBeenCalled()
  })

  it("the driver ends it: socket closed normally, microphone, player and audio session released; nothing restarts", async () => {
    const w = world()
    const run = await w.run
    w.server({ type: "session.ready" })
    await flush()
    await run.end()
    expect(w.sockets[0].closed).toBe(1000)
    expect(w.mics[0].stopped).toBe(true)
    expect(w.log).toEqual(expect.arrayContaining(["player-close", "deactivate"]))
    w.mics[0].frame("late")
    w.native({ type: "interruption", phase: "ended", shouldResume: true })
    expect(await run.resume()).toEqual({ ok: false, reason: "ended" })
    expect(w.mics).toHaveLength(1)
    expect(w.frames()).toEqual([])
  })

  it("the server ends it: everything is released the same way", async () => {
    const w = world()
    const run = await w.run
    w.server({ type: "session.ready" })
    await flush()
    w.sockets[0].h.onClose(1011, "server error")
    await flush()
    expect(run.machine()).toMatchObject({ state: "ended", endedBy: "closed" })
    expect(w.mics[0].stopped).toBe(true)
    expect(w.log).toEqual(expect.arrayContaining(["player-close", "deactivate"]))
  })

  it("no token: nothing opens, no audio session, no microphone", async () => {
    const w = world({ token: null })
    const run = await w.run
    expect(run.machine()).toMatchObject({ state: "ended", endedBy: "refused" })
    expect(w.sockets).toHaveLength(0)
    expect(w.log.filter((l) => l === "activate" || l === "mic")).toEqual([])
  })

  it("a microphone that opens after the drive paused is closed again and sends nothing", async () => {
    const w = world()
    let release: (m: MicCapture | null) => void = () => {}
    w.startMic.mockImplementationOnce(() => new Promise((r) => { release = r }))
    const run = await w.run
    w.server({ type: "session.ready" })
    await flush()
    w.native({ type: "interruption", phase: "began", cause: "call" })
    const late = { stop: vi.fn() }
    release(late)
    await flush()
    expect(late.stop).toHaveBeenCalled()
    expect(run.machine().state).toBe("paused")
  })
})
