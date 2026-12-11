// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
const HANDOFF = "h".repeat(43)
const state = vi.hoisted(() => ({ code: "abc234", challenge: "", method: "S256", session: { access_token: "web-token" } as { access_token: string } | null }))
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

import { MobileConnect } from "@/components/connect/mobile-connect"
import { createCompanionHandoff, createCompanionSession } from "@/lib/companion-session"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLDivElement
const authorize = () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Authorize this phone") as HTMLButtonElement

beforeEach(() => {
  state.code = "abc234"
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

describe("phone sign-in page", () => {
  it("asks Core for a phone handoff bound to the phone's challenge, and the link carries no token", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ handoff_id: HANDOFF, expires_at: 1_900_000_000 }), { status: 200 }))
    vi.stubGlobal("fetch", fetchMock)
    const assign = vi.fn()
    vi.stubGlobal("location", { ...window.location, assign })
    await act(async () => root.render(<MobileConnect />))
    expect(host.textContent).toContain("ABC 234")
    await act(async () => authorize().click())
    const body = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body))
    expect(body).toEqual({ client: "mobile", code_challenge: CHALLENGE, code_challenge_method: "S256" })
    expect(assign).toHaveBeenCalledTimes(1)
    const link = new URL(assign.mock.calls[0][0] as string)
    expect(link.protocol).toBe("gravitre:")
    expect(link.searchParams.get("handoff_id")).toBe(HANDOFF)
    expect(link.searchParams.get("code")).toBe("ABC234")
    for (const secret of ["access_token", "refresh_token", "expires_at", "code_verifier", "code_challenge"]) expect(link.searchParams.has(secret)).toBe(false)
    expect(link.href).not.toContain("web-token")
  })

  it("never redirects on an answer that isn't a handoff, even one carrying tokens", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ access_token: "a", refresh_token: "r", expires_at: 1 }), { status: 200 })))
    const assign = vi.fn()
    vi.stubGlobal("location", { ...window.location, assign })
    await act(async () => root.render(<MobileConnect />))
    await act(async () => authorize().click())
    expect(assign).not.toHaveBeenCalled()
    expect(host.querySelector('[role="status"]')!.textContent).toContain("Your phone wasn't connected.")
  })

  it("an older phone app that sends no challenge (or not S256) is told to update, and nothing is sent", async () => {
    for (const [challenge, method] of [["", "S256"], [CHALLENGE, "plain"], ["short", "S256"]]) {
      state.challenge = challenge
      state.method = method
      const fetchMock = vi.fn()
      vi.stubGlobal("fetch", fetchMock)
      await act(async () => root.render(<MobileConnect />))
      expect(authorize().disabled).toBe(true)
      expect(host.textContent).toContain("older version of the Gravitre phone app")
      expect(fetchMock).not.toHaveBeenCalled()
    }
  })

  it("when Core refuses, says the phone wasn't connected, never shows the raw validation list, and keeps focus on it", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: [{ msg: "Input should be 'desktop' or 'extension'" }] }), { status: 422 })))
    const before = window.location.href
    await act(async () => root.render(<MobileConnect />))
    await act(async () => authorize().click())
    const status = host.querySelector('[role="status"]') as HTMLElement
    expect(status.textContent).toBe("Your phone wasn't connected. Could not create a session for this device. Try again.")
    expect(status.textContent).not.toContain("Input should be")
    expect(document.activeElement).toBe(status)
    expect(window.location.href).toBe(before)
    expect(authorize().disabled).toBe(false)
  })

  it("sends nothing without a code from the phone", async () => {
    state.code = ""
    const fetchMock = vi.fn()
    vi.stubGlobal("fetch", fetchMock)
    await act(async () => root.render(<MobileConnect />))
    expect(authorize().disabled).toBe(true)
    expect(host.textContent).toContain("Open this page from the sign-in button in the Gravitre phone app.")
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("offers sign-in that comes back to the same code", async () => {
    state.session = null
    await act(async () => root.render(<MobileConnect />))
    const link = host.querySelector("a") as HTMLAnchorElement
    expect(decodeURIComponent(link.getAttribute("href")!)).toBe(`/login?next=/mobile/connect?code=ABC234&code_challenge=${CHALLENGE}&code_challenge_method=S256`)
  })
})

describe("companion session errors", () => {
  it("keeps Core's sentence but never a validation list", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "This account has no email address" }), { status: 400 })))
    await expect(createCompanionSession("t", "extension")).rejects.toThrow("This account has no email address")
    await expect(createCompanionHandoff("t", "mobile", CHALLENGE)).rejects.toThrow("This account has no email address")
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: [{ msg: "x" }] }), { status: 422 })))
    await expect(createCompanionSession("t", "extension")).rejects.toThrow("Could not create a session for this device. Try again.")
    await expect(createCompanionHandoff("t", "mobile", CHALLENGE)).rejects.toThrow("Could not create a session for this device. Try again.")
  })
})
