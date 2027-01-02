// The extension's sign-in hand-off: only gravitre.app may give it a session, and only for
// Gravitre's own API and app. Runs the real background.js against a stand-in for chrome.*.
import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import vm from "node:vm"

const HERE = dirname(fileURLToPath(import.meta.url))
const SRC = readFileSync(join(HERE, "..", "background.js"), "utf8")
const API = "https://gravitre-saas-backend-production.up.railway.app"

function load(stored = {}) {
  const store = { ...stored }
  let external = null
  let internal = null
  const listener = () => ({ addListener: () => {} })
  const chrome = {
    runtime: {
      onInstalled: listener(), onStartup: listener(),
      onMessage: { addListener: (fn) => { internal = fn } },
      id: "extid", getURL: (p) => `chrome-extension://extid/${p}`,
      onMessageExternal: { addListener: (fn) => { external = fn } },
      getManifest: () => ({ version: "test" }),
    },
    alarms: { create: () => {}, onAlarm: listener() },
    commands: { onCommand: listener() },
    action: { setBadgeText: async () => {}, setBadgeBackgroundColor: async () => {} },
    storage: { local: {
      get: async (keys) => Object.fromEntries((Array.isArray(keys) ? keys : [keys]).filter((k) => k in store).map((k) => [k, store[k]])),
      set: async (v) => { Object.assign(store, v) },
      remove: async () => {},
    } },
    sidePanel: { open: async () => {}, setPanelBehavior: async () => {} },
    tabs: { query: async () => [] },
  }
  const requests = []
  const fetch = async (url) => { requests.push(String(url)); return new Response("{}", { status: 401 }) }
  const ctx = vm.createContext({ chrome, fetch, console, setTimeout, clearTimeout, URL, Response, navigator: { onLine: true } })
  vm.runInContext(SRC, ctx, { filename: "background.js" })
  const send = (message, origin) => new Promise((resolve) => { external(message, { origin }, resolve) })
  const settings = () => vm.runInContext("getSettings()", ctx)
  const ask = (message, sender) => new Promise((resolve) => {
    if (!internal(message, sender, resolve)) resolve(undefined)
  })
  return { store, send, requests, settings, ask }
}

const handoff = (extra = {}) => ({ type: "GRAVITRE_AUTH", accessToken: "tok", refreshToken: "ref", orgId: "org_a", apiBase: API, appBase: "https://gravitre.app", ...extra })

test("gravitre.app can hand over a session for Gravitre's API", async () => {
  const x = load()
  assert.equal((await x.send(handoff(), "https://gravitre.app")).ok, true)
  assert.equal(x.store.accessToken, "tok")
  assert.equal(x.store.apiBase, API)
})

test("any other site is refused and nothing is stored, a shared preview host included", async () => {
  for (const origin of ["https://evil.vercel.app", "http://localhost:3000", "https://gravitre.app.evil.com", undefined]) {
    const x = load()
    const res = await x.send(handoff(), origin)
    assert.equal(res.ok, false, String(origin))
    assert.equal(x.store.accessToken, undefined, String(origin))
  }
})

test("gravitre.app can't point the extension at another API or app", async () => {
  for (const extra of [{ apiBase: "https://evil.example" }, { appBase: "https://evil.example" }, { apiBase: `${API}.evil.example` }]) {
    const x = load()
    const res = await x.send(handoff(extra), "https://gravitre.app")
    assert.equal(res.ok, false, JSON.stringify(extra))
    assert.equal(x.store.accessToken, undefined, JSON.stringify(extra))
  }
})

test("a session an older build stored for another API is not used", async () => {
  const x = load({ accessToken: "tok", refreshToken: "ref", orgId: "org_a", apiBase: "https://evil.example", appBase: "https://gravitre.app" })
  const cfg = await x.settings()
  assert.equal(cfg.accessToken, "", "treated as signed out")
  assert.equal(cfg.refreshToken, "")
  assert.equal(cfg.apiBase, API, "requests can only go to Gravitre")
  const ok = load({ accessToken: "tok", orgId: "org_a", apiBase: `${API}/`, appBase: "https://gravitre.app" })
  assert.equal((await ok.settings()).accessToken, "tok", "a Gravitre session still works")
})

test("the store manifest lets only gravitre.app talk to the extension", () => {
  const m = JSON.parse(readFileSync(join(HERE, "..", "manifest.json"), "utf8"))
  assert.deepEqual(m.externally_connectable.matches, ["https://gravitre.app/*"])
  for (const h of m.host_permissions) assert.ok(!/vercel\.app|localhost/.test(h), h)
})

const PANEL = { id: "extid", url: "chrome-extension://extid/sidepanel.html" }
const PAGE = { id: "extid", url: "https://www.linkedin.com/in/someone", tab: { id: 7 } }
const signedIn = { accessToken: "tok", orgId: "org_a", apiBase: API, appBase: "https://gravitre.app" }

test("a script on another site can't approve, run, chat, read conversations, sign out or switch workspace", async () => {
  for (const type of ["DECIDE_APPROVAL", "EXECUTE_ACTION", "EXECUTE_WORKFLOW", "CHAT", "LOAD_MESSAGES", "LIST_CONVERSATIONS", "SIGN_OUT", "SWITCH_ORG", "GET_SESSION", "REGISTER_SITE"]) {
    const x = load(signedIn)
    const res = await x.ask({ type, id: "apr_1", decision: "approve", orgId: "org_b" }, PAGE)
    assert.equal(res?.ok, false, type)
    assert.deepEqual(x.requests, [], `${type}: nothing sent to Gravitre`)
    assert.equal(x.store.accessToken, "tok", `${type}: session untouched`)
    assert.equal(x.store.orgId, "org_a", `${type}: workspace untouched`)
  }
})

test("the side panel still can, and a page script can still ask for what it needs", async () => {
  const x = load(signedIn)
  await x.ask({ type: "LIST_APPROVALS" }, PANEL)
  assert.ok(x.requests.some((u) => u.startsWith(`${API}/api/approvals`)), "the side panel's request goes out")
  const y = load(signedIn)
  await y.ask({ type: "ENRICH", payload: { fullName: "Dana" } }, PAGE)
  assert.ok(y.requests.length > 0, "ENRICH from a page script still reaches Gravitre")
})

test("the briefing is asked for only in the workspace on screen, and never by a web page", async () => {
  const panel = { id: "extid", url: "chrome-extension://extid/sidepanel.html" }
  for (const type of ["GET_BRIEFING", "READ_BUSINESS"]) {
    const x = load({ accessToken: "tok", orgId: "org_b", apiBase: API, appBase: "https://gravitre.app" })
    assert.equal((await x.ask({ type, orgId: "org_a" }, panel)).ok, false, type)
    assert.deepEqual(x.requests, [], "a switched workspace is not asked")
    const page = await x.ask({ type, orgId: "org_b" }, { id: "extid", url: "https://evil.example/", tab: { id: 1 } })
    assert.notEqual(page?.ok, true, type)
    assert.deepEqual(x.requests, [], "a web page's script is not answered")
    await x.ask({ type, orgId: "org_b" }, panel)
    assert.ok(x.requests[0]?.includes("/api/intelligence/overview"), type)
  }
})
