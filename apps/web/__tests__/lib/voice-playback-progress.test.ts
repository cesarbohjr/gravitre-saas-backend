import { readFileSync } from "node:fs"
import { join } from "node:path"

import { afterEach, describe, expect, it, vi } from "vitest"

import {
  assistantTextKind,
  createPlaybackProgressTracker,
  encodePlaybackProgress,
  isAsideMessage,
  transcriptDisposition,
} from "@/lib/voice-playback-progress"
import {
  createBufferSourcePcmPlayer,
  createWorkletPcmPlayer,
} from "@/lib/voice-pcm-player"

describe("playback progress tracker", () => {
  it("reports played ms per reply on the shared player timeline", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(3, 16000, 16000) // reply 3: 1.0 s
    const mid = t.reports(0.4, { reason: "periodic" })
    expect(mid).toEqual([
      {
        type: "playback.progress",
        reply_id: 3,
        received_ms: 1000,
        played_ms: 400,
        interrupted: false,
        final: false,
        reason: "periodic",
      },
    ])
    // Never claims more than was received.
    expect(t.reports(5, { reason: "periodic" })[0].played_ms).toBe(1000)
  })

  it("starts a newer reply where the older one's audio ends and closes the older once played out", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(1, 8000, 16000) // 0.5 s
    t.noteReceived(2, 16000, 16000) // 1.0 s, queued after reply 1
    const reports = t.reports(0.8, { reason: "periodic" })
    // Reply 1 has played out: its last, cumulative report is final.
    expect(reports.map((r) => [r.reply_id, r.played_ms, r.final])).toEqual([
      [1, 500, true],
      [2, 300, false],
    ])
    expect(t.reports(0.9, { reason: "periodic" }).map((r) => r.reply_id)).toEqual([2])
  })

  it("keeps reporting an older reply that is still playing when a newer one arrives", () => {
    // Audit probe 2026-10-10: reply 1 reported at 100 ms, reply 2 queued while
    // reply 1 had played 500 ms; reply 1 then vanished from every report.
    const t = createPlaybackProgressTracker()
    t.noteReceived(1, 32000, 16000) // 2.0 s
    expect(t.reports(0.1, { reason: "periodic" })[0]).toMatchObject({ reply_id: 1, played_ms: 100 })
    t.noteReceived(2, 16000, 16000) // queued after reply 1, which has played 0.5 s
    const periodic = t.reports(0.5, { reason: "periodic" })
    expect(periodic.map((r) => [r.reply_id, r.played_ms, r.final])).toEqual([
      [1, 500, false],
      [2, 0, false],
    ])
    const cut = t.reports(1.2, { reason: "barge_in", interrupted: true })
    expect(cut.map((r) => [r.reply_id, r.played_ms, r.interrupted, r.final])).toEqual([
      [1, 1200, true, true],
      [2, 0, true, true],
    ])
  })

  it("never evicts an open reply while a closed one can go", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(1, 1600, 16000) // 0.1 s
    for (const id of [2, 3, 4]) t.noteReceived(id, 16000, 16000)
    t.reports(0.2, { reason: "periodic" }) // reply 1 played out: final
    t.noteReceived(5, 16000, 16000)
    const ids = t.reports(0.3, { reason: "periodic" }).map((r) => r.reply_id)
    expect(ids).toEqual([2, 3, 4, 5])
  })

  it("finalises on interruption and does not report the same reply twice", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(4, 16000, 16000)
    const cut = t.reports(0.25, { reason: "interrupted", interrupted: true })
    expect(cut).toHaveLength(1)
    expect(cut[0]).toMatchObject({ reply_id: 4, played_ms: 250, interrupted: true, final: true })
    expect(t.hasOpenReplies()).toBe(false)
    t.reset()
    expect(t.reports(0, { reason: "barge_in", interrupted: true })).toEqual([])
  })

  it("does not recreate a retired interruption after the bounded history rolls over", () => {
    const t = createPlaybackProgressTracker()
    for (const id of [1, 2, 3, 4, 5, 6]) {
      t.noteReceived(id, 1600, 16000)
      expect(t.reports(0.05, { reason: "interrupted", interrupted: true, ensureReplyId: id }))
        .toEqual([expect.objectContaining({ reply_id: id, played_ms: 50, final: true })])
      t.reset()
    }
    expect(t.reports(0, { reason: "interrupted", interrupted: true, ensureReplyId: 1 })).toEqual([])
    // Audio counted by the player but no longer attributable to a reply still
    // occupies its own slot; it must not count for the new reply.
    t.noteReceived(1, 1600, 16000)
    t.noteReceived(7, 1600, 16000)
    expect(t.reports(0.12, { reason: "periodic" })).toEqual([
      expect.objectContaining({ reply_id: 7, played_ms: 20, received_ms: 100 }),
    ])
  })

  it("reports an interrupted reply whose audio never arrived as played 0", () => {
    const t = createPlaybackProgressTracker()
    const reports = t.reports(0, { reason: "interrupted", interrupted: true, ensureReplyId: 7 })
    expect(reports).toEqual([expect.objectContaining({ reply_id: 7, played_ms: 0, received_ms: 0 })])
  })

  it("ignores frames without a reply id and restarts the timeline on reset", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(undefined, 16000, 16000)
    t.noteReceived("2", 16000, 16000)
    expect(t.hasOpenReplies()).toBe(false)
    t.noteReceived(5, 16000, 16000)
    t.reset() // flush: open entries are dropped, the timeline restarts
    t.noteReceived(6, 8000, 16000)
    expect(t.reports(0.2, { reason: "periodic" }).map((r) => [r.reply_id, r.played_ms])).toEqual([[6, 200]])
  })

  it("does not credit unlabelled legacy preroll to a later tagged reply", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(undefined, 8000, 16000) // untagged 500 ms before the reply
    t.noteReceived(5, 16000, 16000)
    expect(t.reports(0.4, { reason: "periodic" })[0]).toMatchObject({
      reply_id: 5, received_ms: 1000, played_ms: 0,
    })
    expect(t.reports(0.65, { reason: "barge_in", interrupted: true })[0]).toMatchObject({
      reply_id: 5, received_ms: 1000, played_ms: 150, final: true,
    })
  })

  it("credits delayed legacy audio only at its position in the rendered stream", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(1, 8000, 16000)
    t.noteReceived(2, 16000, 16000)
    t.noteReceived(1, 8000, 16000) // delayed continuation follows reply 2's buffer
    const reports = t.reports(1, { reason: "periodic" })
    expect(reports.map((r) => [r.reply_id, r.played_ms, r.final])).toEqual([
      [1, 500, false], [2, 500, false],
    ])
    const cut = t.reports(1.75, { reason: "barge_in", interrupted: true })
    expect(cut.map((r) => [r.reply_id, r.played_ms, r.final])).toEqual([
      [1, 750, true], [2, 1000, true],
    ])
  })

  it("does not carry an out-of-budget render observation into later audio", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(1, 8000, 16000)
    expect(t.reports(4, { reason: "periodic" })[0].played_ms).toBe(500)
    t.noteReceived(1, 8000, 16000)
    expect(t.reports(0.5, { reason: "periodic" })[0].played_ms).toBe(500)
  })

  it("keeps accounting conservative when an interleaved legacy stream exceeds its span budget", () => {
    const t = createPlaybackProgressTracker()
    for (let i = 0; i < 160; i++) {
      t.noteReceived(1, 160, 16000)
      t.noteReceived(undefined, 160, 16000)
    }
    t.noteReceived(2, 1600, 16000)
    const cut = t.reports(3.25, { reason: "barge_in", interrupted: true })
    expect(cut.map((r) => [r.reply_id, r.received_ms, r.played_ms])).toEqual([
      [1, 1600, 1280], [2, 100, 50],
    ])
  })

  it("encodes as the JSON message the server routes", () => {
    const t = createPlaybackProgressTracker()
    t.noteReceived(1, 1600, 16000)
    const wire = JSON.parse(encodePlaybackProgress(t.reports(0.1, { reason: "drained" })[0]))
    expect(wire).toMatchObject({ type: "playback.progress", reply_id: 1, played_ms: 100, reason: "drained" })
  })
})

