import test from "node:test"
import assert from "node:assert/strict"
import { PcmPlayoutQueue } from "../../public/voice-worklets/voice-dsp.js"

const prime = ({ reserve, experiment, adaptiveStartup = true }) => {
  const queue = new PcmPlayoutQueue({
    sampleRate: 1000, initialLeadS: .12, maxLeadS: .48, adaptiveStartup,
    acceptanceGuardedStartupTimeout: experiment,
  })
  queue.push(new Float32Array(reserve).fill(.25), 0)
  return queue
}
const at = (queue, ms) => queue.process(new Float32Array(1), ms).started

test("guard opens only at 380 ms with at least 300 ms of playable reserve", () => {
  const candidate = prime({ reserve: 300, experiment: true })
  assert.equal(at(candidate, 379), false)
  assert.equal(at(candidate, 380), true)
  const below = prime({ reserve: 299, experiment: true })
  assert.equal(at(below, 380), false)
  assert.equal(at(below, 479), false)
  assert.equal(at(below, 480), true)
})

test("unmodified adaptive and fixed controls do not take the early timeout", () => {
  for (const experiment of [false, undefined]) {
    const control = prime({ reserve: 300, experiment })
    assert.equal(at(control, 380), false)
    assert.equal(at(control, 480), true)
  }
  const fixed = prime({ reserve: 100, experiment: true, adaptiveStartup: false })
  assert.equal(at(fixed, 380), false)
  assert.equal(at(fixed, 480), true)
})

test("existing adaptive reserve win and same-reply recovery remain unchanged", () => {
  const candidate = prime({ reserve: 340, experiment: true })
  const control = prime({ reserve: 340, experiment: false })
  for (const queue of [candidate, control]) {
    assert.equal(at(queue, 120), true)
    queue.process(new Float32Array(350), 121)
    queue.push(new Float32Array(50).fill(.25), 480)
    assert.equal(queue.process(new Float32Array(1), 480).started, false)
  }
})
