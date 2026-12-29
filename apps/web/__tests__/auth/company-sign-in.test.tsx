// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  search: "",
  domains: vi.fn(),
  addDomain: vi.fn(),
  checkDomain: vi.fn(),
  removeDomain: vi.fn(),
  confirm: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
  verifyOtp: vi.fn(async () => ({ error: null })),
}))
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), push: vi.fn() }), useSearchParams: () => new URLSearchParams(mocks.search) }))
vi.mock("@/lib/supabaseClient", () => ({ supabaseClient: { auth: { signOut: vi.fn(), getUser: vi.fn() } } }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: null, loading: false }) }))
vi.mock("@/lib/api", () => ({ ssoApi: mocks }))
vi.mock("@/components/trust-safety/overlays/confirm", () => ({ confirmTrustSafety: mocks.confirm }))
vi.mock("@/components/trust-safety/overlays/toast", () => ({ toast: { success: mocks.success, error: mocks.error } }))
vi.mock("@supabase/ssr", () => ({ createServerClient: () => ({ auth: { verifyOtp: mocks.verifyOtp } }) }))

import { NextRequest } from "next/server"
import LoginPage from "@/app/(marketing)/login/page"
import { GET } from "@/app/auth/callback/route"
import { SignInDomains } from "@/components/trust-safety/sign-in-domains"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let page: HTMLDivElement
const show = (node: React.ReactNode) => act(async () => root.render(node))
const button = (text: string) => [...page.querySelectorAll("button")].find((el) => el.textContent?.trim().startsWith(text))!
const click = (text: string) => act(async () => button(text).click())
const type = (at: string, value: string) =>
  act(async () => {
    const field = page.querySelector<HTMLInputElement>(at)!
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, value)
    field.dispatchEvent(new Event("input", { bubbles: true }))
  })
const alert = () => page.querySelector('[role="alert"]')?.textContent

beforeEach(() => {
  mocks.search = ""
  page = document.body.appendChild(document.createElement("div"))
  root = createRoot(page)
})
afterEach(() => {
  act(() => root.unmount())
  page.remove()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe("signing in with a company", () => {
  it("asks for the email first, then says why it can't start", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ detail: "Your company hasn't set up sign in." }), { status: 404 }))
    vi.stubGlobal("fetch", fetch)
    await show(<LoginPage />)
    await click("Sign in with your company")
    expect(alert()).toContain("Enter your work email first")
    expect(fetch).not.toHaveBeenCalled()
    await type('input[type="email"]', " ana@acme.example ")
    await click("Sign in with your company")
    expect(fetch).toHaveBeenCalledWith("/api/auth/sso/start", expect.objectContaining({ body: JSON.stringify({ email: "ana@acme.example" }) }))
    expect(alert()).toBe("Your company hasn't set up sign in.")
    expect(button("Sign in with your company").disabled).toBe(false)
  })

  it("says plainly why a company's answer was refused, and nothing it was sent", async () => {
    mocks.search = "error=company_sign_in&reason=removed"
    await show(<LoginPage />)
    expect(alert()).toContain("You were removed from this workspace")
    mocks.search = "error=company_sign_in&reason=<b>pay here</b>"
    await show(<LoginPage key="again" />)
    expect(alert()).toBe("Sign in with your company didn't finish. Try again.")
  })

  it.each([
    ["/home", "/home"],
    ["//evil.example/x", "/welcome"],
    ["/\\evil.example", "/welcome"],
  ])("after signing in, %s leads to %s on this site", async (next, path) => {
    const answer = await GET(new NextRequest(`https://gravitre.app/auth/callback?token_hash=t&type=magiclink&next=${encodeURIComponent(next)}`))
    const went = new URL(answer.headers.get("location")!)
    expect(mocks.verifyOtp).toHaveBeenCalled()
    expect(went.pathname).toBe(path)
    expect(went.host).not.toContain("evil")
  })
})

describe("proving an email domain", () => {
  const one = { id: "d1", domain: "acme.example", verified_at: null, record_host: "_gravitre.acme.example", record_value: "gravitre-verify=abc" }

  it("shows the record to add, checks it and can remove the domain", async () => {
    mocks.domains.mockResolvedValue({ domains: [one] })
    mocks.checkDomain.mockResolvedValueOnce(one).mockResolvedValueOnce({ ...one, verified_at: "2026-12-29T00:00:00Z" })
    await show(<SignInDomains />)
    expect(page.textContent).toContain("Not verified")
    expect(page.textContent).toContain(one.record_host)
    expect(page.textContent).toContain(one.record_value)
    await click("Check DNS record")
    expect(mocks.error).toHaveBeenCalledWith(expect.stringContaining("wasn't found yet"))
    await click("Check DNS record")
    expect(mocks.success).toHaveBeenCalledWith("acme.example is verified")
    mocks.confirm.mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    await click("Remove")
    expect(mocks.removeDomain).not.toHaveBeenCalled()
    await click("Remove")
    expect(mocks.removeDomain).toHaveBeenCalledWith("d1")
  })

  it("says the list couldn't be loaded instead of showing none", async () => {
    mocks.domains.mockRejectedValueOnce(new Error("down")).mockResolvedValue({ domains: [] })
    await show(<SignInDomains />)
    expect(alert()).toBe("Your domains could not be loaded.")
    await click("Try again")
    expect(alert()).toBeUndefined()
    await type("#sso-domain", "acme.example")
    await click("Add domain")
    expect(mocks.addDomain).toHaveBeenCalledWith("acme.example")
  })
})
