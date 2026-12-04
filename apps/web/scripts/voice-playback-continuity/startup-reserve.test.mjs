import assert from "node:assert/strict"
import test from "node:test"
import { PcmPlayoutQueue } from "../../public/voice-worklets/voice-dsp.js"

const rate = 48000
const frames = ms => ms * rate / 1000
const sample = ms => new Float32Array(frames(ms)).fill(.1)
const render = (q, ms) => q.process(new Float32Array(1), frames(ms))
const optIn = () => new PcmPlayoutQueue({ sampleRate: rate, acceptanceStartupReserve: true })

test("default player retains the original 120 ms timing", () => {
  const q = new PcmPlayoutQueue({ sampleRate: rate })
  q.push(sample(40), 0)
  assert.equal(render(q, 119).started, false)
  assert.equal(render(q, 120).started, true)
})
test("candidate starts when both original minimum time and real reserve are present", () => {
  const q = optIn()
  q.push(sample(179), 0)
  assert.equal(render(q, 120).started, false)
  q.push(sample(1), frames(161))
  assert.equal(render(q, 161).started, true)
})
test("short reply plays at the cap instead of waiting for more packets", () => {
  const q = optIn()
  q.push(sample(30), 0)
  assert.equal(render(q, 299).started, false)
  assert.equal(render(q, 300).started, true)
})
test("flush discards old priming reserve and resets the per-reply deadline", () => {
  const q = optIn()
  q.push(sample(100), 0)
  q.flush()
  q.push(sample(80), frames(200))
  assert.equal(q.buffered, frames(80))
  assert.equal(render(q, 300).started, false)
  assert.equal(render(q, 500).started, true)
})
test("candidate preserves the existing recovered-starvation policy once audio has started", () => {
  const q = optIn()
  q.push(sample(1), 0)
  assert.equal(render(q, 300).started, true)
  assert.equal(q.process(new Float32Array(frames(2)), frames(300) + 1).underrun, true)
  q.push(sample(1), frames(310))
  assert.equal(render(q, 489).started, false)
  assert.equal(render(q, 490).started, true)
})
