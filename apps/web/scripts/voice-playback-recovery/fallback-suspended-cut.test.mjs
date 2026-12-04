import { readFileSync } from "node:fs"
import { stripTypeScriptTypes } from "node:module"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"
const source = readFileSync(new URL("../../lib/voice-pcm-player.ts", import.meta.url), "utf8")
const js = stripTypeScriptTypes(source.replace(/import \{[\s\S]*?\} from "[^"]+"\n/g, "")).replace(/^export /gm, "")
function fixture(state, lead = 0) {
  const ramps = [], stops = [], cuts = [], timers = []
  const ctx = {
    state, currentTime: 5, sampleRate: 24000, destination: {},
    createGain() {
      return {
        gain: { value: 1, setValueAtTime(value) { cuts.push(value) }, linearRampToValueAtTime(value) { ramps.push(value) } },
        connect() {}, disconnect() { cuts.push("disconnect") },
      }
    },
    createBuffer() { return { copyToChannel() {} } },
    createBufferSource() { return { connect() {}, start() {}, stop(at) { stops.push(at) }, disconnect() {} } },
  }
  const create = runInNewContext(js + "\ncreateBufferSourcePcmPlayer", {
    createPcmDiagnostics: () => ({ flush() {} }),
    createPcmJitterState: () => ({ underruns: 0 }),
    schedulePcmStart: (_j, now) => now + lead,
    StreamingResampler: class { process(pcm) { return pcm } reset() {} },
    int16ArrayToFloat: (pcm) => Float32Array.from(pcm), performance, setTimeout: (...args) => timers.push(args),
  })
  const player = create(ctx)
  player.enqueue(new Int16Array(240).fill(1000), 24000)
  return { player, ramps, stops, cuts, timers }
}

test("suspended fallback cuts old sources now, not when the output clock resumes", () => {
  const f = fixture("suspended")
  f.player.flush()
  assert.deepEqual(f.stops, [5])
  assert.deepEqual(f.ramps, [])
  assert.deepEqual(f.cuts, [0, "disconnect"])
  assert.deepEqual(f.timers, [])
  assert.equal(f.player.isActive(), false)
})

test("a reply not yet audible is stopped before it can start", () => {
  const f = fixture("running", 0.006)
  f.player.flush()
  assert.deepEqual(f.stops, [5])
  assert.deepEqual(f.ramps, [])
})

test("an already playing reply retains the short anti-click fade", () => {
  const f = fixture("running")
  f.player.flush()
  assert.deepEqual(f.ramps, [0])
  assert.ok(f.stops[0] > 5 && f.stops[0] - 5 < 0.02)
})
