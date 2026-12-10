// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { savePendingSignIn } from "@companion/session"
import { App } from "../App"
import { completeSignIn } from "../lib/sign-in"
import { createVerifierVault } from "../lib/handoff"
import { memorySecureStore } from "../lib/secure-store"
import { createSessionKeeper } from "../lib/session-keeper"
import { phoneProfile, phoneStartupBlock, PHONE_IDENTIFIERS, PRODUCTION_PROFILE, type PhoneProfile } from "../lib/profile"
import type { SecureStore } from "../lib/secure-store"
import { StartupGate } from "../screens/StartupGate"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const QA_ENV = { VITE_GRAVITRE_PROFILE: "qa", VITE_GRAVITRE_QA_APP_BASE: "https://qa.gravitre.test", VITE_GRAVITRE_QA_API_BASE: "https://qa-api.gravitre.test" }
const QA = phoneProfile(QA_ENV) as PhoneProfile

function nativeStore(initial?: object): SecureStore & { values: Map<string, string> } {
  const values = new Map<string, string>(initial ? [["session", JSON.stringify(initial)]] : [])
  return { kind: "native", values, async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
}

const sessionFor = (p: PhoneProfile) => ({
  accessToken: "access", refreshToken: "refresh", expiresAt: null, orgId: "org-a", environment: "production", apiBase: p.apiBase, appBase: p.appBase,
})

function link(scheme: string, code: string) {
  return `${scheme}://auth?${new URLSearchParams({
    handoff_id: "H".repeat(43), org_id: "org-a", code,
    api_base: PRODUCTION_PROFILE.apiBase, app_base: PRODUCTION_PROFILE.appBase,
  })}`
}

beforeEach(() => { localStorage.clear() })

describe("phone build profile (same rule as desktop)", () => {
  it("is production by default, and a QA build never falls back to production", () => {
    expect(phoneProfile({})).toBe(PRODUCTION_PROFILE)
    expect("error" in phoneProfile({ VITE_GRAVITRE_PROFILE: "qa" })).toBe(true)
    expect("error" in phoneProfile({ ...QA_ENV, VITE_GRAVITRE_QA_API_BASE: PRODUCTION_PROFILE.apiBase })).toBe(true)
    expect("error" in phoneProfile({ ...QA_ENV, VITE_GRAVITRE_QA_APP_BASE: "http://qa.gravitre.test" })).toBe(true)
    expect(QA).toMatchObject({ name: "qa", scheme: "gravitre-qa", appBase: "https://qa.gravitre.test", apiBase: "https://qa-api.gravitre.test" })
  })

  it("refuses to start when the build profile doesn't match the phone app it was packaged as", () => {
    expect(phoneStartupBlock(PRODUCTION_PROFILE, PHONE_IDENTIFIERS.production)).toBeNull()
    expect(phoneStartupBlock(QA, PHONE_IDENTIFIERS.qa)).toBeNull()
    expect(phoneStartupBlock(PRODUCTION_PROFILE, PHONE_IDENTIFIERS.qa)).toMatch(/QA app/)
    expect(phoneStartupBlock(QA, PHONE_IDENTIFIERS.production)).toMatch(/production Gravitre app/)
    expect(phoneStartupBlock(PRODUCTION_PROFILE, "app.gravitre.desktop")).toMatch(/won't start/)
    expect(phoneStartupBlock(PRODUCTION_PROFILE, null)).toMatch(/won't start/)
    expect(phoneStartupBlock({ error: "no QA origin" }, PHONE_IDENTIFIERS.qa)).toBe("no QA origin")
  })
})

describe("QA sign-in and storage isolation", () => {
  it("a QA build answers only gravitre-qa:// links, redeems only with QA Core and keeps its own origins", async () => {
    const fetchMock = vi.fn(async () => Response.json({ access_token: "a", refresh_token: "r", expires_at: 2_000_000_000 }))
    vi.stubGlobal("fetch", fetchMock)
    const vault = createVerifierVault(memorySecureStore())
    await vault.put("v".repeat(43))
    savePendingSignIn("ABC123")
    expect((await completeSignIn(link("gravitre", "ABC123"), vault, QA)).kind).toBe("invalid")
    expect(fetchMock).not.toHaveBeenCalled()
    const ok = await completeSignIn(link("gravitre-qa", "ABC123"), vault, QA)
    expect(ok.kind).toBe("signed_in")
    if (ok.kind === "signed_in") expect(ok.session).toMatchObject({ apiBase: QA.apiBase, appBase: QA.appBase })
    expect(fetchMock.mock.calls.map((c) => (c as unknown as [string])[0])).toEqual([`${QA.apiBase}/api/auth/companion-handoff`])
    vi.unstubAllGlobals()
  })

  it("the production build refuses a QA link", async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal("fetch", fetchMock)
    savePendingSignIn("ABC123")
    expect((await completeSignIn(link("gravitre-qa", "ABC123"), createVerifierVault(memorySecureStore()))).kind).toBe("invalid")
    expect(fetchMock).not.toHaveBeenCalled()
    vi.unstubAllGlobals()
  })

  it("each build restores only its own sessions and deletes the other's", async () => {
    const qaStore = nativeStore(sessionFor(PRODUCTION_PROFILE))
    expect(await createSessionKeeper(qaStore, QA).restore()).toBeNull()
    expect(qaStore.values.has("session")).toBe(false)

    const prodStore = nativeStore(sessionFor(QA))
    expect(await createSessionKeeper(prodStore, PRODUCTION_PROFILE).restore()).toBeNull()
    expect(prodStore.values.has("session")).toBe(false)

    const own = nativeStore(sessionFor(QA))
    expect(await createSessionKeeper(own, QA).restore()).toMatchObject({ apiBase: QA.apiBase })
  })
})

describe("QA app screens", () => {
  let host: HTMLDivElement
  let root: Root
  beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })
  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })

  it("a mismatched build shows why and never renders the app (no storage read, no request)", async () => {
    const child = vi.fn(() => <p>app</p>)
    await act(async () => root.render(<StartupGate profile={QA} readIdentifier={async () => PHONE_IDENTIFIERS.production}>{child}</StartupGate>))
    await flush()
    expect(host.querySelector("[role=alert]")?.textContent).toMatch(/production Gravitre app/)
    expect(child).not.toHaveBeenCalled()

    await act(async () => root.render(<StartupGate profile={QA} readIdentifier={async () => PHONE_IDENTIFIERS.qa}>{child}</StartupGate>))
    await flush()
    expect(host.textContent).toContain("app")
    expect(child).toHaveBeenCalledWith(QA)
  })

  it("the QA app sends sign-in to the QA web app and every request to the QA API only", async () => {
    const opened: string[] = []
    const hosts: string[] = []
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      hosts.push(new URL(url).origin)
      return Response.json(url.includes("/api/auth/me") ? { organizations: [] } : { approvals: [] })
    }))
    const signedOut = createSessionKeeper(nativeStore(), QA)
    await act(async () => root.render(<App keeper={signedOut} profile={QA} openWeb={async (u) => { opened.push(u); return true }} listenForLinks={() => () => {}} />))
    await flush()
    const start = [...host.querySelectorAll("button")].find((b) => b.textContent?.includes("Continue with your browser"))!
    await act(async () => start.click())
    await vi.waitFor(() => expect(opened).toHaveLength(1))
    expect(opened[0].startsWith(`${QA.appBase}/mobile/connect?code=`)).toBe(true)

    act(() => root.unmount())
    root = createRoot(host)
    const signedIn = createSessionKeeper(nativeStore(sessionFor(QA)), QA)
    await act(async () => root.render(<App keeper={signedIn} profile={QA} openWeb={async () => true} listenForLinks={() => () => {}} />))
    await flush(); await flush()
    expect(hosts.length).toBeGreaterThan(0)
    expect(hosts.every((h) => h === QA.apiBase)).toBe(true)
  })
})
