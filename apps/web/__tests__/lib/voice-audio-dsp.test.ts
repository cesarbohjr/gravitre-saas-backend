import { afterAll, beforeAll, describe, expect, it } from "vitest"
import {
  PcmPlayoutQueue,
  StreamingResampler,
  floatArrayToInt16,
  floatToInt16,
  int16ArrayToFloat,
} from "@/public/voice-worklets/voice-dsp.js"
import { base64ToPcm16, createPcm16StreamDecoder, pcm16ToBase64 } from "@/lib/pipecat-voice-client"
import { PCM_WORKLET_CANDIDATE_LEAD_S, PCM_WORKLET_CANDIDATE_MAX_LEAD_S, PCM_WORKLET_READY_S } from "@/lib/voice-pcm-player"

function tone(freq: number, rate: number, n: number, amp = 0.5, phase0 = 0): Float32Array {
  const out = new Float32Array(n)
  for (let i = 0; i < n; i++) out[i] = amp * Math.sin(2 * Math.PI * freq * (i / rate) + phase0)
  return out
}

function rms(x: Float32Array, from = 0, to = x.length): number {
  let s = 0
  for (let i = from; i < to; i++) s += x[i] * x[i]
  return Math.sqrt(s / Math.max(1, to - from))
}

function concat(parts: Float32Array[]): Float32Array {
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0))
  let o = 0
  for (const p of parts) {
    out.set(p, o)
    o += p.length
  }
  return out
}

function maxJump(x: Float32Array, from = 1, to = x.length): number {
  let m = 0
  for (let i = Math.max(1, from); i < to; i++) m = Math.max(m, Math.abs(x[i] - x[i - 1]))
  return m
}

function resampleInBlocks(r: StreamingResampler, input: Float32Array, block: number): Float32Array {
  const parts: Float32Array[] = []
  for (let i = 0; i < input.length; i += block) parts.push(r.process(input.subarray(i, i + block)))
  parts.push(r.flush())
  return concat(parts)
}

describe("PCM16 conversion", () => {
  it("clamps instead of wrapping on overflow", () => {
    expect(floatToInt16(1)).toBe(32767)
    expect(floatToInt16(1.7)).toBe(32767)
    expect(floatToInt16(-1)).toBe(-32768)
    expect(floatToInt16(-3)).toBe(-32768)
    expect(floatToInt16(Number.NaN)).toBe(0)
    // Gain pushes past full scale: still clamped, never sign-flipped.
    const out = floatArrayToInt16(new Float32Array([0.9, -0.9]), 1.5)
    expect(Array.from(out)).toEqual([32767, -32768])
  })

  it("round-trips int16 through float", () => {
    const pcm = new Int16Array([0, 1, -1, 32767, -32768, 12345])
    const back = floatArrayToInt16(int16ArrayToFloat(pcm))
    // Positive full scale maps 32767/32768 -> *32767, within one LSB.
    for (let i = 0; i < pcm.length; i++) expect(Math.abs(back[i] - pcm[i])).toBeLessThanOrEqual(1)
  })

  it("decodes little-endian bytes", () => {
    const b64 = btoa(String.fromCharCode(0x01, 0x80, 0xff, 0x7f))
    expect(Array.from(base64ToPcm16(b64))).toEqual([-32767, 32767])
  })
})

