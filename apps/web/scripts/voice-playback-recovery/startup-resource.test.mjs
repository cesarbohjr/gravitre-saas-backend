import { readFileSync } from "node:fs"
import { stripTypeScriptTypes } from "node:module"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"
const file = new URL("../../lib/voice-startup-resource.ts", import.meta.url)
const create = runInNewContext(stripTypeScriptTypes(readFileSync(file, "utf8")).replace(/^export /gm, "") + "\nownVoiceStartupResource")
function deferred() {
  let resolve
  const ready = new Promise((r) => { resolve = r })
  return { ready, resolve }
}
test("canceled permission prompt disposes worklet creation that arrives later once", async () => {
  const d = deferred()
  let count = 0
  const owner = create(d.ready)
  owner.cancel()
  d.resolve({ dispose: () => { count++ } })
  assert.equal(await owner.take(), null)
  owner.cancel()
  assert.equal(count, 1)
})
test("already-created yet unclaimed graph is stopped immediately", async () => {
  let count = 0
  const owner = create(Promise.resolve({ dispose: () => { count++ } }))
  await new Promise(setImmediate)
  owner.cancel()
  assert.equal(count, 1)
})
test("claimed player is not disposed by startup cleanup; failures still reach current owner", async () => {
  let count = 0
  const player = { dispose: () => { count++ } }
  const owner = create(Promise.resolve(player))
  assert.equal(await owner.take(), player)
  owner.cancel()
  assert.equal(await owner.take(), null)
  assert.equal(count, 0)
  await assert.rejects(create(Promise.reject(new Error("failed graph"))).take(), /failed graph/)
})
test("production fires pending cleanup both on teardown and on early startup exit", () => {
  const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
  assert.match(hook, /startupPlayer = ownVoiceStartupResource\(createVoicePcmPlayer/)
  assert.match(hook, /pcmPlayerStartupCancelRef.current\?\.\(\)[\s\S]{0,100}pcmPlayerRef.current\?\.dispose\(\)/)
  assert.match(hook, /finally \{\s*startupPlayer\?\.cancel\(\)/)
})
