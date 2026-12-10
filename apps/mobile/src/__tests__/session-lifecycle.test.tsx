// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { loadPendingSignIn, savePendingSignIn } from "@companion/session"
import { challengeFor } from "../lib/handoff"
import { HANDOFF_EXPIRED, HANDOFF_REFUSED } from "../lib/sign-in"
import { createVerifierVault } from "../lib/handoff"
import { App } from "../App"
import { createSessionKeeper, SESSION_ENDED } from "../lib/session-keeper"
import type { SecureStore } from "../lib/secure-store"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const API = "https://api.gravitre.app"
const session = {
  accessToken: "access-1", refreshToken: "refresh-1", expiresAt: null as number | null,
  orgId: "org-a", environment: "production", apiBase: API, appBase: "https://gravitre.app",
}
const me = { user_id: "u-1", email: "op@example.com", org_id: "org-a", organizations: [{ id: "org-a", name: "Acme", role: "admin" }] }

function nativeStore(initial?: object): SecureStore & { values: Map<string, string> } {
  const values = new Map<string, string>(initial ? [["session", JSON.stringify(initial)]] : [])
  return { kind: "native", values, async get(n) { return values.get(n) ?? null }, async set(n, v) { values.set(n, v) }, async delete(n) { values.delete(n) } }
}

const stored = (s: { values: Map<string, string> }) => {
  const raw = s.values.get("session")
  return raw ? JSON.parse(raw) : null
}

function webStorageText(): string {
  let all = ""
  for (let i = 0; i < localStorage.length; i++) all += `${localStorage.key(i)}=${localStorage.getItem(localStorage.key(i)!)}`
  for (let i = 0; i < sessionStorage.length; i++) all += `${sessionStorage.key(i)}=${sessionStorage.getItem(sessionStorage.key(i)!)}`
  return all
}

const HANDOFF = "H".repeat(43)
function authLink(code: string, scheme = "gravitre") {
  return `${scheme}://auth?${new URLSearchParams({
    handoff_id: HANDOFF, org_id: "org-a", code,
    environment: "production", api_base: API, app_base: "https://gravitre.app",
  })}`
}

describe("phone session keeper: storage rules", () => {
  it("refuses, and deletes, a stored session whose tokens would go to an origin sign-in doesn't accept", async () => {
    for (const apiBase of ["https://evil.example", "http://api.gravitre.app"]) {
      const secure = nativeStore({ ...session, apiBase })
      const keeper = createSessionKeeper(secure)
      expect(await keeper.restore()).toBeNull()
      expect(secure.values.has("session")).toBe(false)
    }
  })

  it("writes land in the order they were made, so an older refresh token is never stored last", async () => {
    const values = new Map<string, string>()
    const releases: Array<() => void> = []
    const slow: SecureStore = {
      kind: "native",
      async get(n) { return values.get(n) ?? null },
      set(n, v) { return new Promise<void>((r) => releases.push(() => { values.set(n, v); r() })) },
      async delete(n) { values.delete(n) },
    }
    const keeper = createSessionKeeper(slow)
    const older = keeper.save({ ...session, orgId: "org-b" })
    keeper.set({ ...session, orgId: "org-b", accessToken: "access-2", refreshToken: "refresh-2" })
    // Only the first write has started; the second waits for it.
    await vi.waitFor(() => expect(releases).toHaveLength(1))
    await new Promise((r) => setTimeout(r, 5))
    expect(releases).toHaveLength(1)
    releases[0]()
    await older
    await vi.waitFor(() => expect(releases).toHaveLength(2))
    releases[1]()
    await vi.waitFor(() => expect(JSON.parse(values.get("session")!).refreshToken).toBe("refresh-2"))
  })
})

