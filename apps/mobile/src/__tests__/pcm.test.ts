import { describe, expect, it, vi } from "vitest"
import { base64ToFloat, createFramer, createPcmPlayer, downsampleToPcm16, FRAME_SAMPLES, pcm16ToBase64, startMicCapture } from "../lib/pcm"

describe("Driving audio: PCM frames in the contract's shape", () => {
  it("downsamples 48 kHz floats to 16 kHz PCM16, clipping and averaging", () => {
    const input = new Float32Array(48).fill(0.5)
    input.set([1, 1, 1], 0)
    input.set([-2, -2, -2], 3)
    const out = downsampleToPcm16(input, 48000)
    expect(out.length).toBe(16)
    expect(out[0]).toBe(0x7fff)
    expect(out[1]).toBe(-0x8000)
    expect(out[2]).toBe(Math.round(0.5 * 0x7fff))
    expect(() => downsampleToPcm16(input, 8000)).toThrow()
    expect(() => downsampleToPcm16(input, 0)).toThrow()
  })

  it("base64 round-trip, little-endian; rejects odd byte counts and bad base64", () => {
    const pcm = new Int16Array([0, 1, -1, 0x7fff, -0x8000])
    const b64 = pcm16ToBase64(pcm)
    expect(atob(b64).length).toBe(10)
    expect(atob(b64).charCodeAt(2)).toBe(1)
    const back = base64ToFloat(b64)!
    expect(back[3]).toBe(1)
    expect(back[4]).toBe(-1)
    expect(base64ToFloat(btoa("abc"))).toBeNull()
    expect(base64ToFloat("%%%")).toBeNull()
  })

  it("sends whole 20 ms frames only; a partial frame is dropped on reset, never sent later", () => {
    const sent: string[] = []
    const f = createFramer((b) => sent.push(b))
    f.push(new Int16Array(FRAME_SAMPLES - 1))
    expect(sent).toEqual([])
    f.push(new Int16Array(FRAME_SAMPLES + 1))
    expect(sent).toHaveLength(2)
    expect(atob(sent[0]).length).toBe(FRAME_SAMPLES * 2)
    f.push(new Int16Array(10))
    f.reset()
    f.push(new Int16Array(FRAME_SAMPLES - 10))
    expect(sent).toHaveLength(2)
  })
})

function fakeContext(rate = 48000) {
  const sources: Array<{ start: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn>; onended: (() => void) | null; at?: number }> = []
  let node: { onaudioprocess: ((e: unknown) => void) | null; connect: () => void; disconnect: () => void } | null = null
  const ctx = {
    sampleRate: rate,
    currentTime: 10,
    destination: {},
    close: vi.fn(async () => {}),
    resume: vi.fn(async () => {}),
    createBuffer: (_c: number, len: number) => { const data = new Float32Array(len); return { getChannelData: () => data, length: len } },
    createBufferSource: () => {
      const s = { buffer: null, connect: vi.fn(), onended: null as (() => void) | null, start: vi.fn((at: number) => { s.at = at }), stop: vi.fn(), at: undefined as number | undefined }
      sources.push(s)
      return s
    },
    createMediaStreamSource: () => ({ connect: vi.fn(), disconnect: vi.fn() }),
    createScriptProcessor: () => { node = { onaudioprocess: null, connect: vi.fn(), disconnect: vi.fn() }; return node },
  }
  return { ctx, sources, node: () => node!, process: (samples: Float32Array) => node!.onaudioprocess?.({ inputBuffer: { getChannelData: () => samples } }) }
}

function fakeStream() {
  const track = { stop: vi.fn() }
  return { track, stream: { getTracks: () => [track] } as unknown as MediaStream }
}

