// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { describe, expect, it, vi, afterEach, beforeEach } from "vitest"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { AccountDeletionRequestCard } from "@/components/gravitre/account/account-deletion-request-card"
import {
  ACCOUNT_DELETION_REQUEST_LIVE,
  handoverWorkspaces,
  formatRequestTime,
  type AccountDeletionRequestState,
} from "@/lib/account-deletion-request"

const REQ = { request_id: "req_mock_0001", created_at: "2026-12-13T18:30:00Z" }
const WS = [
  { id: "a", name: "Northwind Ops", member_count: 4 },
  { id: "b", name: "Solo", member_count: 0 },
]
const ALL: AccountDeletionRequestState[] = ["confirm", "handover", "received", "open", "unconfirmed", "refused", "signed_out"]
const ROOT = join(__dirname, "../..")

// eslint-disable-next-line @typescript-eslint/no-explicit-any
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let el: HTMLDivElement
beforeEach(() => { el = document.createElement("div"); document.body.append(el); root = createRoot(el) })
afterEach(() => { act(() => root.unmount()); el.remove() })
const render = (node: React.ReactNode) => act(() => root.render(node))
const buttons = () => Array.from(el.querySelectorAll("button"))
const button = (name: string) => buttons().find((b) => b.textContent === name) ?? null
const click = (n: Element) => act(() => (n as HTMLElement).click())
const text = () => el.textContent ?? ""

// Founder directive 7665552214: mock-only states; never record, notify or delete.
describe("account deletion request (mock only)", () => {
  it("is not live and the module has no endpoint or submit code", () => {
    expect(ACCOUNT_DELETION_REQUEST_LIVE).toBe(false)
    for (const f of ["lib/account-deletion-request.ts", "components/gravitre/account/account-deletion-request-card.tsx", "app/e2e/account-request/harness.tsx"]) {
      const src = readFileSync(join(ROOT, f), "utf8")
      expect(src).not.toMatch(/\bfetch\(|apiFetch|axios|\/api\/account|XMLHttpRequest|new WebSocket/)
    }
  })

  it.each(ALL)("%s renders with the preview notice and makes no request", (state) => {
    const fetchSpy = vi.spyOn(globalThis, "fetch")
    render(<AccountDeletionRequestCard state={state} request={REQ} soleAdminWorkspaces={WS} timeZone="UTC" onIntent={vi.fn()} />)
    expect(text()).toContain("Preview only")
    for (const b of buttons()) click(b)
    expect(fetchSpy).not.toHaveBeenCalled()
    fetchSpy.mockRestore()
  })

  it("confirm needs the acknowledgement before Request deletion", () => {
    const onIntent = vi.fn()
    render(<AccountDeletionRequestCard state="confirm" onIntent={onIntent} />)
    const btn = button("Request deletion")!
    expect(btn.disabled).toBe(true)
    click(el.querySelector('input[type="checkbox"]')!)
    expect(btn.disabled).toBe(false)
    click(btn)
    expect(onIntent).toHaveBeenCalledWith("request")
  })

  it("hand-over lists only workspaces with other members", () => {
    expect(handoverWorkspaces(WS).map((w) => w.name)).toEqual(["Northwind Ops"])
    render(<AccountDeletionRequestCard state="handover" soleAdminWorkspaces={WS} />)
    expect(el.querySelector("h2")?.textContent).toBe("You're the only admin of a workspace with other people in it")
    expect(text()).toContain("Northwind Ops")
    expect(text()).not.toContain("Solo")
  })

  it("unconfirmed offers Check status, never a retry", () => {
    render(<AccountDeletionRequestCard state="unconfirmed" />)
    expect(buttons().map((b) => b.textContent)).toEqual(["Check status"])
  })

  it("received shows the request and says nothing is deleted yet", () => {
    render(<AccountDeletionRequestCard state="received" request={REQ} timeZone="UTC" />)
    expect(text()).toContain("req_mock_0001")
    expect(text()).toContain("Nothing has been deleted yet")
    expect(formatRequestTime("nope")).toBeNull()
  })

  it("the harness page 404s without the Playwright flag", () => {
    const src = readFileSync(join(ROOT, "app/e2e/account-request/page.tsx"), "utf8")
    expect(src).toMatch(/notFound\(\)/)
    expect(src).toMatch(/PLAYWRIGHT_E2E/)
  })
})
