import assert from "node:assert/strict"
import test from "node:test"
import { admitVoiceMicrophone, ownVoiceStartupResource, replayVoiceQueue } from "../../apps/web/lib/voice-startup-ownership.ts"

function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { resolve, reject, promise }
}

test("Stop releases a preloaded playback node even if microphone permission never settles", async () => {
  const pending = deferred(), released = []
  const lease = ownVoiceStartupResource(pending.promise, p => released.push(p))
  pending.resolve("old-player")
  await pending.promise
  lease.abandon()
  assert.deepEqual(released, ["old-player"])
  assert.equal(await lease.claim(() => true), null)
  lease.abandon()
  assert.deepEqual(released, ["old-player"])
})

test("a superseded attempt disposes its late node without touching the replacement", async () => {
  const pending = deferred(), released = []
  const old = ownVoiceStartupResource(pending.promise, p => released.push(p))
  const claim = old.claim(() => false)
  const replacement = ownVoiceStartupResource(Promise.resolve("new-player"), p => released.push(p))
  pending.resolve("late-old-player")
  assert.equal(await claim, null)
  assert.equal(await replacement.claim(() => true), "new-player")
  old.abandon()
  replacement.abandon()
  assert.deepEqual(released, ["late-old-player"])
})

test("a late resolution is discarded exactly once after abort before preload finishes", async () => {
  const pending = deferred(), released = []
  const lease = ownVoiceStartupResource(pending.promise, p => released.push(p))
  lease.abandon()
  pending.resolve("late-player")
  assert.equal(await lease.claim(() => true), null)
  assert.deepEqual(released, ["late-player"])
})

test("worklet rejection is handled immediately but surfaces when the current attempt claims", async () => {
  const error = Error("worklet failed")
  const lease = ownVoiceStartupResource(Promise.reject(error), () => assert.fail("no resource"))
  await new Promise(resolve => setImmediate(resolve))
  await assert.rejects(lease.claim(() => true), { message: "worklet failed" })
})

test("a late denied permission and cleanup errors cannot tear down a newer session", async () => {
  const pending = deferred()
  const old = ownVoiceStartupResource(pending.promise, () => { throw Error("disconnect error") })
  old.abandon()
  pending.reject(Error("obsolete permission denial"))
  assert.equal(await old.claim(() => true), null)
  const oldNode = ownVoiceStartupResource(Promise.resolve("old"), () => { throw Error("already disconnected") })
  assert.equal(await oldNode.claim(() => false), null)
})

test("late microphone permission stops only the obsolete stream before publication", () => {
  let oldStops = 0, newStops = 0
  const oldStream = { getTracks: () => [{ stop: () => oldStops++ }] }
  const newStream = { getTracks: () => [{ stop: () => newStops++ }] }
  assert.equal(admitVoiceMicrophone(oldStream, () => false), null)
  assert.equal(admitVoiceMicrophone(newStream, () => true), newStream)
  assert.equal(oldStops, 1)
  assert.equal(newStops, 0)
})


test("a failed playback recovery retries the same chunk before its untouched suffix", () => {
  const queue = [1, 2, 3, 4]
  const scheduled = []
  assert.equal(replayVoiceQueue(queue, chunk => {
    if (chunk === 2) { queue.push(chunk); return false }
    scheduled.push(chunk)
    return true
  }), false)
  assert.deepEqual(scheduled, [1])
  assert.deepEqual(queue, [2, 3, 4])
  assert.equal(replayVoiceQueue(queue, chunk => { scheduled.push(chunk); return true }), true)
  assert.deepEqual(scheduled, [1, 2, 3, 4])
  assert.deepEqual(queue, [])
})
