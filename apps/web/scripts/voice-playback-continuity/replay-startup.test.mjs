import assert from "node:assert/strict"
import test from "node:test"
import { prepareReply, replayReply, sweep } from "./replay-startup.mjs"

const rate = 48000
const packet = frame => ({ frame, byteLength: 1920 })

test("preserves odd-byte carry and rejects unordered or non-quantized evidence", () => {
  const whole = prepareReply([packet(0)], rate)
  const split = prepareReply([{ frame: 0, byteLength: 1 }, { frame: 0, byteLength: 1919 }], rate)
  assert.equal(split[0].pcm.length, 0)
  assert.deepEqual(split[1].pcm, whole[0].pcm)
  assert.throws(() => prepareReply([packet(128), packet(0)], rate), /Invalid PCM/)
  assert.throws(() => prepareReply([packet(1)], rate), /Invalid PCM/)
  assert.throws(() => prepareReply([{ frame: 0, byteLength: 1 }], rate), /No playable PCM/)
})

test("a smaller reserve starts earlier but can starve under a later packet stall", () => {
  const early = Array.from({ length: 8 }, (_, i) => packet(i * 1920))
  const late = Array.from({ length: 12 }, (_, i) => packet(29824 + i * 1920))
  const packets = prepareReply([...early, ...late], rate)
  const held = replayReply(packets, rate, 340)
  const cut = replayReply(packets, rate, 240)
  assert.ok(cut.startupMs < held.startupMs)
  assert.equal(held.gapMs, 0)
  assert.ok(cut.gapMs > 20)
  assert.equal(held.startedByTimeout, true)
  assert.equal(cut.startedByTimeout, false)
})

test("controlled one-quantum delay shifts startup without making a gap", () => {
  const packets = prepareReply(Array.from({ length: 28 }, (_, i) => packet(i * 1920)), rate)
  const a = replayReply(packets, rate, 340, 0)
  const b = replayReply(packets, rate, 340, 1)
  assert.ok(Math.abs((b.startupMs - a.startupMs) - 128 * 1000 / rate) < 1e-9)
  assert.equal(a.gapMs, 0)
  assert.equal(b.gapMs, 0)
})

test("refuses stale or incomplete comparison evidence", () => {
  const sha = "a".repeat(40)
  assert.throws(() => sweep({ sourceSha: sha, synthetic: true, results: [] }, "b".repeat(40)), /exact evidence SHA/)
  assert.throws(() => sweep({ sourceSha: sha, synthetic: true, results: [] }, sha), /Incomplete comparison/)
})
