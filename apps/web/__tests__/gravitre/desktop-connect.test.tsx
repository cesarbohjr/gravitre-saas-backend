// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
const HANDOFF = "d".repeat(43)
const state = vi.hoisted(() => ({ code: "ABC234", challenge: "", method: "S256", session: { access_token: "web-token" } as { access_token: string } | null }))
vi.mock("next/navigation", () => ({
  useSearchParams: () => {
    const q = new URLSearchParams()
    if (state.code) q.set("code", state.code)
    if (state.challenge) { q.set("code_challenge", state.challenge); q.set("code_challenge_method", state.method) }
    return q
  },
}))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ session: state.session, loading: false }) }))
vi.mock("@/lib/org-context", () => ({ getSelectedOrgFromStorage: () => ({ id: "org-1" }) }))

import { DesktopConnectInner } from "@/components/connect/desktop-connect"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLDivElement
const authorize = () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Authorize Desktop") as HTMLButtonElement

beforeEach(() => {
  state.code = "ABC234"
  state.challenge = CHALLENGE
  state.method = "S256"
  state.session = { access_token: "web-token" }
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

describe("desktop sign-in page", () => {
  it("asks Core for a desktop handoff bound to the app's challenge, and the link carries no token", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ handoff_id: HANDOFF, expires_at: 1_900_000_000 }), { status: 200 }))
    vi.stubGlobal("fetch", fetchMock)
    const assign = vi.fn()
    vi.stubGlobal("location", { ...window.location, assign })
    await act(async () => root.render(<DesktopConnectInner />))
    await act(async () => authorize().click())
    const body = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body))
    expect(body).toEqual({ client: "desktop", code_challenge: CHALLENGE, code_challenge_method: "S256" })
    const link = new URL(assign.mock.calls[0][0] as string)
    expect(link.protocol).toBe("gravitre:")
    expect(link.searchParams.get("handoff_id")).toBe(HANDOFF)
    expect(link.searchParams.get("code")).toBe("ABC234")
    for (const secret of ["access_token", "refresh_token", "expires_at", "code_verifier", "code_challenge"]) expect(link.searchParams.has(secret)).toBe(false)
    expect(link.href).not.toContain("web-token")
  })

  it("never redirects on an answer that isn't a handoff, even one carrying tokens", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ access_token: "a", refresh_token: "r" }), { status: 200 })))
    const assign = vi.fn()
    vi.stubGlobal("location", { ...window.location, assign })
    await act(async () => root.render(<DesktopConnectInner />))
    await act(async () => authorize().click())
    expect(assign).not.toHaveBeenCalled()
  })

  it("an older desktop app that sends no S256 challenge is told to update, and nothing is sent", async () => {
    for (const [challenge, method] of [["", "S256"], [CHALLENGE, "plain"]]) {
      state.challenge = challenge
      state.method = method
      const fetchMock = vi.fn()
      vi.stubGlobal("fetch", fetchMock)
      await act(async () => root.render(<DesktopConnectInner />))
      expect(authorize().disabled).toBe(true)
      expect(host.textContent).toContain("older version of Gravitre Desktop")
      expect(fetchMock).not.toHaveBeenCalled()
    }
  })

  it("offers sign-in that comes back to the same code and challenge", async () => {
    state.session = null
    await act(async () => root.render(<DesktopConnectInner />))
    const link = host.querySelector("a") as HTMLAnchorElement
    expect(decodeURIComponent(link.getAttribute("href")!)).toBe(`/login?next=/desktop/connect?code=ABC234&code_challenge=${CHALLENGE}&code_challenge_method=S256`)
  })
})
