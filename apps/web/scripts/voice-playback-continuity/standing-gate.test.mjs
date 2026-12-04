import assert from "node:assert/strict"
import test from "node:test"
import { continuityViolations } from "./standing-gate.mjs"

const matrix = [1, 2].flatMap(pacing => [44100, 48000].flatMap(ctxRate =>
  [false, true].map(oddSplit => ({
    impl: "after", pacing, ctxRate, oddSplit, seed: 1, replyS: 6,
    flushAtS: 3.2, secondReplyDelayS: 0.4, secondReplyS: 2.5, jitterMaxMs: 300,
  })),
))
function samples() {
  return matrix.map(scenario => ({
    scenario: { ...scenario }, playerKind: "worklet", metrics: {
      reply1: { missing: false }, reply2: { missing: false },
      totals: { jumps: 0, hardGapEdges: 0, gapMs: 20 }, flush: { jumps: 0 },
      residualMs: 50, secondReplySpanMs: 2450,
    },
  }))
}
test("accepts all eight cases at the unchanged standing boundaries", () => {
  assert.deepEqual(continuityViolations(samples(), matrix), [])
})
test("rejects absent, duplicate and retuned cases", () => {
  const rows = samples()
  assert.ok(continuityViolations(rows.slice(1), matrix).length)
  rows[1] = rows[0]
  assert.ok(continuityViolations(rows, matrix).length)
  rows[1] = { ...rows[0], scenario: { ...matrix[1], jitterMaxMs: 10 } }
  assert.ok(continuityViolations(rows, matrix).length)
})
const cases = [
  ["fallback player", (x) => { x.playerKind = "buffer-source" }],
  ["unheard first reply", (x) => { x.metrics.reply1.missing = true }],
  ["unheard replacement", (x) => { x.metrics.reply2.missing = true }],
  ["waveform discontinuity", (x) => { x.metrics.totals.jumps = 1 }],
  ["hard gap", (x) => { x.metrics.totals.hardGapEdges = 1 }],
  ["excess silence", (x) => { x.metrics.totals.gapMs = 20.1 }],
  ["interruption discontinuity", (x) => { x.metrics.flush.jumps = 1 }],
  ["stale reply", (x) => { x.metrics.residualMs = 50.1 }],
  ["clipped reply", (x) => { x.metrics.secondReplySpanMs = 2449 }],
  ["nonfinite measurement", (x) => { x.metrics.residualMs = NaN }],
  ["missing measurement", (x) => { delete x.metrics.totals }],
]
for (const [name, change] of cases) test(`rejects ${name}`, () => {
  const rows = samples()
  change(rows[0])
  assert.equal(continuityViolations(rows, matrix).length, 1)
})

test("analyzer returns explicit audible flags and treats an empty replacement as missing", async () => {
  const { analyse } = await import("./analyse.mjs")
  const frame = {
    samples: Array(12000).fill(0), sampleRate: 48000, firstPushFrame: 48,
    flushFrame: 4800, secondPushFrame: 7200,
    arrivals: [{ frame: 48, reply: 0, byteLength: 1600 }, { frame: 7200, reply: 1, byteLength: 1600 }],
  }
  const fill = (from, to) => {
    for (let i = from; i < to; i++) frame.samples[i] = 0.02 * Math.sin(i * 210 * 2 * Math.PI / 48000)
  }
  fill(48, 4800)
  const missing = analyse(frame)
  assert.equal(missing.reply1.missing, false)
  assert.equal(missing.reply2.missing, true)
  fill(7200, 11000)
  const heard = analyse(frame)
  assert.equal(heard.reply2.missing, false)
  assert.equal(heard.residualMs, 0)
  assert.throws(() => analyse({ ...frame, flushFrame: 7300 }), /clock bounds/)
})