describe("transcript disposition and assistant text kind", () => {
  it("keeps backchannel finals out of the turn path", () => {
    expect(transcriptDisposition({ final: true, backchannel: true })).toBe("backchannel")
    expect(transcriptDisposition({ final: true })).toBe("final")
    expect(transcriptDisposition({ final: false, backchannel: true })).toBe("interim")
    expect(transcriptDisposition({ final: true, backchannel: true, turn_taking: "explain_aside" })).toBe("aside")
    expect(transcriptDisposition({ final: true, turn_taking: "explain_aside" })).toBe("final")
  })

  it("tells aside messages apart", () => {
    expect(isAsideMessage({ type: "assistant_text", aside: true })).toBe(true)
    expect(isAsideMessage({ type: "assistant_text" })).toBe(false)
    expect(isAsideMessage({ aside: "true" })).toBe(false)
  })

  it("treats unlabelled text as answer", () => {
    expect(assistantTextKind({ kind: "filler" })).toBe("filler")
    expect(assistantTextKind({ kind: "progress" })).toBe("progress")
    expect(assistantTextKind({ kind: "answer" })).toBe("answer")
    expect(assistantTextKind({})).toBe("answer")
  })
})

type Port = { onmessage: ((e: MessageEvent) => void) | null; postMessage: (m: unknown) => void }

