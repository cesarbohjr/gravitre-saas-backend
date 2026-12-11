// @vitest-environment jsdom
import { act, useEffect, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { APP_IDENTIFIERS, PRODUCTION_PROFILE, desktopProfile, type DesktopProfile } from "../lib/profile"
import { StartupGate } from "../StartupGate"

/**
 * QA isolation, end to end at the boundaries Front owns. With a missing or mismatched profile nothing
 * under the gate runs: no session restore, no sign-in, no release feed, no request. A correct QA app
 * restores only a session for its own origins; a session a production-profile build left in its
 * store is discarded unread, never used against production.
 */
const keychain = new Map<string, string>()
const invoke = vi.fn(async (cmd: string, args: { name: string; value?: string }) => {
  if (cmd === "secret_get") return keychain.get(args.name) ?? null
  if (cmd === "secret_set") return void keychain.set(args.name, args.value!)
  if (cmd === "secret_delete") return void keychain.delete(args.name)
  if (cmd === "uninstall_marker_state") return false // no uninstall since the last launch
  throw new Error(cmd)
})
vi.mock("@tauri-apps/api/core", () => ({ invoke }))

const QA_ENV = { VITE_GRAVITRE_PROFILE: "qa", VITE_GRAVITRE_QA_APP_BASE: "https://qa.gravitre.app", VITE_GRAVITRE_QA_API_BASE: "https://gravitre-saas-backend-qa.up.railway.app" }
const QA = desktopProfile(QA_ENV) as DesktopProfile
const KEY = "gravitre.desktop.session"
const PROD_API = PRODUCTION_PROFILE.apiBase

let fetchSpy: ReturnType<typeof vi.fn>
beforeEach(() => {
  ;(window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {}
  keychain.clear()
  localStorage.clear()
  invoke.mockClear()
  fetchSpy = vi.fn(async () => new Response("{}"))
  vi.stubGlobal("fetch", fetchSpy)
})
afterEach(() => {
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__
  vi.unstubAllGlobals()
})

async function session() {
  vi.resetModules()
  return import("../lib/session")
}
function stored(meta: Record<string, unknown>, tokens = { accessToken: "acc", refreshToken: "ref" }) {
  const storageGeneration = "gen-1"
  localStorage.setItem(KEY, JSON.stringify({ orgId: "org_a", environment: "production", expiresAt: null, ...meta, storageGeneration }))
  keychain.set("session", JSON.stringify({ ...tokens, storageGeneration }))
}

describe("missing or mismatched profile: zero calls of any kind", () => {
  let root: Root | null = null
  let host: HTMLDivElement
  afterEach(() => { act(() => root?.unmount()); host?.remove(); root = null })
  /** Stands in for the app: on mount it restores a session and asks production for the release feed. */
  function Probe() {
    useEffect(() => {
      void invoke("secret_get", { name: "session" })
      void fetch(`${PROD_API}/api/auth/companion-refresh`)
      void fetch(PRODUCTION_PROFILE.releaseFeed)
    }, [])
    return <p>app</p>
  }
  const mount = async (node: ReactNode) => {
    host = document.createElement("div")
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(node) })
    await act(async () => { await Promise.resolve() })
  }
  const cases: [string, DesktopProfile | { error: string }, () => Promise<string>][] = [
    ["QA package, profile missing (reads as production)", desktopProfile({}), async () => APP_IDENTIFIERS.qa],
    ["QA package, QA origins missing", desktopProfile({ VITE_GRAVITRE_PROFILE: "qa" }), async () => APP_IDENTIFIERS.qa],
    ["production package built with the QA profile", QA, async () => APP_IDENTIFIERS.production],
    ["identity can't be read", QA, async () => { throw new Error("no tauri") }],
    ["unknown identity", PRODUCTION_PROFILE, async () => "com.example.other"],
  ]
  for (const [name, profile, readIdentifier] of cases) {
    it(`${name}: blocked, and nothing is fetched, restored or opened`, async () => {
      await mount(<StartupGate profile={profile} readIdentifier={readIdentifier}><Probe /></StartupGate>)
      expect(host.querySelector('[role="alert"]')).not.toBeNull()
      expect(host.textContent).not.toContain("app​")
      expect(fetchSpy).not.toHaveBeenCalled()
      expect(invoke).not.toHaveBeenCalled()
    })
  }
  it("positive control: a matching QA app starts, and only then does the app run", async () => {
    await mount(<StartupGate profile={QA} readIdentifier={async () => APP_IDENTIFIERS.qa}><Probe /></StartupGate>)
    expect(fetchSpy).toHaveBeenCalledTimes(2)
    expect(invoke).toHaveBeenCalledTimes(1)
  })
})

describe("session restore is bound to this build's profile", () => {
  it("a QA app discards a production session left in its store, without reading its tokens", async () => {
    stored({ apiBase: PROD_API, appBase: "https://gravitre.app" })
    const s = await session()
    expect(await s.restoreSession(QA)).toBeNull()
    // The uninstall-marker check (no credential involved) comes first; no secret is ever read.
    expect(invoke.mock.calls.map(([cmd]) => cmd)).toEqual(["uninstall_marker_state", "secret_delete"])
    expect(localStorage.getItem(KEY)).toBeNull()
    expect(keychain.has("session")).toBe(false)
    expect(fetchSpy).not.toHaveBeenCalled()
  })
  it("a QA app restores its own QA session", async () => {
    stored({ apiBase: QA.apiBase, appBase: QA.appBase })
    const s = await session()
    expect(await s.restoreSession(QA)).toMatchObject({ accessToken: "acc", apiBase: QA.apiBase, appBase: QA.appBase })
  })
  it("a QA session without an app origin gets the QA origin, never production's", async () => {
    stored({ apiBase: QA.apiBase })
    const s = await session()
    expect((await s.restoreSession(QA))?.appBase).toBe(QA.appBase)
  })
  it("a QA session pointing its web links at production is discarded", async () => {
    stored({ apiBase: QA.apiBase, appBase: "https://gravitre.app" })
    const s = await session()
    expect(await s.restoreSession(QA)).toBeNull()
  })
  it("production restores its own session and refuses a non-Gravitre origin", async () => {
    stored({ apiBase: PROD_API, appBase: "https://gravitre.app" })
    expect((await (await session()).restoreSession(PRODUCTION_PROFILE))?.apiBase).toBe(PROD_API)
    stored({ apiBase: "https://evil.example.com", appBase: "https://gravitre.app" })
    expect(await (await session()).restoreSession(PRODUCTION_PROFILE)).toBeNull()
  })
  it("a profile error restores nothing and touches no credential", async () => {
    stored({ apiBase: QA.apiBase, appBase: QA.appBase })
    const s = await session()
    expect(await s.restoreSession({ error: "no QA origin" })).toBeNull()
    expect(invoke).not.toHaveBeenCalled()
    expect(keychain.has("session")).toBe(true)
  })
})

describe("QA and production stay separate", () => {
  it("own identifier, callback scheme, origins and release feed", () => {
    expect(APP_IDENTIFIERS.qa).not.toBe(APP_IDENTIFIERS.production)
    expect(QA.scheme).not.toBe(PRODUCTION_PROFILE.scheme)
    for (const k of ["appBase", "apiBase", "releaseFeed"] as const) expect(QA[k]).not.toBe(PRODUCTION_PROFILE[k])
  })
})
