// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const deepLink = vi.hoisted(() => ({ handler: null as null | ((urls: string[]) => void) }))
vi.mock("@tauri-apps/api/core", () => ({ invoke: async () => { throw new Error("no native shell in tests") } }))
vi.mock("@tauri-apps/plugin-deep-link", () => ({
  getCurrent: async () => [],
  onOpenUrl: async (h: (urls: string[]) => void) => { deepLink.handler = h; return () => {} },
}))

import App from "../App"
import { challengeFor, connectQuery, heldChallenge, HANDOFF_EXPIRED, HANDOFF_LOST, HANDOFF_REFUSED, dropVerifier } from "../lib/handoff"
import { loadPendingSignIn } from "../lib/session"
import { PRODUCTION_PROFILE } from "../lib/profile"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const HANDOFF = "D".repeat(43)
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })
const authLink = (code: string, extra: Record<string, string> = {}) =>
  `gravitre://auth?${new URLSearchParams({ handoff_id: HANDOFF, org_id: "org-1", code, environment: "production", ...extra })}`

describe("desktop sign-in through Core's handoff", () => {
  let root: Root
  let host: HTMLDivElement
  let opened: string[]
  let redeemed: Array<Record<string, string>>
  let handoffAnswer: (body: Record<string, string>) => Promise<Response>

  beforeEach(async () => {
    localStorage.clear()
    dropVerifier()
    deepLink.handler = null
    opened = []
    redeemed = []
    vi.stubGlobal("open", (url: string) => { opened.push(url); return null })
    handoffAnswer = async () => json({ access_token: "desk-access", refresh_token: "desk-refresh", expires_at: Math.floor(Date.now() / 1000) + 3600 })
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/api/auth/companion-handoff")) {
        const body = JSON.parse(String(init!.body)) as Record<string, string>
        redeemed.push(body)
        return handoffAnswer(body)
      }
      return json({})
    }))
    host = document.createElement("div")
    document.body.append(host)
    root = createRoot(host)
    await act(async () => root.render(<App />))
    await vi.waitFor(() => expect(deepLink.handler).not.toBeNull())
  })
  afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals() })

  const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.trim() === text) as HTMLButtonElement | undefined
  const startSignIn = async () => {
    await act(async () => button("Sign in with your browser")!.click())
    await vi.waitFor(() => expect(opened).toHaveLength(1))
    return new URL(opened[0])
  }
  const deliver = async (url: string) => {
    await act(async () => { deepLink.handler!([url]); await new Promise((r) => setTimeout(r, 20)) })
  }

  it("sends only the code and S256 challenge to the browser, then redeems the handoff once as client desktop", async () => {
    const connect = await startSignIn()
    expect(connect.origin + connect.pathname).toBe(`${PRODUCTION_PROFILE.appBase}/desktop/connect`)
    const code = connect.searchParams.get("code")!
    const challenge = connect.searchParams.get("code_challenge")!
    expect(connect.search.slice(1)).toBe(connectQuery(code, challenge))
    expect(heldChallenge(code)).toBe(challenge)

    await deliver(authLink(code))
    expect(redeemed).toHaveLength(1)
    expect(redeemed[0]).toMatchObject({ client: "desktop", handoff_id: HANDOFF })
    expect(await challengeFor(redeemed[0].code_verifier)).toBe(challenge)
    // The verifier never left the app: not in the browser URL, not in web storage.
    expect(opened[0]).not.toContain(redeemed[0].code_verifier)
    expect(JSON.stringify({ ...localStorage })).not.toContain(redeemed[0].code_verifier)
    await vi.waitFor(() => expect(host.textContent).toContain("You're signed in"))
    expect(loadPendingSignIn()).toBeNull()

    // A second copy of the link finds no sign-in to finish and calls Core no more.
    await deliver(authLink(code))
    expect(redeemed).toHaveLength(1)
  })

  it("a link that carries a token is refused outright, and Core is not called", async () => {
    const code = (await startSignIn()).searchParams.get("code")!
    await deliver(authLink(code, { access_token: "t", refresh_token: "r" }))
    expect(redeemed).toHaveLength(0)
    expect(host.textContent).toContain("came from an older Gravitre page")
    expect(host.textContent).not.toContain("You're signed in")
    expect(loadPendingSignIn()?.code).toBe(code)
  })

  it("410 and 403 end the sign-in without a retry, and the screen offers a fresh start", async () => {
    for (const [status, text] of [[410, HANDOFF_EXPIRED], [403, HANDOFF_REFUSED]] as const) {
      opened = []
      redeemed = []
      handoffAnswer = async () => json({ detail: "x" }, status)
      if (!button("Sign in with your browser")) await act(async () => button("Cancel")!.click())
      const code = (await startSignIn()).searchParams.get("code")!
      await deliver(authLink(code))
      expect(redeemed).toHaveLength(1)
      expect(host.textContent).toContain(text)
      expect(button("Sign in with your browser")).toBeDefined()
      expect(heldChallenge(code)).toBeNull()
    }
  })

  it("reopened after a restart, the app doesn't show a sign-in it can no longer finish", async () => {
    const code = (await startSignIn()).searchParams.get("code")!
    expect(host.textContent).toContain("Finish signing in in your browser")
    act(() => root.unmount())
    dropVerifier() // what a restart does to memory
    root = createRoot(host)
    await act(async () => root.render(<App />))
    await vi.waitFor(() => expect(button("Sign in with your browser")).toBeDefined())
    expect(host.textContent).not.toContain("Finish signing in in your browser")
    expect(loadPendingSignIn()).toBeNull()
    expect(code).toMatch(/^[A-Z0-9]{6}$/)
  })

  it("after a restart the verifier is gone: the waiting sign-in is dropped and a late link is not redeemed", async () => {
    const code = (await startSignIn()).searchParams.get("code")!
    dropVerifier() // what a restart does to memory
    await deliver(authLink(code))
    expect(redeemed).toHaveLength(0)
    expect(host.textContent).toContain(HANDOFF_LOST)
  })
})