function fakeWorkletEnv() {
  const posted: unknown[] = []
  const port: Port = { onmessage: null, postMessage: (m) => posted.push(m) }
  class FakeNode {
    port = port
    connect() {}
    disconnect() {}
  }
  vi.stubGlobal("AudioWorkletNode", FakeNode)
  const createGain = () => ({ gain: { value: 1, cancelScheduledValues() {}, setValueAtTime() {}, linearRampToValueAtTime() {} }, connect() {}, disconnect() {} })
  const ctx = { currentTime: 0, sampleRate: 48000, destination: {}, createGain } as unknown as AudioContext & {
    currentTime: number
  }
  const emit = (data: unknown) => port.onmessage?.({ data } as MessageEvent)
  return { ctx, posted, emit }
}

describe("worklet player playedSeconds", () => {
  afterEach(() => vi.unstubAllGlobals())

  it("never turns elapsed time or queued PCM into heard audio", () => {
    const { ctx, emit } = fakeWorkletEnv()
    const player = createWorkletPcmPlayer(ctx)
    player.enqueue(new Int16Array(24000), 24000) // 1.0 s posted
    emit({ type: "active", active: true, seq: 1 })
    emit({ type: "progress", epoch: 0, played: 24000, frame: 48000 }) // 0.5 s at t=1.0
    ctx.currentTime = 1.02
    expect(player.playedSeconds()).toBe(0.5)
    ctx.currentTime = 3
    expect(player.playedSeconds()).toBe(0.5)
    for (const invalid of [NaN, Infinity, -1, 1.5, 1e20]) {
      emit({ type: "progress", epoch: 0, played: invalid })
      expect(player.playedSeconds()).toBe(0.5)
    }
    // An impossible large report must not be converted into a perfectly
    // plausible but false report for every posted frame.
    emit({ type: "progress", epoch: 0, played: 96000, frame: 144000 })
    expect(player.playedSeconds()).toBe(0.5)
    player.enqueue(new Int16Array(24000), 24000)
    expect(player.playedSeconds()).toBe(0.5)
    for (const frame of [undefined, NaN, Infinity, -1, 47999]) {
      emit({ type: "progress", epoch: 0, played: 36000, frame })
      expect(player.playedSeconds()).toBe(0.5)
    }
    emit({ type: "progress", epoch: 0, played: 36000, frame: 144000 })
    expect(player.playedSeconds()).toBe(0.75)
  })

  it("restarts at a flush and ignores progress from the previous epoch", () => {
    const { ctx, emit, posted } = fakeWorkletEnv()
    const player = createWorkletPcmPlayer(ctx)
    player.enqueue(new Int16Array(24000), 24000, 7)
    emit({ type: "progress", epoch: 0, played: 24000, frame: 0 })
    player.flush()
    expect(posted).toContainEqual({ type: "flush", epoch: 1, cancelledThrough: 7 })
    expect(player.playedSeconds()).toBe(0)
    emit({ type: "progress", epoch: 0, played: 48000, frame: 0 }) // stale
    expect(player.playedSeconds()).toBe(0)
    const postsAfterFlush = posted.length
    player.enqueue(new Int16Array(24000), 24000, 7)
    expect(posted).toHaveLength(postsAfterFlush)
    player.enqueue(new Int16Array(24000), 24000, 8)
    expect(posted.at(-1)).toMatchObject({ type: "pcm", epoch: 1, replyId: 8 })
    emit({ type: "progress", epoch: 1, played: 4800, frame: 0 })
    expect(player.playedSeconds()).toBeCloseTo(0.1, 5)
  })
})