describe("phone session lifecycle in the app", () => {
  let host: HTMLDivElement
  let root: Root
  let calls: Array<{ path: string; auth: string | null; body?: string }>
  let refreshAnswer: () => Response | Promise<Response>
  // Core's handoff, as published: one redemption, the verifier's S256 must match the challenge the browser carried.
  let handoffChallenge: string | null
  let handoffSpent: boolean
  let handoffAnswer: (body: Record<string, string>) => Promise<Response>
  let logoutAnswer: () => Response
  let logoutSawStored: boolean | null
  let currentSecure: { values: Map<string, string> } | null = null

  beforeEach(() => {
    localStorage.clear(); sessionStorage.clear()
    calls = []
    logoutAnswer = () => new Response(null, { status: 204 })
    logoutSawStored = null
    handoffChallenge = null
    handoffSpent = false
    handoffAnswer = async (body) => {
      if (handoffSpent || body.handoff_id !== HANDOFF) return Response.json({ detail: "expired" }, { status: 410 })
      handoffSpent = true
      if (body.client !== "mobile" || !handoffChallenge || (await challengeFor(body.code_verifier)) !== handoffChallenge) return Response.json({ detail: "mismatch" }, { status: 403 })
      return Response.json({ access_token: "link-access", refresh_token: "link-refresh", expires_at: Math.floor(Date.now() / 1000) + 3600 })
    }
    refreshAnswer = () => Response.json({ access_token: "access-2", refresh_token: "refresh-2", expires_at: Math.floor(Date.now() / 1000) + 3600 })
    host = document.createElement("div")
    document.body.append(host)
    root = createRoot(host)
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      const path = new URL(url).pathname
      calls.push({ path, auth: new Headers(init.headers).get("authorization"), body: typeof init.body === "string" ? init.body : undefined })
      if (path === "/api/auth/companion-refresh") return refreshAnswer()
      if (path === "/api/auth/companion-logout") { logoutSawStored = currentSecure?.values.has("session") ?? null; return logoutAnswer() }
      if (path === "/api/auth/companion-handoff") return handoffAnswer(JSON.parse(String(init.body)))
      if (path === "/api/auth/me") return Response.json(me)
      if (path.startsWith("/api/approvals")) return Response.json({ approvals: [] })
      return Response.json({})
    }))
  })
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  const render = async (secure: SecureStore & { values?: Map<string, string> }, links: (h: (u: string) => void) => () => void = () => () => {}) => {
    currentSecure = secure.values ? (secure as { values: Map<string, string> }) : null
    const keeper = createSessionKeeper(secure)
    await act(async () => root.render(<App keeper={keeper} openWeb={async () => true} listenForLinks={links} />))
    await flush(); await flush(); await flush()
    return keeper
  }

  it("persists across launches: a second launch restores the session from secure storage only", async () => {
    const secure = nativeStore(session)
    await render(secure)
    expect(host.textContent).not.toContain("Sign in to Gravitre")
    expect(calls.some((c) => c.path === "/api/approvals" && c.auth === "Bearer access-1")).toBe(true)
    expect(webStorageText()).not.toContain("access-1")
  })

  it("refreshes a session about to expire once, through Core, and keeps the new tokens in secure storage", async () => {
    const secure = nativeStore({ ...session, expiresAt: Math.floor(Date.now() / 1000) + 30 })
    await render(secure)
    const refreshes = calls.filter((c) => c.path === "/api/auth/companion-refresh")
    expect(refreshes).toHaveLength(1)
    expect(JSON.parse(refreshes[0].body!)).toEqual({ refresh_token: "refresh-1" })
    const after = calls.slice(calls.indexOf(refreshes[0]) + 1).filter((c) => c.path !== "/api/auth/companion-refresh")
    expect(after.length).toBeGreaterThan(0)
    expect(after.every((c) => c.auth === "Bearer access-2")).toBe(true)
    await vi.waitFor(() => expect(stored(secure)).toMatchObject({ accessToken: "access-2", refreshToken: "refresh-2" }))
    expect(webStorageText()).not.toMatch(/access-|refresh-/)
  })

  it("when Core refuses the refresh, signs out, clears secure storage and says why", async () => {
    refreshAnswer = () => Response.json({ detail: "Session expired. Sign in again." }, { status: 401 })
    const secure = nativeStore({ ...session, expiresAt: Math.floor(Date.now() / 1000) + 30 })
    await render(secure)
    expect(host.textContent).toContain("Sign in to Gravitre")
    expect(host.textContent).toContain(SESSION_ENDED)
    expect(secure.values.has("session")).toBe(false)
  })

  it("sign out removes the tokens and the pending sign-in, and isn't reported as an ended session", async () => {
    const secure = nativeStore(session)
    savePendingSignIn("ABC123")
    await render(secure)
    const signOut = [...host.querySelectorAll("button")].find((b) => b.textContent === "Sign out")!
    await act(async () => signOut.click())
    await flush()
    expect(host.textContent).toContain("Sign in to Gravitre")
    expect(host.textContent).not.toContain(SESSION_ENDED)
    expect(secure.values.has("session")).toBe(false)
    expect(webStorageText()).not.toContain("ABC123")

    // Core is asked once to revoke this phone's session, after the phone has forgotten it.
    await vi.waitFor(() => expect(calls.filter((c) => c.path === "/api/auth/companion-logout")).toHaveLength(1))
    expect(calls.find((c) => c.path === "/api/auth/companion-logout")!.auth).toBe("Bearer access-1")
    expect(logoutSawStored).toBe(false)
  })

  it("signing out works even when Core can't be reached to revoke the session", async () => {
    logoutAnswer = () => { throw new TypeError("offline") }
    const secure = nativeStore(session)
    await render(secure)
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Sign out")!.click())
    await flush(); await flush()
    expect(host.textContent).toContain("Sign in to Gravitre")
    expect(secure.values.has("session")).toBe(false)
    expect(calls.filter((c) => c.path === "/api/auth/companion-logout")).toHaveLength(1)
  })

  it("back from the background with an expired session: refreshes once, then re-reads the lists with the new tokens", async () => {
    const secure = nativeStore(session)
    const keeper = await render(secure)
    // The phone sat in the background until the access token was about to expire.
    calls = []
    await act(async () => { await keeper.save({ ...keeper.get()!, expiresAt: Math.floor(Date.now() / 1000) + 30 }) })
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true })
    // Foreground and reconnect arrive together, as they often do on a phone.
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); window.dispatchEvent(new Event("online")) })
    await flush(); await flush(); await flush()
    expect(calls.filter((c) => c.path === "/api/auth/companion-refresh")).toHaveLength(1)
    const refreshAt = calls.findIndex((c) => c.path === "/api/auth/companion-refresh")
    const reads = calls.slice(refreshAt + 1).filter((c) => c.path.startsWith("/api/approvals"))
    expect(reads.length).toBeGreaterThan(0)
    expect(reads.every((c) => c.auth === "Bearer access-2")).toBe(true)
    await vi.waitFor(() => expect(stored(secure)).toMatchObject({ refreshToken: "refresh-2" }))
  })

  it("signing out while a refresh is in flight stays signed out: the late tokens are never stored or used", async () => {
    let answer!: () => void
    refreshAnswer = () => new Promise<Response>((r) => (answer = () => r(Response.json({ access_token: "access-2", refresh_token: "refresh-2", expires_at: Math.floor(Date.now() / 1000) + 3600 }))))
    const secure = nativeStore({ ...session, expiresAt: Math.floor(Date.now() / 1000) + 30 })
    const keeper = await render(secure)
    expect(typeof answer).toBe("function")
    const signOut = [...host.querySelectorAll("button")].find((b) => b.textContent === "Sign out")!
    await act(async () => signOut.click())
    await flush()
    const before = calls.length
    await act(async () => { answer(); await new Promise((r) => setTimeout(r, 20)) })
    await flush()
    expect(keeper.get()).toBeNull()
    expect(secure.values.has("session")).toBe(false)
    expect(host.textContent).toContain("Sign in to Gravitre")
    expect(host.textContent).not.toContain(SESSION_ENDED)
    expect(calls.slice(before).some((c) => c.auth === "Bearer access-2")).toBe(false)
  })

  it("signs in end to end through Core's handoff: only the challenge leaves the phone, the link carries no token, a replay is refused", async () => {
    const secure = nativeStore()
    let deliver: (u: string) => void = () => {}
    const opened: string[] = []
    const keeper = createSessionKeeper(secure)
    await act(async () => root.render(<App keeper={keeper} vault={createVerifierVault(secure)} openWeb={async (u) => { opened.push(u); return true }} listenForLinks={(h) => { deliver = h; return () => {} }} />))
    await flush(); await flush()
    expect(host.textContent).toContain("Sign in to Gravitre")
    const start = [...host.querySelectorAll("button")].find((b) => b.textContent === "Sign in with your browser")!
    await act(async () => start.click())
    await vi.waitFor(() => expect(opened).toHaveLength(1))
    await flush()

    // What the browser is given: the code and the S256 challenge. The verifier waits in secure storage.
    const connect = new URL(opened[0])
    expect(connect.pathname).toBe("/mobile/connect")
    expect(connect.searchParams.get("code_challenge_method")).toBe("S256")
    handoffChallenge = connect.searchParams.get("code_challenge")
    const verifier = secure.values.get("signin_verifier")!
    expect(verifier).toMatch(/^[A-Za-z0-9_-]{43}$/)
    expect(await challengeFor(verifier)).toBe(handoffChallenge)
    expect(opened[0]).not.toContain(verifier)
    expect(webStorageText()).not.toContain(verifier)
    const code = connect.searchParams.get("code")!

    await act(async () => deliver(authLink(code, "gravitre-qa")))
    await flush()
    expect(secure.values.has("session")).toBe(false)

    await act(async () => deliver(authLink(code)))
    await flush(); await flush(); await flush()
    const redeem = calls.filter((c) => c.path === "/api/auth/companion-handoff")
    expect(redeem).toHaveLength(1)
    expect(JSON.parse(redeem[0].body!)).toEqual({ client: "mobile", handoff_id: HANDOFF, code_verifier: verifier })
    expect(stored(secure)).toMatchObject({ accessToken: "link-access", refreshToken: "link-refresh", orgId: "org-a" })
    // The verifier is gone once used, and tokens go to secure storage only.
    expect(secure.values.has("signin_verifier")).toBe(false)
    expect(webStorageText()).not.toMatch(/link-access|link-refresh/)

    await act(async () => root.unmount())
    root = createRoot(host)
    const empty = nativeStore()
    await render(empty, (h) => { h(authLink(code)); return () => {} })
    expect(empty.values.has("session")).toBe(false)
    expect(host.textContent).toContain("didn't start that sign-in")
    expect(calls.filter((c) => c.path === "/api/auth/companion-handoff")).toHaveLength(1)
  })

  it("when Core answers 410 or 403, the phone stays signed out and says to start again", async () => {
    for (const [status, text] of [[410, HANDOFF_EXPIRED], [403, HANDOFF_REFUSED]] as const) {
      localStorage.clear()
      const secure = nativeStore()
      let deliver: (u: string) => void = () => {}
      handoffAnswer = async () => Response.json({ detail: "x" }, { status })
      const keeper = createSessionKeeper(secure)
      await act(async () => root.render(<App key={status} keeper={keeper} vault={createVerifierVault(secure)} openWeb={async () => true} listenForLinks={(h) => { deliver = h; return () => {} }} />))
      await flush(); await flush()
      await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Sign in with your browser")!.click())
      await vi.waitFor(() => expect(loadPendingSignIn()).not.toBeNull())
      const code = loadPendingSignIn()!.code
      await act(async () => deliver(authLink(code)))
      await flush(); await flush()
      expect(host.textContent).toContain(text)
      expect(host.textContent).toContain("Sign in with your browser")
      expect(secure.values.has("session")).toBe(false)
      expect(secure.values.has("signin_verifier")).toBe(false)
    }
  })

  it("never writes a token to the console during sign-in, refresh or sign-out", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m).mockImplementation(() => {}))
    const secure = nativeStore({ ...session, expiresAt: Math.floor(Date.now() / 1000) + 30 })
    await render(secure)
    const signOut = [...host.querySelectorAll("button")].find((b) => b.textContent === "Sign out")!
    await act(async () => signOut.click())
    const printed = JSON.stringify(spies.flatMap((s) => s.mock.calls))
    expect(printed).not.toMatch(/access-1|access-2|refresh-1|refresh-2/)
  })
})
