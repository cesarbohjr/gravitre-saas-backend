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
  const listener = () => ({ addListener: () => {} })
  const chrome = {
    runtime: {
      onInstalled: listener(), onStartup: listener(), onMessage: listener(),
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
  return { store, send, requests, settings }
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
