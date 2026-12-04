import { readFileSync } from "node:fs"
import { stripTypeScriptTypes } from "node:module"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"
const source = readFileSync(new URL("../../lib/voice-playback-unlock.ts", import.meta.url), "utf8")
const create = runInNewContext(stripTypeScriptTypes(source).replace(/^export /gm, "") +
  "\n(typeof createVoiceOutputObserver === 'function' ? createVoiceOutputObserver : null)")
function fixture() {
  const ctx = { state: "suspended" }, attempts = [], events = []
  let current = true
  const observe = create(ctx, () => current, () => new Promise((done) => attempts.push(done)),
    () => events.push("blocked"), () => events.push("running"))
  return { ctx, attempts, events, observe, detach: () => { current = false } }
}

test("a delayed failed resume cannot undo a newer restored output event", async () => {
  const f = fixture()
  f.observe()
  f.ctx.state = "running"
  f.observe()
  f.attempts[0](false)
  await new Promise(setImmediate)
  assert.deepEqual(f.events, ["running"])
})

test("only the latest own-context attempt can ask for Enable sound", async () => {
  const f = fixture()
  f.observe()
  f.ctx.state = "interrupted"
  f.observe()
  f.attempts[0](false)
  await new Promise(setImmediate)
  assert.deepEqual(f.events, [])
  f.attempts[1](false)
  await new Promise(setImmediate)
  assert.deepEqual(f.events, ["blocked"])
})

test("closed or replaced context cannot flag output blocked", async () => {
  const f = fixture()
  f.observe()
  f.detach()
  f.ctx.state = "closed"
  f.attempts[0](false)
  await new Promise(setImmediate)
  assert.deepEqual(f.events, [])
})

test("the production browser session waits on a context-scoped observer", () => {
  const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
  assert.match(hook, /const onOutputStateChange = createVoiceOutputObserver\(/)
  assert.match(hook, /ctx.addEventListener\("statechange", onOutputStateChange\)/)
})