describe("PCM16 stream decoder", () => {
  const source = floatArrayToInt16(tone(440, 24000, 2400))
  const bytes = new Uint8Array(source.buffer)
  // Odd split points: every message boundary falls inside a sample.
  const splits = [1, 961, 1921, 3843, 4801]
  const messages: string[] = []
  let prev = 0
  for (const at of [...splits, bytes.length]) {
    messages.push(btoa(String.fromCharCode(...bytes.subarray(prev, at))))
    prev = at
  }

  it("reassembles samples split across messages", () => {
    const decoder = createPcm16StreamDecoder()
    const parts = messages.map((m) => decoder.decode(m))
    const out = new Int16Array(parts.reduce((n, p) => n + p.length, 0))
    let o = 0
    for (const p of parts) {
      out.set(p, o)
      o += p.length
    }
    expect(Array.from(out)).toEqual(Array.from(source))
  })

  it("documents the old per-message decode corrupting everything after an odd boundary", () => {
    const parts = messages.map((m) => base64ToPcm16(m))
    const total = parts.reduce((n, p) => n + p.length, 0)
    expect(total).toBeLessThan(source.length)
    // The second message starts on the high byte of a sample: garbage.
    const second = parts[1]
    let wrong = 0
    for (let i = 0; i < second.length; i++) if (Math.abs(second[i] - source[i + 1]) > 256) wrong += 1
    expect(wrong).toBeGreaterThan(second.length * 0.5)
  })

  it("reset drops a pending half sample", () => {
    const decoder = createPcm16StreamDecoder()
    decoder.decode(btoa(String.fromCharCode(0x34)))
    decoder.reset()
    expect(Array.from(decoder.decode(pcm16ToBase64(new Int16Array([7]))))).toEqual([7])
  })
})

describe("StreamingResampler", () => {
  for (const inRate of [48000, 44100]) {
    it(`${inRate} -> 16000 keeps speech and rejects what would alias`, () => {
      const n = inRate // 1 s
      const pass = resampleInBlocks(new StreamingResampler(inRate, 16000), tone(1000, inRate, n), 4096)
      expect(pass.length).toBeGreaterThanOrEqual(15999)
      expect(pass.length).toBeLessThanOrEqual(16001)
      // 0.5 amplitude sine -> rms 0.3536
      expect(rms(pass, 800, 15000)).toBeCloseTo(0.3536, 2)

      // 13 kHz would fold to 3 kHz with plain decimation (the old capture path).
      const stop = resampleInBlocks(new StreamingResampler(inRate, 16000), tone(13000, inRate, n), 4096)
      const attenuationDb = 20 * Math.log10(rms(stop, 800, 15000) / 0.3536)
      expect(attenuationDb).toBeLessThan(-50)

      // Reference: what the old decimation did with the same 13 kHz tone.
      const ratio = inRate / 16000
      const naive = new Float32Array(Math.floor(n / ratio))
      const src = tone(13000, inRate, n)
      for (let i = 0; i < naive.length; i++) naive[i] = src[Math.floor(i * ratio)]
      expect(20 * Math.log10(rms(naive) / 0.3536)).toBeGreaterThan(-3)
    })
  }

  it("is block-size invariant (no state lost at block edges)", () => {
    const input = tone(700, 44100, 44100)
    const whole = resampleInBlocks(new StreamingResampler(44100, 16000), input, input.length)
    const blocks = resampleInBlocks(new StreamingResampler(44100, 16000), input, 4096)
    const odd = resampleInBlocks(new StreamingResampler(44100, 16000), input, 127)
    expect(blocks.length).toBe(whole.length)
    expect(odd.length).toBe(whole.length)
    for (let i = 0; i < whole.length; i++) {
      expect(Math.abs(blocks[i] - whole[i])).toBeLessThan(1e-5)
      expect(Math.abs(odd[i] - whole[i])).toBeLessThan(1e-5)
    }
  })

  it("flush emits exactly the held-back tail, whatever the buffer state", () => {
    const input = tone(440, 24000, 24000)
    for (const chunk of [960, 961, 1000, 37, 4096]) {
      for (const outRate of [48000, 44100]) {
        const whole = new StreamingResampler(24000, outRate)
        const ref = concat([whole.process(input), whole.flush()])
        const r = new StreamingResampler(24000, outRate)
        const parts: Float32Array[] = []
        for (let i = 0; i < input.length; i += chunk) parts.push(r.process(input.subarray(i, i + chunk)))
        parts.push(r.flush())
        const got = concat(parts)
        expect(got.length).toBe(ref.length)
        expect(got.length).toBe(Math.ceil((input.length * outRate) / 24000))
        let err = 0
        for (let i = 0; i < ref.length; i++) err = Math.max(err, Math.abs(got[i] - ref[i]))
        expect(err).toBeLessThan(1e-5)
        // A flush mid-stream must not inject silence (it used to, after the
        // buffer had compacted).
        const r2 = new StreamingResampler(24000, outRate)
        const a = r2.process(input.subarray(0, chunk * 3))
        const tail = r2.flush()
        expect(a.length + tail.length).toBe(Math.ceil((chunk * 3 * outRate) / 24000))
      }
    }
  })

  for (const outRate of [48000, 44100]) {
    it(`24000 -> ${outRate} in 40 ms chunks has no boundary discontinuities`, () => {
      const input = tone(440, 24000, 24000)
      const out = resampleInBlocks(new StreamingResampler(24000, outRate), input, 960)
      const expected = 2 * Math.PI * 440 * 0.5 / outRate
      // Skip the filter warm-up at the very start.
      expect(maxJump(out, 64, out.length - 64)).toBeLessThan(expected * 1.05)
      expect(rms(out, 1000, out.length - 1000)).toBeCloseTo(0.3536, 2)
    })
  }
})

