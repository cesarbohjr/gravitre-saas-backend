import assert from "node:assert/strict"
import test from "node:test"
import { PcmPlayoutQueue } from "../../public/voice-worklets/voice-dsp.js"

const rate = 48000
const frames = ms => ms * rate / 1000
const signal = ms => new Float32Array(frames(ms)).fill(.1)
const output = new Float32Array(1)
const optIn = () => new PcmPlayoutQueue({ sampleRate: rate, acceptanceAdaptiveRecovery: true })
const render = (q, ms) => q.process(output, frames(ms))
function starve(q) {
  q.push(signal(1), 0)
  assert.equal(render(q, 120).started, true)
  assert.equal(q.process(new Float32Array(frames(2)), frames(120) + 1).underrun, true)
}
test("adaptation never delays the first start, even with a small initial packet", () => {
  for (const q of [optIn(), new PcmPlayoutQueue({ sampleRate: rate })]) {
    q.push(signal(10), 0)
    assert.equal(render(q, 119).started, false)
    assert.equal(render(q, 120).started, true)
  }
})
test("a real reserve releases the same reply after the minimum recovery hold", () => {
  const q = optIn()
  starve(q)
  q.push(signal(80), frames(200))
  assert.equal(render(q, 220).started, false)
  q.push(signal(40), frames(224))
  assert.equal(render(q, 224).started, true)
  assert.equal(q.underruns, 1)
})
test("insufficient reserve follows the existing bounded recovery timer", () => {
  const q = optIn()
  starve(q)
  q.push(signal(30), frames(200))
  assert.equal(render(q, 379).started, false)
  assert.equal(render(q, 380).started, true)
})
test("a flush discards stalled-reply reserve and restores normal start timing", () => {
  const q = optIn()
  starve(q)
  q.push(signal(150), frames(200))
  q.flush()
  q.push(signal(1), frames(210))
  assert.equal(q.buffered, frames(1))
  assert.equal(render(q, 329).started, false)
  assert.equal(render(q, 330).started, true)
})
test("a fresh reply after a long gap cannot reuse the early-recovery path", () => {
  const q = optIn()
  starve(q)
  q.push(signal(150), frames(450))
  assert.equal(render(q, 470).started, false)
  assert.equal(render(q, 570).started, true)
})
