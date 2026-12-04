import { readFileSync } from "node:fs"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"

const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
const source = hook.match(/const resumeBlockedPlayback = useCallback\(([\s\S]+?)\n  }, \[emitOutputDiagnostic, enqueuePcm, playNext\]\)/)?.[1]
assert.ok(source, "execute the production recovery callback")

function deferred() {
  let done
  const promise = new Promise((resolve) => { done = resolve })
  return { done, promise }
}

function fixture({ ctx, unlock, ensure } = {}) {
  const events = []
  const pcmBlockedQueueRef = { current: [{ pcm: [1], sampleRate: 24000 }] }
  const playbackGenerationRef = { current: 2 }
  const pcmPlaybackEpochRef = { current: 4 }
  const audioCtxRef = { current: ctx ?? { state: "running" } }
  const playbackBlockedRef = { current: true }
  const outputFailureNotifiedRef = { current: true }
  const run = runInNewContext(`(${source}\n})`, {
    audioCtxRef, playbackBlockedRef, playbackGenerationRef, pcmPlaybackEpochRef, pcmBlockedQueueRef,
    outputFailureNotifiedRef, unlockVoicePlayback: unlock ?? (async () => audioCtxRef.current),
    ensureAudioOutputRunning: ensure ?? (async () => false),
    setPlaybackBlocked: (value) => events.push(["blocked", value]),
    emitOutputDiagnostic: (stage) => events.push([stage]),
    enqueuePcm: (pcm) => events.push(["pcm", pcm[0]]),
    playNext: () => events.push(["play"]),
  })
  return { events, run, audioCtxRef, playbackBlockedRef, pcmBlockedQueueRef, pcmPlaybackEpochRef, playbackGenerationRef }
}

test("a canceled PCM recovery cannot drain audio belonging to the next reply", async () => {
  const unlock = deferred()
  const f = fixture({ unlock: () => unlock.promise })
  const run = f.run()
  f.pcmPlaybackEpochRef.current += 1
  f.pcmBlockedQueueRef.current = [{ pcm: [2], sampleRate: 24000 }]
  unlock.done(f.audioCtxRef.current)
  await run
  assert.deepEqual(f.events, [])
  assert.equal(f.pcmBlockedQueueRef.current.length, 1)
  assert.equal(f.playbackBlockedRef.current, true)
})

test("the shared fallback clock does not substitute for the session output clock", async () => {
  const f = fixture({ ctx: { state: "suspended" }, unlock: async () => ({ state: "running" }) })
  await f.run()
  assert.deepEqual(f.events, [["blocked", true]])
  assert.equal(f.pcmBlockedQueueRef.current.length, 1)
})

test("a context replacement during resume leaves the new session alone", async () => {
  const gate = deferred()
  const oldContext = { state: "suspended" }
  const f = fixture({ ctx: oldContext, unlock: () => gate.promise })
  const run = f.run()
  await Promise.resolve()
  f.audioCtxRef.current = { state: "running" }
  oldContext.state = "running"
  gate.done(true)
  await run
  assert.deepEqual(f.events, [])
})

test("duplicate unlock completions drain the same PCM payload only once", async () => {
  const gate = deferred()
  const f = fixture({ unlock: () => gate.promise })
  const both = [f.run(), f.run()]
  gate.done(f.audioCtxRef.current)
  await Promise.all(both)
  assert.equal(f.events.filter(([name]) => name === "pcm").length, 1)
  assert.equal(f.events.filter(([name]) => name === "playback_recovered").length, 1)
})