describe("PcmPlayoutQueue", () => {
  const RATE = 48000
  const Q = 128

  function run(queue: PcmPlayoutQueue, frames: number, startFrame: number, onQuantum?: (frame: number) => void) {
    const out: Float32Array[] = []
    for (let f = startFrame; f < startFrame + frames; f += Q) {
      onQuantum?.(f)
      const block = new Float32Array(Q)
      queue.process(block, f)
      out.push(block)
    }
    return concat(out)
  }

  it("waits for the jitter lead, then fades in", () => {
    const q = new PcmPlayoutQueue({ sampleRate: RATE })
    q.push(new Float32Array(RATE).fill(0.5), 0)
    const out = run(q, RATE / 2, 0)
    const lead = Math.round(0.12 * RATE)
    expect(maxJump(out, 1, lead)).toBe(0)
    expect(out[lead - 1]).toBe(0)
    expect(out[lead + 2]).toBeGreaterThan(0)
    expect(out[lead + 2]).toBeLessThan(0.01)
    expect(maxJump(out)).toBeLessThan(0.5 / 100)
    expect(out[lead + 400]).toBeCloseTo(0.5, 5)
  })

  it("underrun: fades out, plays silence, re-primes with a longer lead, fades in", () => {
    const q = new PcmPlayoutQueue({ sampleRate: RATE })
    q.push(new Float32Array(RATE * 0.2).fill(0.5), 0)
    const latePush = Math.round(RATE * 0.47)
    const pushes = new Map<number, number>([
      [Math.round(RATE * 0.1), RATE * 0.1],
      // Queue runs dry at 0.42 s; the next chunk of the same reply is 50 ms late.
      [latePush, RATE * 0.2],
    ])
    const out = run(q, RATE, 0, (frame) => {
      for (const [at, len] of pushes) {
        if (frame >= at) {
          q.push(new Float32Array(len).fill(0.5), frame)
          pushes.delete(at)
        }
      }
    })
    expect(q.underruns).toBe(1)
    expect(q.rebufferEvents).toBe(1)
    expect(q.rebufferFrames / RATE).toBeGreaterThan(0.03)
    expect(q.rebufferFrames / RATE).toBeLessThan(0.07)
    // No hard edge anywhere: every transition is a ramp.
    expect(maxJump(out)).toBeLessThan(0.5 / 100)
    // Recovery already has 200 ms of PCM, so do not add a second 180 ms wait.
    const firstEnd = out.findIndex((v, i) => i > RATE * 0.12 && v === 0)
    expect(firstEnd).toBeGreaterThan(RATE * 0.41)
    const restart = out.findIndex((v, i) => i > firstEnd && v !== 0)
    expect(restart - latePush).toBeGreaterThanOrEqual(0)
    expect(restart - latePush).toBeLessThanOrEqual(2 * Q)
  })

  it("does not start a thin queue merely because 120 ms elapsed", () => {
    const q = new PcmPlayoutQueue({ sampleRate: 1000 })
    q.push(new Float32Array(40).fill(0.5), 0)
    const before = new Float32Array(180)
    expect(q.process(before, 0).started).toBe(false)
    expect(q.playedFrames).toBe(0)
    q.push(new Float32Array(100).fill(0.5), 180)
    expect(q.process(new Float32Array(10), 180).started).toBe(true)
  })

  it("plays an isolated short utterance by the bounded startup timeout", () => {
    const q = new PcmPlayoutQueue({ sampleRate: 1000 })
    q.push(new Float32Array(20).fill(0.5), 0)
    expect(q.process(new Float32Array(320), 0).started).toBe(false)
    expect(q.process(new Float32Array(30), 320).started).toBe(true)
    expect(q.playedFrames).toBe(20)
  })

  it("flush during priming discards all queued samples", () => {
    const q = new PcmPlayoutQueue({ sampleRate: 1000 })
    q.push(new Float32Array(40).fill(0.5), 0)
    q.process(new Float32Array(100), 0)
    q.flush()
    const out = new Float32Array(400)
    q.process(out, 100)
    expect(out.every(v => v === 0)).toBe(true)
    expect(q.playedFrames).toBe(0)
    expect(q.isActive()).toBe(false)
  })

  it("does not classify a new reply after a long silent gap as recovered starvation", () => {
    const q = new PcmPlayoutQueue({ sampleRate: RATE })
    q.push(new Float32Array(Math.round(RATE * 0.1)).fill(0.5), 0)
    run(q, RATE / 2, 0)
    expect(q.rebufferEvents).toBe(0)
    // More than 400 ms since the previous push: this may be a new reply.
    q.push(new Float32Array(Math.round(RATE * 0.1)).fill(0.25), RATE)
    expect(q.underruns).toBe(0)
    expect(q.rebufferEvents).toBe(0)
    expect(q.rebufferFrames).toBe(0)
  })

  it("does not count a terminal silence as a recovered PCM gap", () => {
    const q = new PcmPlayoutQueue({ sampleRate: RATE })
    q.push(new Float32Array(Math.round(RATE * 0.1)).fill(0.5), 0)
    run(q, RATE / 2, 0)
    expect(q.rebufferEvents).toBe(0)
    expect(q.rebufferFrames).toBe(0)
  })

  it("compares baseline and longer jitter leads under the same deterministic PCM delay", () => {
    // Synthetic timing comparison only. It is not a live-provider or listening verdict.
    const simulate = (leadS: number, delayMs: number) => {
      const sampleRate = 1000
      const q = new PcmPlayoutQueue({
        sampleRate,
        initialLeadS: leadS,
        maxLeadS: Math.max(0.32, leadS),
      })
      const framesPerChunk = 40
      const arrivals = Array.from({ length: 50 }, (_, index) =>
        index * 40 + (index >= 12 ? delayMs : 0),
      )
      let next = 0
      let firstStartMs: number | null = null
      for (let frame = 0; frame < 2600; frame += 10) {
        while (next < arrivals.length && arrivals[next] <= frame) {
          q.push(new Float32Array(framesPerChunk).fill(0.25), frame)
          next += 1
        }
        const { started } = q.process(new Float32Array(10), frame)
        if (started && firstStartMs === null) firstStartMs = frame
      }
      return { rebufferEvents: q.rebufferEvents, firstStartMs }
    }
    const baselineClean = simulate(0.12, 0)
    const alternativeClean = simulate(0.26, 0)
    expect(baselineClean.rebufferEvents).toBe(0)
    expect(alternativeClean.rebufferEvents).toBe(0)
    expect(baselineClean.firstStartMs).toBeLessThan(alternativeClean.firstStartMs)
    const baselineDelayed = simulate(0.12, 200)
    const alternativeDelayed = simulate(0.26, 200)
    expect(baselineDelayed.rebufferEvents).toBeGreaterThan(0)
    expect(alternativeDelayed.rebufferEvents).toBeLessThan(baselineDelayed.rebufferEvents)
    // Do not silently promote a slower first-audio policy based on synthetic data.
  })

  it("starts at once when its reserve arrives at once, with no more gaps than waiting", () => {
    // Audio sent as fast as it plays, up to `jitter` ms late, with the first `headStart` ms sent together.
    const play = (seed: number, headStart: number, jitter: number, readyS?: number, bunch = 1) => {
      const rand = () => {
        seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5
        return (seed >>> 0) / 4294967296
      }
      const q = new PcmPlayoutQueue({ sampleRate: 1000, initialLeadS: PCM_WORKLET_CANDIDATE_LEAD_S, maxLeadS: PCM_WORKLET_CANDIDATE_MAX_LEAD_S, readyS })
      const packets: number[] = []
      for (let sent = 0, late = 0; sent < 4000; sent += 10) {
        late = Math.max(late, Math.max(0, sent - headStart) + rand() * jitter)
        packets.push(Math.ceil(late / bunch) * bunch)
      }
      let startedAt = -1
      for (let frame = 0, next = 0; frame < 4000; frame++) {
        for (; packets[next] <= frame; next++) q.push(new Float32Array(10).fill(0.25), frame)
        if (q.process(new Float32Array(1), frame).started && startedAt < 0) startedAt = frame
      }
      return { gaps: q.rebufferEvents, startup: startedAt - packets[0] }
    }
    for (let seed = 1; seed <= 60; seed++) {
      expect(play(seed, 300, 0, PCM_WORKLET_READY_S).startup).toBe(0)
      expect(play(seed, 0, 0).startup).toBe(PCM_WORKLET_CANDIDATE_LEAD_S * 1000)
      for (const bunch of [1, 100]) {
        const before = play(seed, 0, 300, undefined, bunch)
        const late = play(seed, 300, 300, PCM_WORKLET_READY_S, bunch)
        expect(late.gaps).toBeLessThanOrEqual(before.gaps)
        if (bunch === 1) expect([before.gaps, late.gaps]).toEqual([0, 0])
        expect(late.startup).toBeLessThanOrEqual(PCM_WORKLET_CANDIDATE_MAX_LEAD_S * 1000)
      }
    }
  })

  it("candidate reserve prevents deterministic real-time jitter starvation while bounding startup", () => {
    const simulate = (initialLeadS: number, maxLeadS: number, odd: boolean, pacing: number) => {
      let seed = 1
      const rand = () => {
        seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5
        return (seed >>> 0) / 4294967296
      }
      const q = new PcmPlayoutQueue({ sampleRate: 1000, initialLeadS, maxLeadS })
      const packets: Array<{ at: number; frames: number }> = []
      let firstArrival = 0
      let lastArrival = 0
      let send = 0
      let remaining = 6 * 48000
      let bytesReceived = 0
      while (remaining > 0 && send < 3200) {
        const bytes = Math.min(remaining, odd ? 2 * Math.floor(150 + rand() * 1350) + 1 : 1920)
        lastArrival = Math.max(lastArrival, send + rand() * 300)
        const before = Math.floor(bytesReceived / 48)
        bytesReceived += bytes
        packets.push({ at: Math.min(lastArrival, 3199), frames: Math.floor(bytesReceived / 48) - before })
        send += bytes / 48 / pacing
        remaining -= bytes
      }
      firstArrival = Math.ceil(packets[0].at)
      let startedAt = -1
      let next = 0
      for (let frame = 0; frame < 3200; frame++) {
        while (next < packets.length && packets[next].at <= frame) {
          q.push(new Float32Array(packets[next++].frames).fill(0.25), frame)
        }
        if (q.process(new Float32Array(1), frame).started && startedAt < 0) startedAt = frame
      }
      return { gaps: q.rebufferEvents, startup: startedAt - firstArrival }
    }
    expect(simulate(0.12, 0.32, false, 1).gaps).toBeGreaterThan(0)
    for (const odd of [false, true]) for (const pacing of [1, 2]) {
      const result = simulate(PCM_WORKLET_CANDIDATE_LEAD_S, PCM_WORKLET_CANDIDATE_MAX_LEAD_S, odd, pacing)
      expect(result.gaps).toBe(0)
      expect(result.startup).toBeGreaterThanOrEqual(0)
      expect(result.startup).toBeLessThanOrEqual(PCM_WORKLET_CANDIDATE_MAX_LEAD_S * 1000)
    }
  })

  it("adaptive startup recognizes sustained accelerated delivery without counting the newest burst", () => {
    const q = new PcmPlayoutQueue({ sampleRate: 1000, adaptiveStartup: true, maxLeadS: 0.48 })
    const packet = new Float32Array(50).fill(0.25)
    for (const at of [0, 25, 50]) {
      q.push(packet, at)
      expect(q.lead).toBeGreaterThanOrEqual(340)
    }
    q.push(packet, 80)
    expect(q.lead).toBe(120)
    expect(q.process(new Float32Array(40), 80).started).toBe(false)
    expect(q.process(new Float32Array(1), 120).started).toBe(true)
    expect(q.playedFrames).toBe(1)
  })

  it("adaptive startup rejects misleading bursts and retains the conservative reserve", () => {
    const q = new PcmPlayoutQueue({ sampleRate: 1000, adaptiveStartup: true, maxLeadS: 0.48 })
    for (let i = 0; i < 6; i++) q.push(new Float32Array(10), 0)
    q.push(new Float32Array(300), 80)
    expect(q.lead).toBeGreaterThanOrEqual(340)
    q.flush()
    expect(q.arrivalDistinct).toBe(0)
    for (const at of [100, 125, 150, 180]) q.push(new Float32Array(25), at)
    expect(q.lead).toBeGreaterThanOrEqual(340)
  })

  it("adaptive short starvation recovery does not repeat the full startup reserve", () => {
    const rate = 48000
    const q = new PcmPlayoutQueue({ sampleRate: rate, adaptiveStartup: true, maxLeadS: 0.48 })
    // Prime at 120 ms with 360 ms of PCM. Refresh the same reply before
    // its last-packet age reaches 400 ms, then drain it completely.
    q.push(new Float32Array(Math.round(rate * 0.36)).fill(0.25), 0)
    const refresh = Math.ceil(rate * 0.30 / 128) * 128
    for (let f = 0; f < refresh; f += 128) q.process(new Float32Array(128), f)
    q.push(new Float32Array(Math.round(rate * 0.06)).fill(0.25), refresh)
    const resume = Math.ceil(rate * 0.60 / 128) * 128
    for (let f = refresh; f < resume; f += 128) q.process(new Float32Array(128), f)
    expect(q.buffered).toBe(0)
    expect(q.state).toBe("starved")
    q.push(new Float32Array(Math.round(rate * 0.06)).fill(0.25), resume)
    expect(q.rebufferEvents).toBe(1)
    expect(q.process(new Float32Array(128), resume).started).toBe(true)
    q.flush()
    expect(q.buffered).toBe(0)
  })

  it("flush fades out over ~12 ms and drops the rest", () => {
    const q = new PcmPlayoutQueue({ sampleRate: RATE })
    q.push(new Float32Array(RATE).fill(0.5), 0)
    let flushedAt = -1
    const out = run(q, RATE / 2, 0, (frame) => {
      if (flushedAt < 0 && frame >= RATE * 0.25) {
        q.flush()
        flushedAt = frame
      }
    })
    expect(maxJump(out)).toBeLessThan(0.5 / 100)
    const fade = Math.round(0.012 * RATE)
    expect(out[flushedAt]).toBeGreaterThan(0.45)
    expect(out[flushedAt + fade]).toBe(0)
    expect(rms(out, flushedAt + fade)).toBe(0)
    expect(q.isActive()).toBe(false)
  })

  it("audio pushed right after a flush starts a fresh reply", () => {
    const q = new PcmPlayoutQueue({ sampleRate: RATE })
    q.push(new Float32Array(RATE).fill(0.5), 0)
    run(q, RATE * 0.2, 0)
    q.flush()
    q.push(new Float32Array(RATE).fill(-0.25), Math.round(RATE * 0.2))
    expect(q.underruns).toBe(0)
    expect(q.rebufferEvents).toBe(0)
    expect(q.rebufferFrames).toBe(0)
    const out = run(q, RATE * 0.5, Math.round(RATE * 0.2))
    expect(maxJump(out)).toBeLessThan(0.5 / 100)
    expect(out[out.length - 1]).toBeCloseTo(-0.25, 5)
  })
})

