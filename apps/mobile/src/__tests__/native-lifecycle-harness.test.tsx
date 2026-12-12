// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { App } from "../App"
import { challengeFor, createVerifierVault } from "../lib/handoff"
import { createSessionKeeper } from "../lib/session-keeper"
import { phoneProfile, PRODUCTION_PROFILE, type PhoneProfile } from "../lib/profile"
import type { SecureStore } from "../lib/secure-store"
import { signOutButton } from "./helpers/switch-workspace"
import { LIFECYCLE_CASES, runLifecycle, type LifecycleHost, type LifecycleSnapshot } from "../../qa/native-lifecycle/scenarios"

/**
 * Browser tier of the native lifecycle harness: the real App, a QA profile, Core's handoff contract
 * as published, and a simulated process restart (unmount, then a new keeper and vault over the same
 * secure storage and pending sign-in). This is not native evidence; native hosts run the same cases.
 */
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const QA = phoneProfile({ VITE_GRAVITRE_PROFILE: "qa", VITE_GRAVITRE_QA_APP_BASE: "https://qa.gravitre.test", VITE_GRAVITRE_QA_API_BASE: "https://qa-api.gravitre.test" }) as PhoneProfile
const TOKENS = { access: "qa-lifecycle-access-token", refresh: "qa-lifecycle-refresh-token" }

function browserHost(profile: PhoneProfile) {
  const values = new Map<string, string>()
  const secure: SecureStore = { kind: "native", async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
  const spent = new Set<string>()
  let challenge: string | null = null
  let redemptions = 0
  const origins: string[] = []
  const opened: string[] = []
  let deliver: ((url: string) => void) | null = null
  // The device clock: advanceClock moves Date.now forward, as a phone left alone would.
  let clockOffset = 0
  const realNow = Date.now.bind(Date)
  vi.spyOn(Date, "now").mockImplementation(() => realNow() + clockOffset)
  let host: HTMLDivElement | null = null
  let root: Root | null = null
  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  const settle = async () => { for (let i = 0; i < 4; i++) await flush() }

  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const u = new URL(url)
    origins.push(u.origin)
    if (u.pathname === "/api/auth/companion-handoff") {
      redemptions++
      const body = JSON.parse(String(init.body)) as Record<string, string>
      if (spent.has(body.handoff_id)) return Response.json({ detail: "expired" }, { status: 410 })
      spent.add(body.handoff_id)
      if (body.client !== "mobile" || !challenge || (await challengeFor(body.code_verifier)) !== challenge) return Response.json({ detail: "mismatch" }, { status: 403 })
      return Response.json({ access_token: TOKENS.access, refresh_token: TOKENS.refresh, expires_at: Math.floor(Date.now() / 1000) + 3600 })
    }
    if (u.pathname === "/api/auth/me") return Response.json({ user_id: "u-qa", email: "qa@example.test", org_id: "org-qa-lifecycle", organizations: [{ id: "org-qa-lifecycle", name: "QA lifecycle", role: "admin" }] })
    if (u.pathname === "/api/auth/companion-logout") return new Response(null, { status: 204 })
    if (u.pathname.startsWith("/api/approvals")) return Response.json({ approvals: [] })
    return Response.json({})
  }))

  const lifecycle: LifecycleHost = {
    platform: "browser",
    profile,
    async launch(options) {
      host = document.createElement("div")
      document.body.append(host)
      root = createRoot(host)
      const keeper = createSessionKeeper(secure, profile)
      const vault = createVerifierVault(secure)
      // Like the deep-link plugin: the launch URL first (getCurrent), then links while running (onOpenUrl).
      const listenForLinks = (handle: (url: string) => void) => {
        deliver = handle
        if (options?.url) queueMicrotask(() => handle(options.url!))
        return () => { deliver = null }
      }
      await act(async () => root!.render(<App keeper={keeper} profile={profile} vault={vault} openWeb={async (u) => { opened.push(u); return true }} listenForLinks={listenForLinks} />))
      await settle()
    },
    async terminate() {
      act(() => root?.unmount())
      host?.remove()
      root = null; host = null; deliver = null
    },
    async startSignIn() {
      const start = [...host!.querySelectorAll("button")].find((b) => b.textContent?.includes("Continue with your browser"))
      if (!start) throw new Error("no sign-in button")
      const before = opened.length
      await act(async () => start.click())
      await vi.waitFor(() => expect(opened.length).toBeGreaterThan(before))
      const connect = new URL(opened[opened.length - 1])
      challenge = connect.searchParams.get("code_challenge")
      return { code: connect.searchParams.get("code")! }
    },
    async advanceClock(ms) {
      clockOffset += ms
    },
    async deliverLink(url) {
      await act(async () => deliver?.(url))
      await settle()
    },
    async signOut() {
      const button = await signOutButton(host!)
      await act(async () => button.click())
      await settle()
    },
    async snapshot(): Promise<LifecycleSnapshot> {
      const raw = values.get("session")
      const stored = raw ? (JSON.parse(raw) as { apiBase: string; appBase: string }) : null
      return {
        // The signed-in shell has the account button; the sign-in and code screens do not.
        signedIn: !!host?.querySelector(".avatar-btn"),
        storedApiBase: stored?.apiBase ?? null,
        storedAppBase: stored?.appBase ?? null,
        redemptions,
        requestOrigins: [...new Set(origins)],
        waitingForBrowser: !!host?.querySelector(".code-page"),
        offersStartAgain: [...(host?.querySelectorAll("button") ?? [])].some((b) => b.textContent?.includes("Continue with your browser")),
        saysSignInEnded: [...(host?.querySelectorAll(".signin [role=status]") ?? [])].some((n) => /timed out|expired|took longer|refused|Start again/i.test(n.textContent ?? "")),
      }
    },
  }
  return { lifecycle, values }
}

beforeEach(() => { localStorage.clear(); sessionStorage.clear() })
afterEach(() => { document.body.innerHTML = ""; vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe("native lifecycle harness, browser tier (QA build)", () => {
  it("runs the five lifecycle cases and every check passes", async () => {
    const { lifecycle } = browserHost(QA)
    const results = await runLifecycle(lifecycle)
    expect(results.map((r) => r.id)).toEqual(LIFECYCLE_CASES.map((c) => c.id))
    for (const r of results) expect({ id: r.id, status: r.status, failed: r.checks.filter((c) => !c.ok) }).toEqual({ id: r.id, status: "pass", failed: [] })
  })

  it("its report carries no token, refresh token or verifier", async () => {
    const { lifecycle, values } = browserHost(QA)
    const report = JSON.stringify(await runLifecycle(lifecycle))
    expect(report).not.toContain(TOKENS.access)
    expect(report).not.toContain(TOKENS.refresh)
    for (const v of values.values()) expect(report).not.toContain(v)
    expect(report).not.toContain("code_verifier")
  })

  it("refuses to run against a production build: every case is blocked, nothing is driven", async () => {
    const { lifecycle } = browserHost(PRODUCTION_PROFILE as PhoneProfile)
    const launch = vi.spyOn(lifecycle, "launch")
    const results = await runLifecycle(lifecycle)
    expect(results.every((r) => r.status === "blocked")).toBe(true)
    expect(launch).not.toHaveBeenCalled()
  })
})
