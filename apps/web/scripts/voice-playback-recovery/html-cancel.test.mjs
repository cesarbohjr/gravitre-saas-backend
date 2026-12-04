import { readFileSync } from "node:fs"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"

const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
const source = hook.match(/const playNext = useCallback\(([\s\S]+?)\n  }, \[clearStandbyAudio, emitOutputDiagnostic, preloadNextAudio\]\)/)?.[1]
assert.ok(source, "execute the production HTML audio callback")

function deferred() {
  let end, fail
  const promise = new Promise((resolve, reject) => { end = resolve; fail = reject })
  return { end, fail, promise }
}

function fixture({ unlock = async () => {} } = {}) {
  const errors = [], revoked = [], pending = []
  const ref = (current) => ({ current })
  const r = {
    playingRef: ref(false), playbackBlockedRef: ref(false), playbackGenerationRef: ref(1),
    audioQueueRef: ref(["old"]), standbyBlobRef: ref(null), standbyAudioRef: ref(null), standbyUrlRef: ref(null),
    audioElRef: ref(null), playingUrlRef: ref(null), playbackWiredRef: ref(false), analyserRef: ref(null),
    browserAudioPlaybackStartedRef: ref(false),
  }
  let run
  run = runInNewContext(`(${source}\n})`, {
    ...r, unlockVoicePlayback: unlock, clearStandbyAudio() {}, DOMException,
    Audio: class { src = ""; play() { const p = deferred(); pending.push(p); return p.promise } },
    URL: { createObjectURL: (segment) => `blob:${segment}`, revokeObjectURL: (url) => revoked.push(url) },
    optsRef: ref({ onError: (err) => errors.push(err) }), emitOutputDiagnostic() {}, setPlaybackBlocked() {},
    setLatency() {}, preloadNextAudio() {}, playNext: () => run(),
  })
  return { run, r, errors, revoked, pending }
}

test("a superseded unlock does not mark new playback inactive", async () => {
  const old = deferred()
  const f = fixture({ unlock: () => old.promise })
  const p = f.run()
  f.r.playbackGenerationRef.current += 1
  f.r.playingRef.current = true
  old.end()
  await p
  assert.equal(f.r.playingRef.current, true)
})

test("a canceled play rejection cannot requeue old audio or block the replacement", async () => {
  const f = fixture()
  const p = f.run()
  await new Promise(setImmediate)
  f.r.playbackGenerationRef.current += 1
  f.r.audioElRef.current = { src: "blob:new" }
  f.r.playingUrlRef.current = "blob:new"
  f.pending[0].fail(new DOMException("old aborted", "AbortError"))
  await p
  assert.equal(f.r.playingRef.current, true)
  assert.equal(f.r.playbackBlockedRef.current, false)
  assert.equal(f.r.playingUrlRef.current, "blob:new")
  assert.deepEqual(f.r.audioQueueRef.current, [])
  assert.deepEqual(f.errors, [])
})

test("an obsolete element error cannot advance or report failure on the next reply", async () => {
  const f = fixture()
  const p = f.run()
  await new Promise(setImmediate)
  const stale = f.r.audioElRef.current.onerror
  f.r.playbackGenerationRef.current += 1
  f.r.audioElRef.current = { src: "blob:new" }
  f.r.playingUrlRef.current = "blob:new"
  stale()
  f.pending[0].end()
  await p
  assert.equal(f.r.playingRef.current, true)
  assert.deepEqual(f.errors, [])
})

test("a current NotAllowedError still retains the segment for a real user gesture", async () => {
  const f = fixture()
  const p = f.run()
  await new Promise(setImmediate)
  f.pending[0].fail(new DOMException("gesture required", "NotAllowedError"))
  await p
  assert.equal(f.r.playbackBlockedRef.current, true)
  assert.equal(f.r.playingRef.current, false)
  assert.deepEqual(f.r.audioQueueRef.current, ["old"])
  assert.deepEqual(f.revoked, ["blob:old"])
})