describe("Driving audio: microphone capture", () => {
  it("sends 16 kHz frames while running; stop releases the microphone and sends nothing more", async () => {
    const f = fakeContext()
    const { track, stream } = fakeStream()
    const frames: string[] = []
    const gum = vi.fn(async (_c: MediaStreamConstraints) => stream)
    const cap = await startMicCapture({ getUserMedia: gum, context: () => f.ctx as never, onFrame: (b) => frames.push(b) })
    expect(cap).not.toBeNull()
    expect(gum.mock.calls[0][0]).toMatchObject({ audio: { channelCount: 1, echoCancellation: true } })
    f.process(new Float32Array(4096))
    expect(frames).toHaveLength(4) // 4096 @48k → 1365 @16k → 4 whole frames
    const late = f.node().onaudioprocess!
    cap!.stop()
    // A callback the audio thread had already dispatched still sends nothing.
    late({ inputBuffer: { getChannelData: () => new Float32Array(4096) } })
    expect(track.stop).toHaveBeenCalled()
    expect(f.ctx.close).toHaveBeenCalled()
    f.process(new Float32Array(4096))
    expect(frames).toHaveLength(4)
  })

  it("no permission: nothing opened; a context that can't capture releases the microphone", async () => {
    const frames: string[] = []
    expect(await startMicCapture({ getUserMedia: async () => { throw new Error("NotAllowedError") }, context: () => fakeContext().ctx as never, onFrame: (b) => frames.push(b) })).toBeNull()
    const { track, stream } = fakeStream()
    const broken = { ...fakeContext().ctx, createScriptProcessor: undefined }
    expect(await startMicCapture({ getUserMedia: async () => stream, context: () => broken as never, onFrame: () => {} })).toBeNull()
    expect(track.stop).toHaveBeenCalled()
  })
})

describe("Driving audio: reply playback", () => {
  const reply = (n: number, rate = 24000) => ({ pcm16b64: pcm16ToBase64(new Int16Array(n)), sampleRate: rate, channels: 1 })

  it("plays back to back and reports playout start once and its end when drained", () => {
    const f = fakeContext()
    const playout = vi.fn()
    const p = createPcmPlayer(() => f.ctx as never, playout)
    expect(p.enqueue(reply(2400))).toBe(true)
    expect(p.enqueue(reply(2400))).toBe(true)
    expect(f.sources.map((s) => s.at)).toEqual([10, 10.1])
    expect(playout.mock.calls).toEqual([[true]])
    f.sources[0].onended!()
    expect(playout.mock.calls).toEqual([[true]])
    f.sources[1].onended!()
    expect(playout.mock.calls).toEqual([[true], [false]])
  })

  it("flush stops everything queued, says playout ended, and a stopped source's late end changes nothing", () => {
    const f = fakeContext()
    const playout = vi.fn()
    const p = createPcmPlayer(() => f.ctx as never, playout)
    p.enqueue(reply(2400)); p.enqueue(reply(2400))
    const first = f.sources[0]
    const lateEnd = first.onended!
    p.flush()
    lateEnd()
    expect(f.sources.every((s) => s.stop.mock.calls.length === 1)).toBe(true)
    expect(playout.mock.calls).toEqual([[true], [false]])
    expect(first.onended).toBeNull()
    p.flush()
    expect(playout.mock.calls).toHaveLength(2)
    // After a flush the next reply starts now, not after what was dropped.
    p.enqueue(reply(2400))
    expect(f.sources[2].at).toBe(10)
  })

  it("refuses audio it can't play correctly: stereo, odd rates, broken data", () => {
    const f = fakeContext()
    const p = createPcmPlayer(() => f.ctx as never, () => {})
    expect(p.enqueue({ ...reply(10), channels: 2 })).toBe(false)
    expect(p.enqueue(reply(10, 96000))).toBe(false)
    expect(p.enqueue({ pcm16b64: btoa("abc"), sampleRate: 24000, channels: 1 })).toBe(false)
    expect(p.enqueue({ pcm16b64: "", sampleRate: 24000, channels: 1 })).toBe(false)
    expect(f.sources).toHaveLength(0)
  })
})
