// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { scopeKey } from "@companion/recovery"
import { normalizeApproval, type Approval } from "@web/components/approvals/decision-queue/model"
import { Approvals } from "../screens/Approvals"
import { allowApprove } from "./helpers/lock"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const scope = scopeKey("org-1", "production")
const write = normalizeApproval({
  id: "ap-1",
  title: "Send renewal email",
  status: "pending",
  gate_type: "chat_connector_write",
  environment: "production",
  context: { action: "send_email", label: "Send email", integration: "gmail", args: { to: "buyer@example.com", subject: "Renewal" }, risk_level: "medium", run_id: "run-9" },
  policy: { source: "hitl_default", required_approvals: 1 },
})
let pending: Approval[] = [write]
let root: Root
let host: HTMLDivElement

function fakeApi(approve: () => Promise<Record<string, unknown>> = async () => ({ success: true })) {
  return {
    approvals: vi.fn(async () => pending),
    approvalHistory: vi.fn(async () => [] as Approval[]),
    approve: vi.fn(approve),
    reject: vi.fn(async (_id: string, _comment: string) => {}),
  }
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const button = (label: string) => [...host.querySelectorAll("button")].find((b) => b.textContent === label) as HTMLButtonElement | undefined
const render = async (api: ReturnType<typeof fakeApi>, extra: Record<string, unknown> = {}) => {
  await act(async () => root.render(<Approvals api={api} scope={scope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline {...extra} />))
  await flush()
}
const openFirst = async () => {
  await act(async () => (host.querySelector(".ap-row") as HTMLButtonElement).click())
}

beforeEach(() => { pending = [write]; localStorage.clear(); host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove() })

describe("mobile approvals: decide from the detail, never from the list", () => {
  it("the list offers no Approve; the detail shows what will happen and why it waits, with focus on the title", async () => {
    await render(fakeApi())
    expect(button("Approve")).toBeUndefined()
    await openFirst()
    expect(document.activeElement?.textContent).toBe("Send renewal email")
    expect(host.textContent).toContain("asked")
    expect(host.textContent).toContain("Send email")
    expect(host.textContent).toContain("buyer@example.com")
    expect(host.textContent).toContain("Why it's waiting")
    expect(button("Approve")).toBeDefined()
  })

  it("the exact record and value can be checked before approving", async () => {
    const id = "7b063d0d-6bb6-4591-b379-76ebe93a2b51"
    pending = [normalizeApproval({ id: "ap-3", title: "Update a deal", status: "pending", gate_type: "chat_connector_write", environment: "production", context: { action: "update_deal", args: { deal_id: id, stage: "closed_won" } } })]
    await render(fakeApi())
    await openFirst()
    expect(host.querySelector(".d-rows")!.textContent).not.toContain(id)
    const exact = host.querySelector("details.exact")!
    expect(exact.querySelector("summary")!.textContent).toBe("Exact values")
    expect(exact.textContent).toContain(id)
    expect(exact.textContent).toContain("closed_won")
  })

  it("links in the detail open gravitre.app, not a page inside the phone app", async () => {
    const openWeb = vi.fn()
    await render(fakeApi(), { openWeb })
    await openFirst()
    await act(async () => button("Open the run")!.click())
    expect(openWeb).toHaveBeenCalledWith("/runs/run-9")
  })

  it("a request for another environment can't be decided here, and says where to decide it", async () => {
    pending = [normalizeApproval({ ...{ id: "ap-2", title: "Staging write", status: "pending", environment: "staging" } })]
    const api = fakeApi()
    await render(api, { environment: "production" })
    await openFirst()
    expect(host.textContent).toContain("This request is for Staging, and this phone is signed in to Production")
    expect(button("Approve")!.disabled).toBe(true)
    expect(api.approve).not.toHaveBeenCalled()
  })

  it("reject sends the person's reason once, trimmed, and returns to the list", async () => {
    const api = fakeApi()
    await render(api)
    await openFirst()
    await act(async () => button("Reject")!.click())
    const box = host.querySelector("textarea") as HTMLTextAreaElement
    expect(box.maxLength).toBe(500)
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!
      setter.call(box, "  Wrong customer  ")
      box.dispatchEvent(new Event("input", { bubbles: true }))
    })
    await act(async () => button("Reject")!.click())
    await flush()
    expect(api.reject).toHaveBeenCalledTimes(1)
    expect(api.reject).toHaveBeenCalledWith("ap-1", "Wrong customer")
    expect(host.textContent).toContain("Rejected: Send renewal email")
    expect(host.querySelector(".ap-row")).not.toBeNull()
  })

  it("after an unconfirmed approve, stays on the detail with the hold announced, and survives a reopen", async () => {
    const api = fakeApi(async () => { throw new TypeError("Load failed") })
    await render(api)
    await openFirst()
    await act(async () => button("Approve")!.click())
    await flush()
    const status = host.querySelector('[role="status"]') as HTMLElement
    expect(status.textContent).toMatch(/couldn't confirm this decision/)
    expect(document.activeElement).toBe(status)
    expect(button("Approve")).toBeUndefined()

    act(() => root.unmount())
    root = createRoot(host)
    await render(api)
    expect(host.textContent).toMatch(/still shows as waiting/)
    await openFirst()
    expect(button("Approve")).toBeUndefined()
    expect(api.approve).toHaveBeenCalledTimes(1)
  })

  it("only an explicit 'I checked' brings the decision back", async () => {
    await render(fakeApi(async () => { throw new TypeError("Load failed") }))
    await openFirst()
    await act(async () => button("Approve")!.click())
    await flush()
    await act(async () => button("I checked, let me decide again")!.click())
    expect(button("Approve")).toBeDefined()
  })

  it("re-reads Core when the app returns to the foreground, without resending", async () => {
    const api = fakeApi()
    await render(api)
    expect(api.approvals).toHaveBeenCalledTimes(1)
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true })
    await act(async () => document.dispatchEvent(new Event("visibilitychange")))
    await flush()
    expect(api.approvals).toHaveBeenCalledTimes(2)
    expect(api.approve).not.toHaveBeenCalled()
  })

  it("turns decisions off while offline and says nothing is queued", async () => {
    await render(fakeApi())
    await openFirst()
    await act(async () => window.dispatchEvent(new Event("offline")))
    expect(button("Approve")!.disabled).toBe(true)
    expect(host.textContent).toMatch(/Nothing is queued/)
  })
})
