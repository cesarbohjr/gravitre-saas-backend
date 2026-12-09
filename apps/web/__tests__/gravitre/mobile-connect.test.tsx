// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({ code: "abc234", session: { access_token: "web-token" } as { access_token: string } | null }))
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(state.code ? { code: state.code } : {}) }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ session: state.session, loading: false }) }))
vi.mock("@/lib/org-context", () => ({ getSelectedOrgFromStorage: () => ({ id: "org-1" }) }))

import { MobileConnect } from "@/app/mobile/connect/page"
import { createCompanionSession } from "@/lib/companion-session"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLDivElement
const authorize = () => [...host.querySelectorAll("button")].find((b) => b.textContent === "Authorize this phone") as HTMLButtonElement

beforeEach(() => {
  state.code = "abc234"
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
  it("asks Core for a phone session, not a desktop one, and shows the code to compare", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: [{ msg: "Input should be 'desktop' or 'extension'" }] }), { status: 422 }))
    vi.stubGlobal("fetch", fetchMock)
    await act(async () => root.render(<MobileConnect />))
    expect(host.textContent).toContain("ABC 234")
    await act(async () => authorize().click())
    const body = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body))
    expect(body).toEqual({ client: "mobile" })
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
    expect(decodeURIComponent(link.getAttribute("href")!)).toBe("/login?next=/mobile/connect?code=ABC234")
  })
})

describe("companion session errors", () => {
  it("keeps Core's sentence but never a validation list", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "This account has no email address" }), { status: 400 })))
    await expect(createCompanionSession("t", "mobile")).rejects.toThrow("This account has no email address")
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: [{ msg: "x" }] }), { status: 422 })))
    await expect(createCompanionSession("t", "mobile")).rejects.toThrow("Could not create a session for this device. Try again.")
  })
})
