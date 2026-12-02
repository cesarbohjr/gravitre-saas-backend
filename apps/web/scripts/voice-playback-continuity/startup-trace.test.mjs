import test from "node:test"
import assert from "node:assert/strict"
import { summarizeStartupTrace } from "./startup-trace.mjs"

const synthetic = () => ({
  sampleRate: 1000, firstPushFrame: 10, flushFrame: 500, secondPushFrame: 550,
  startupTrace: [
    { epoch: 0, truncated: false, decision: { frame: 120, reason: "reserve_ready", buffered: 100, lead: 100, waited: 100 },
      admissions: [{ seq: 1, postedFrame: 12, admittedFrame: 20, frames: 40 }, { seq: 3, postedFrame: 59, admittedFrame: 60, frames: 60 }] },
    { epoch: 1, truncated: false, decision: { frame: 860, reason: "timeout", buffered: 39, lead: 90, waited: 300 },
      admissions: [{ seq: 4, postedFrame: 552, admittedFrame: 560, frames: 39 }] },
  ],
})

test("separates packet posting, worklet dispatch, and actual decision", () => {
  const [a, b] = summarizeStartupTrace(synthetic())
  assert.deepEqual(a, { epoch: 0, reason: "reserve_ready", admissionCount: 2, firstArrivalToPostMs: 2, firstPostToAdmissionMs: 8, postToAdmissionP95Ms: 8, admissionToDecisionMs: 100, reserveMs: 100, targetMs: 100 })
  assert.equal(b.reason, "timeout")
  assert.equal(b.admissionToDecisionMs, 300)
  assert.equal(b.reserveMs, 39)
})

test("fails closed for cutoff, false reserve decision, stale order, or mis-accounted samples", () => {
  for (const invalidate of [
    t => { t.truncated = true },
    t => { t.decision.lead += 1 },
    t => { t.admissions[1].seq = 1 },
    t => { t.admissions[0].frames -= 1 },
    t => { t.admissions[0].admittedFrame = 21 },
  ]) {
    const row = synthetic()
    invalidate(row.startupTrace[0])
    assert.throws(() => summarizeStartupTrace(row), /Invalid|reconcile/)
  }
})

test("worklet opt-in reports identical playback, exact decision frames, and flush-separated epochs", async () => {
  // Load the real worklet under a deterministic AudioWorklet clock.
  let Processor
  const names = ["AudioWorkletProcessor", "registerProcessor", "sampleRate", "currentFrame"]
  const previous = new Map(names.map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]))
  try {
    Object.assign(globalThis, {
      AudioWorkletProcessor: class {
        constructor() {
          this.messages = []
          this.port = { postMessage: message => this.messages.push(structuredClone(message)) }
        }
      },
      registerProcessor: (_name, Type) => { Processor = Type },
      sampleRate: 1000,
      currentFrame: 0,
    })
    await import("../../public/voice-worklets/pcm-player-processor.js")
    function replay(acceptanceStartupTrace) {
      const player = new Processor({ processorOptions: { initialLeadS: 0.12, maxLeadS: 0.3, acceptanceStartupTrace } })
      const audio = []
      const packet = (frame, seq, epoch, size) => {
        globalThis.currentFrame = frame
        player.onMessage({ type: "pcm", seq, epoch, pcm: new Int16Array(size).fill(6000), sampleRate: 1000, postedFrame: frame })
      }
      const process = (frame, count) => {
        globalThis.currentFrame = frame
        const output = new Float32Array(count)
        player.process([], [[output]])
        audio.push(...output)
      }
      packet(0, 1, 0, 200)
      process(0, 128)
      process(128, 128)
      globalThis.currentFrame = 256
      player.onMessage({ type: "flush", epoch: 1 })
      packet(256, 2, 0, 100) // Late PCM for prior epoch cannot enter either queue or trace.
      packet(270, 3, 1, 40)
      process(270, 128)
      process(398, 128)
      process(526, 128)
      packet(654, 4, 1, 150) // Recovery must not emit a second startup in epoch 1.
      process(654, 128)
      return { audio, messages: player.messages }
    }
    const standard = replay(false)
    const traced = replay(true)
    assert.deepEqual(traced.audio, standard.audio)
    assert.deepEqual(traced.messages.filter(m => m.type !== "startup_trace"), standard.messages)
    assert.equal(standard.messages.some(m => m.type === "startup_trace"), false)
    const recorded = traced.messages.filter(m => m.type === "startup_trace")
    assert.deepEqual(recorded.map(t => [t.epoch, t.decision.frame, t.decision.reason, t.admissions.map(a => a.seq)]),
      [[0, 120, "reserve_ready", [1]], [1, 570, "timeout", [3]]])
  } finally {
    for (const [name, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor)
      else delete globalThis[name]
    }
  }
})
