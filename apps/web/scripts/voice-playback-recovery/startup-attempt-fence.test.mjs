import { readFileSync } from "node:fs"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"
const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
const body = hook.slice(hook.indexOf("  const startPipecat ="), hook.indexOf("  // Assigned after definition"))
const failure = body.match(/    \} catch \(err\) \{([\s\S]+?)    \} finally/)?.[1]
const firstPcm = body.match(/        onPcm: \(pcm\) => \{([\s\S]+?)\n        \},\n        onLevels:/)?.[1]
assert.ok(failure && firstPcm)
test("an obsolete permission failure does not tear down or report against the newer session", () => {
  const events = []
  const fn = runInNewContext(`(err) => {${failure}}`, {
    isCurrentStartup: () => false, sessionWantedRef: {current:true},
    teardownMic: () => events.push("teardown"), activeRef: {current:true},
    setIsActive: () => events.push("active"), setPresence: () => events.push("presence"),
    optsRef: {current:{onError: () => events.push("error")}},
  })
  fn(new Error("obsolete permission denial"))
  assert.deepEqual(events, [])
})
test("microphone packets from an old capture cannot reach the replacement socket", () => {
  const sent = []
  const fn = runInNewContext(`(pcm) => {${firstPcm}}`, {
    isCurrentStartup: () => true, micMutedRef: {current:false}, WebSocket: {OPEN:1},
    ws: {readyState:1,send: () => sent.push("old")},
    wsRef: { current: {readyState:1,send: () => sent.push("new")} },
    encodePipecatAudioMessage: () => "pcm",
  })
  fn(new Int16Array([1]))
  assert.deepEqual(sent, [])
})
test("Stop releases the starting slot without letting an old completion release a new one", () => {
  assert.match(hook, /const stop = useCallback\(\(\) => \{[\s\S]+?startupEpochRef.current \+= 1\s+startingRef.current = false/)
  assert.match(hook, /if \(startupEpoch === startupEpochRef.current\) startingRef.current = false/)
})
