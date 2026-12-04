import { readFileSync } from "node:fs"
import { stripTypeScriptTypes } from "node:module"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"
const source = readFileSync(new URL("../../lib/voice-blocked-pcm.ts", import.meta.url), "utf8")
const fn = runInNewContext(stripTypeScriptTypes(source).replace("export function", "function") + "\nretainBlockedPcmAfterCut")
const packet = (replyId) => ({ replyId, pcm: new Int16Array([7]), sampleRate: 24000 })
test("inactive blocked output cannot later play the interrupted reply", () => {
  const next = packet(11)
  assert.deepEqual(Array.from(fn([packet(9), packet(10), packet(null), next], 10)), [next])
})
test("legacy unstamped cuts drop everything without claiming ownership", () => {
  assert.deepEqual(Array.from(fn([packet(9), packet(10)], null)), [])
})
test("the socket cut prunes held PCM even when the player is not active", () => {
  const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
  const cut = hook.slice(hook.indexOf('if (kind === "speech.interrupted") {'), hook.indexOf('if (kind === "audio")'))
  assert.match(cut, /pcmBlockedQueueRef.current = retainBlockedPcmAfterCut\([\s\S]+?if \(agentSpeakingRef.current/)
  assert.match(hook,/enqueuePcm\(pcm, sampleRate, replyId\)/)
  assert.match(hook,/enqueuePcm\(chunk.pcm, chunk.sampleRate, chunk.replyId\)/)
})