function fakeBufferSourceCtx() {
  const starts: number[] = []
  const gain = () => ({
    gain: { value: 1, setValueAtTime() {}, linearRampToValueAtTime() {} },
    connect() {},
    disconnect() {},
  })
  const ctx = {
    currentTime: 0,
    sampleRate: 16000,
    destination: {},
    createGain: gain,
    createBuffer: (_c: number, length: number) => ({ length, copyToChannel() {} }),
    createBufferSource: () => ({
      buffer: null,
      onended: null,
      connect() {},
      start: (at: number) => starts.push(at),
      stop() {},
    }),
  }
  return { ctx: ctx as unknown as AudioContext & { currentTime: number }, starts }
}

describe("buffer-source player playedSeconds", () => {
  it("counts only scheduled audio the clock has passed, and restarts at a flush", () => {
    vi.useFakeTimers()
    try {
      const { ctx, starts } = fakeBufferSourceCtx()
      const player = createBufferSourcePcmPlayer(ctx)
      player.enqueue(new Int16Array(16000), 16000)
      const start = starts[0]
      expect(player.playedSeconds()).toBe(0)
      ctx.currentTime = start + 0.25
      expect(player.playedSeconds()).toBeCloseTo(0.25, 2)
      ctx.currentTime = start + 5 // long past the end: never more than scheduled
      const total = player.playedSeconds()
      expect(total).toBeGreaterThan(0.9)
      expect(total).toBeLessThanOrEqual(1.0001)
      player.flush()
      expect(player.playedSeconds()).toBe(0)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe("duplex hook playback wiring", () => {
  const src = readFileSync(join(__dirname, "../../hooks/use-voice-duplex-session.ts"), "utf8")

  it("returns on a backchannel final before resetting the reply", () => {
    const at = src.indexOf('if (disposition === "backchannel")')
    expect(at).toBeGreaterThan(0)
    const block = src.slice(at, src.indexOf('if (disposition === "final")', at))
    expect(block).toContain("onBackchannel")
    expect(block).toContain("return")
    expect(block).not.toContain("onUserFinal")
    expect(block).not.toContain("assistantTextRef.current = \"\"")
  })

  it("reports the cut position before the player is flushed", () => {
    const serverCut = src.indexOf('sendPlaybackProgress("interrupted"')
    expect(serverCut).toBeGreaterThan(0)
    const bargeIn = src.indexOf('sendPlaybackProgress("barge_in"')
    expect(bargeIn).toBeGreaterThan(0)
    expect(src.indexOf("stopPlayback()", bargeIn)).toBeGreaterThan(bargeIn)
    expect(src.slice(bargeIn, src.indexOf("stopPlayback()", bargeIn))).not.toContain("flush")
  })

  it("only reports when session.ready turns playback-grounded history on", () => {
    expect(src).toContain("playbackReportsEnabledRef.current = msg.playback_grounded_history_v1 === true")
    expect(src).toMatch(/if \(!playbackReportsEnabledRef\.current \|\| orchestrationRef\.current !== "pipecat"\) return/)
  })
})