describe("pcm-player worklet processor", () => {
  type Registered = new (options?: unknown) => {
    port: { onmessage: ((e: { data: unknown }) => void) | null; postMessage: (m: unknown) => void }
    process: (inputs: unknown[], outputs: Float32Array[][]) => boolean
  }
  const g = globalThis as Record<string, unknown>
  const registered: Record<string, Registered> = {}
  const saved: Record<string, unknown> = {}

  beforeAll(async () => {
    for (const k of ["AudioWorkletProcessor", "registerProcessor", "sampleRate", "currentFrame"]) saved[k] = g[k]
    g.AudioWorkletProcessor = class {
      port = { onmessage: null, postMessage: () => {} }
    }
    g.registerProcessor = (name: string, cls: Registered) => {
      registered[name] = cls
    }
    g.sampleRate = 44100
    g.currentFrame = 0
    await import("@/public/voice-worklets/pcm-player-processor.js")
  })

  afterAll(() => {
    for (const k of Object.keys(saved)) g[k] = saved[k]
  })

  it("preserves resampler phase after a temporary underrun, but resets on explicit flush", () => {
    const Proc = registered["gravitre-pcm-player"]
    expect(Proc).toBeDefined()
    const proc = new Proc({ processorOptions: {} }) as InstanceType<typeof Proc> & {
      resampler: { outCount: number }
    }
    const source = floatArrayToInt16(tone(440, 24000, 1920))
    g.currentFrame = 0
    proc.port.onmessage?.({
      data: { type: "pcm", pcm: source.slice(0, 960), sampleRate: 24000, seq: 1, epoch: 0 },
    })
    const firstCount = proc.resampler.outCount
    expect(firstCount).toBeGreaterThan(1000)
    // Deliberately drain all queued frames for a temporary network/TTS gap.
    // The worklet must not interpret this as an end-of-reply FIR flush.
    for (let frame = 0; frame < 44100 * 0.3; frame += 128) {
      g.currentFrame = frame
      proc.process([], [[new Float32Array(128)]])
    }
    expect(proc.resampler.outCount).toBe(firstCount)
    g.currentFrame = 44100 * 0.3
    proc.port.onmessage?.({
      data: { type: "pcm", pcm: source.slice(960), sampleRate: 24000, seq: 2, epoch: 0 },
    })
    expect(proc.resampler.outCount).toBeGreaterThan(firstCount + 1000)

    // A real cancellation must still clear DSP state for the next reply.
    proc.port.onmessage?.({ data: { type: "flush", epoch: 1 } })
    proc.port.onmessage?.({
      data: { type: "pcm", pcm: source.slice(0, 960), sampleRate: 24000, seq: 3, epoch: 1 },
    })
    expect(proc.resampler.outCount).toBeLessThan(firstCount + 100)
  })

  it("rejects old, future and duplicate PCM across repeated interruptions", () => {
    const Proc = registered["gravitre-pcm-player"]
    const proc = new Proc({ processorOptions: {} }) as InstanceType<typeof Proc> & {
      queue: PcmPlayoutQueue; resampler: { outCount: number }; epoch: number
    }
    const send = (data: unknown) => proc.port.onmessage?.({ data })
    const pcm = new Int16Array(960).fill(8192)
    g.currentFrame = 0
    send({ type: "pcm", pcm, sampleRate: 24000, seq: 1, epoch: 0 })
    expect(proc.queue.buffered).toBeGreaterThan(0)
    for (const epoch of [1, 2, 3]) {
      send({ type: "flush", epoch })
      expect(proc.queue.buffered).toBe(0)
      const before = proc.resampler.outCount
      for (const invalid of [epoch - 1, epoch + 1, undefined, NaN]) {
        send({ type: "pcm", pcm, sampleRate: 24000, seq: epoch + 1, epoch: invalid })
      }
      expect(proc.queue.buffered).toBe(0)
      expect(proc.resampler.outCount).toBe(before)
      send({ type: "pcm", pcm, sampleRate: 24000, seq: epoch + 1, epoch })
      const buffered = proc.queue.buffered
      expect(buffered).toBeGreaterThan(0)
      send({ type: "pcm", pcm, sampleRate: 24000, seq: epoch + 1, epoch })
      send({ type: "flush", epoch: epoch - 1 })
      send({ type: "flush", epoch })
      expect(proc.queue.buffered).toBe(buffered)
      expect(proc.epoch).toBe(epoch)
    }
  })

  it("rejects a cancelled server reply even with a fresh local epoch", () => {
    const Proc = registered["gravitre-pcm-player"]
    const proc = new Proc({ processorOptions: {} }) as InstanceType<typeof Proc> & { queue: PcmPlayoutQueue }
    const send = (data: unknown) => proc.port.onmessage?.({ data })
    const pcm = new Int16Array(960).fill(8192)
    send({ type: "pcm", pcm, sampleRate: 24000, seq: 1, epoch: 0, replyId: 1 })
    expect(proc.queue.buffered).toBeGreaterThan(0)
    send({ type: "flush", epoch: 1, cancelledThrough: 1 })
    for (const replyId of [1, undefined, NaN, -1]) {
      send({ type: "pcm", pcm, sampleRate: 24000, seq: 2, epoch: 1, replyId })
      expect(proc.queue.buffered).toBe(0)
    }
    send({ type: "pcm", pcm, sampleRate: 24000, seq: 2, epoch: 1, replyId: 2 })
    expect(proc.queue.buffered).toBeGreaterThan(0)
  })

  it("releases worklet audio and ignores already-queued messages after disposal", () => {
    const Proc = registered["gravitre-pcm-player"]
    const proc = new Proc({ processorOptions: {} }) as InstanceType<typeof Proc> & {
      queue: PcmPlayoutQueue | null; resampler: unknown; renderQuantum: Float32Array | null
    }
    const receive = proc.port.onmessage!
    const events: unknown[] = []
    proc.port.postMessage = (event) => { events.push(event) }
    g.currentFrame = 0
    const pcm = new Int16Array(4800).fill(16000)
    receive({ data: { type: "pcm", pcm, sampleRate: 24000, seq: 1, epoch: 0, replyId: 1 } })
    expect(proc.queue?.buffered).toBeGreaterThan(0)
    expect(proc.process([], [[new Float32Array(128)]])).toBe(true)
    expect(proc.renderQuantum).not.toBeNull()

    receive({ data: { type: "dispose" } })
    const sentBefore = events.length
    receive({ data: { type: "flush", epoch: 1 } })
    receive({ data: { type: "pcm", pcm, sampleRate: 24000, seq: 2, epoch: 1, replyId: 2 } })
    receive({ data: { type: "dispose" } })
    expect(events).toHaveLength(sentBefore)
    expect(proc.queue).toBeNull()
    expect(proc.resampler).toBeNull()
    expect(proc.renderQuantum).toBeNull()
    expect(proc.port.onmessage).toBeNull()
    const out = new Float32Array(128)
    g.currentFrame = 128
    expect(proc.process([], [[out]])).toBe(false)
    expect(out.every((sample) => sample === 0)).toBe(true)
  })

  it("plays 24 kHz chunks on a 44.1 kHz context without boundary clicks", () => {
    const Proc = registered["gravitre-pcm-player"]
    expect(Proc).toBeDefined()
    const proc = new Proc({ processorOptions: {} })
    const source = floatArrayToInt16(tone(440, 24000, 24000))
    const out: Float32Array[] = []
    let next = 0
    for (let frame = 0; frame < 44100 * 1.3; frame += 128) {
      g.currentFrame = frame
      // One 40 ms chunk (odd sample count on purpose) every 40 ms of output.
      while (next < source.length && frame >= (next / 24000) * 44100) {
        const chunk = source.slice(next, next + 961)
        proc.port.onmessage?.({ data: { type: "pcm", pcm: chunk, sampleRate: 24000, epoch: 0, seq: next + 1 } })
        next += 961
      }
      const block = new Float32Array(128)
      proc.process([], [[block]])
      out.push(block)
    }
    const all = concat(out)
    const lead = Math.round(0.12 * 44100)
    const expected = 2 * Math.PI * 440 * 0.5 / 44100
    expect(maxJump(all, lead + 300, lead + 44100 - 300)).toBeLessThan(expected * 1.1)
  })
})
