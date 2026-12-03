import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createContext, runInContext } from 'node:vm'

function worklet(taps = 3, startFrame = 480, tonePairs, injectedHz = [1100, 1700, 1700]) {
  const processors = new Map(), events = []
  const ctx = createContext({
    sampleRate: 48000, currentFrame: 0,
    AudioWorkletProcessor: class { constructor() { this.port = {postMessage: msg => events.push(msg)} } },
    registerProcessor: (name, cls) => processors.set(name, cls),
  })
  runInContext(readFileSync(new URL('./reference-measurement-worklet.js', import.meta.url), 'utf8'), ctx)
  const meter = new (processors.get('reference-aligned-measurement'))({processorOptions:{taps,startFrame,tonePairs}})
  return {events, render(frame, missing = null) {
    ctx.currentFrame = frame
    const inputs = Array.from({length:taps}, (_, i) => i === missing ? [] : [Float32Array.from(
      {length:128}, (_, k) => .2 * Math.sin(2 * Math.PI * injectedHz[i] * (frame + k) / 48000),
    )])
    meter.process(inputs, [[new Float32Array(128)]])
  }}
}

test('one processor emits all taps from the exact armed frame, even inside a quantum', () => {
  const a = worklet()
  for (let f = 0; f < 1536; f += 128) a.render(f)
  assert.equal(a.events.length, 2)
  for (const [i,event] of a.events.entries()) {
    assert.equal(event.type, 'aligned-bin')
    assert.equal(event.rows.length, 3)
    for (const r of event.rows) {
      assert.equal(r.startFrame, 480 + i*480)
      assert.equal(r.endFrameExclusive-r.startFrame, 480)
    }
    assert.ok(event.rows[0].oldEnergy > .19)
    assert.ok(event.rows[1].newEnergy > .19)
  }
})

test('rejects a 128-frame post-start gap even within the first bin', () => {
  const a = worklet(2)
  a.render(384)
  a.render(640)
  a.render(768)
  assert.equal(a.events.length, 1)
  assert.equal(a.events[0].type,'clock-error')
  assert.equal(a.events[0].expectedFrame,512)
  assert.equal(a.events[0].actualFrame,640)
})

test('rejects a late meter rather than resetting the start', () => {
  const a = worklet(2)
  a.render(512)
  assert.equal(a.events[0].expectedFrame,480)
  assert.equal(a.events[0].actualFrame,512)
})

test('rejects missing route input after arming and accepts no later bins', () => {
  const a = worklet()
  a.render(384, 2)
  for (let f = 512; f < 1536; f += 128) a.render(f)
  assert.equal(a.events.length,1)
  assert.equal(a.events[0].reason,'tap input absent')
})

test('independent source and reply bands do not confuse the two taps', () => {
  const a = worklet(2, 480, [[800, 1200], [1100, 1700]], [800, 1700])
  for (let f = 0; f < 1024; f += 128) a.render(f)
  const [source, bus] = a.events[0].rows
  assert.ok(source.oldEnergy > .19 && source.newEnergy < .01)
  assert.ok(bus.newEnergy > .19 && bus.oldEnergy < .01)
  assert.equal(source.startFrame, bus.startFrame)
  assert.throws(() => worklet(2, 480, [[0, 1200], [1100, 1700]]), /Invalid aligned/)
})
