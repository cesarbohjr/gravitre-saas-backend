import assert from "node:assert/strict"
import { registerHooks } from "node:module"
import test from "node:test"
import { createApprovalWindow, APPROVAL_UNDO_MS } from "../src/lib/approval-window.ts"

const hook = registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith("@web/")) {
      return nextResolve(new URL(`../../web/${specifier.slice(5)}.ts`, import.meta.url).href, context)
    }
    // Source files import their siblings without an extension, as the bundler allows.
    if (/^\.\.?\//.test(specifier) && !/\.[cm]?[jt]sx?$/.test(specifier) && context.parentURL?.endsWith(".ts")) {
      return nextResolve(`${specifier}.ts`, context)
    }
    return nextResolve(specifier, context)
  },
})
const { createApi, DesktopSessionChangedError } = await import("../src/lib/api.ts")
hook.deregister()

function timerFixture() {
  let id = 0
  const callbacks = new Map()
  const queue = createApprovalWindow((fn, ms) => {
    assert.equal(ms, APPROVAL_UNDO_MS)
    callbacks.set(++id, fn)
    return id
  }, key => callbacks.delete(key))
  return { queue, callbacks }
}

test("Undo and a workspace reset discard already queued timer callbacks", async () => {
  const { queue, callbacks } = timerFixture()
  const ran = []
  const undo = queue.schedule("a", () => ran.push("a"))
  const dispatchedUndo = callbacks.get(1)
  assert.equal(undo(), true)
  queue.schedule("b", () => ran.push("b"))
  const dispatchedReset = callbacks.get(2)
  queue.cancelAll()
  await dispatchedUndo()
  await dispatchedReset()
  assert.deepEqual(ran, [])
})

test("an in-flight approval is not repeated and a stale Undo cannot cancel it", async () => {
  const { queue, callbacks } = timerFixture()
  let release
  const work = new Promise(resolve => { release = resolve })
  const undo = queue.schedule("a", () => work)
  assert.equal(queue.schedule("a", () => assert.fail()), null)
  const sent = callbacks.get(1)()
  assert.equal(undo(), false)
  assert.equal(queue.schedule("a", () => assert.fail()), null)
  release()
  await sent
  assert.equal(typeof queue.schedule("a", () => {}), "function")
})

const session = (orgId, expiresAt = null) => ({
  accessToken: "test-access", refreshToken: "test-refresh", expiresAt,
  orgId, environment: "sandbox", apiBase: "http://127.0.0.1:65531", appBase: "https://gravitre.app",
})

test("approved action uses the original workspace; a changed scope before send issues no POST", async (t) => {
  let current = session("original")
  const calls = []
  t.mock.method(globalThis, "fetch", (url, init) => {
    calls.push([url, init.headers.get("x-org-id"), init.headers.get("x-environment")])
    return Promise.resolve(Response.json({ status: "pending_approval" }))
  })
  const api = createApi({ get: () => current, set: s => { current = s } })
  let generation = 0
  const expiredIntent = api.approve("a", () => generation === 0)
  generation++
  current = session("replacement")
  await assert.rejects(expiredIntent, DesktopSessionChangedError)
  assert.deepEqual(calls, [])
  assert.equal((await api.approve("b", () => generation === 1)).status, "pending_approval")
  assert.deepEqual(calls, [["http://127.0.0.1:65531/api/approvals/b/approve", "replacement", "sandbox"]])
})

test("an old in-flight refresh cannot restore a previous workspace or send an approval", async (t) => {
  let current = session("original", 1)
  let release
  const requests = []
  t.mock.method(globalThis, "fetch", (url) => {
    requests.push(url)
    return new Promise(resolve => { release = resolve })
  })
  const api = createApi({ get: () => current, set: s => { current = s } })
  const result = api.approve("a", () => current.orgId === "original")
  const replacement = session("replacement")
  current = replacement
  release(Response.json({ access_token: "fresh", refresh_token: "fresh-refresh", expires_at: 100 }))
  await assert.rejects(result, DesktopSessionChangedError)
  // The previous workspace is not restored and no approval is sent. The same sign-in keeps the
  // rotated tokens: its old refresh token is spent, so dropping them would sign it out later.
  assert.equal(current.orgId, "replacement")
  assert.equal(current.accessToken, "fresh")
  assert.equal(current.refreshToken, "fresh-refresh")
  assert.deepEqual(requests, ["http://127.0.0.1:65531/api/auth/companion-refresh"])
})

test("a 401 from an obsolete approval cannot refresh or sign out the replacement", async (t) => {
  let current = session("original")
  const requests = []
  let release
  t.mock.method(globalThis, "fetch", (url) => {
    requests.push(url)
    return new Promise(resolve => { release = resolve })
  })
  const api = createApi({ get: () => current, set: s => { current = s } })
  const result = api.approve("a", () => current.orgId === "original")
  await Promise.resolve()
  const replacement = session("replacement")
  current = replacement
  release(new Response(null, {status: 401}))
  await assert.rejects(result, DesktopSessionChangedError)
  assert.equal(current, replacement)
  assert.equal(requests.length, 1)
})
