// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { MspDelegationPanel } from "@/components/settings/msp-delegation-panel"
import { ApiError } from "@/lib/fetcher"
import { toast } from "@/components/agents/overlays/toast"

const state = vi.hoisted(() => ({ create: vi.fn(), revoke: vi.fn(), mutate: vi.fn(), data: undefined as unknown }))
vi.mock("@/lib/msp-delegations", () => ({ mspDelegationsApi: { management: vi.fn(), create: state.create, revoke: state.revoke } }))
vi.mock("swr", () => ({ default: () => ({ data: state.data, error: undefined, isLoading: false, mutate: state.mutate }) }))
vi.mock("@/components/agents/overlays/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@/components/agents/overlays/confirm", () => ({ confirmDialog: vi.fn(async () => true) }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const management = (org: string) => ({
  customer_org_id: org,
  provider: { id: "msp", name: "Harbor IT" },
  provider_members: [{ user_id: "tech", name: "Riley Tech", email: "riley@example.test" }],
  grants: [{ id: "grant-1", grantee_user_id: "tech", grantee_name: "Riley Tech", grantee_email: "riley@example.test", expires_at: "2999-01-01T00:00:00Z", revoked_at: null, actions: [] }],
  audit: [],
})
let root: Root
let container: HTMLDivElement
const render = async (org: string) => { await act(async () => { root.render(<MspDelegationPanel customerOrgId={org} />) }) }
const byText = (re: RegExp) => [...container.querySelectorAll("button")].find((b) => re.test(b.textContent ?? "")) as HTMLButtonElement
async function choosePerson() {
  const select = container.querySelector("#msp-provider-member") as HTMLSelectElement
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!
    setter.call(select, "tech")
    select.dispatchEvent(new Event("change", { bubbles: true }))
  })
}
const click = async (el: HTMLElement) => { await act(async () => { el.click(); await new Promise((r) => setTimeout(r, 0)) }) }

beforeEach(() => {
  vi.clearAllMocks(); state.data = management("client-a")
  container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove() })

describe("MSP partner access: unanswered grant or removal is not called a failure", () => {
  it("control: a confirmed grant says so", async () => {
    state.create.mockResolvedValue({ id: "grant-2" })
    await render("client-a"); await choosePerson(); await click(byText(/Give health access/))
    expect(toast.success).toHaveBeenCalledTimes(1)
  })

  it("control: a refusal keeps Core's reason", async () => {
    state.create.mockRejectedValue(new ApiError("Only owners can give access", 403))
    await render("client-a"); await choosePerson(); await click(byText(/Give health access/))
    expect(toast.error).toHaveBeenCalledWith("Only owners can give access")
  })

  it("an unanswered grant is uncertain, re-reads the list, and doesn't invite a second grant", async () => {
    state.create.mockRejectedValue(new ApiError("Gateway timeout", 504))
    await render("client-a"); await choosePerson(); await click(byText(/Give health access/))
    expect(toast.error).not.toHaveBeenCalled()
    const alert = container.querySelector('[role="alert"]')
    expect(alert?.textContent).toBe("We couldn't confirm whether access was given. Check who has access below before giving it again.")
    expect(state.mutate).toHaveBeenCalled()
  })

  it("an unanswered removal is not called a failure either", async () => {
    state.revoke.mockRejectedValue(new TypeError("Failed to fetch"))
    await render("client-a"); await click(byText(/^Remove$/))
    expect(toast.error).not.toHaveBeenCalled()
    expect(container.querySelector('[role="alert"]')?.textContent).toBe("We couldn't confirm whether access was removed. Check who has access below before removing it again.")
    expect(state.mutate).toHaveBeenCalled()
  })

  it("a late answer after switching to another client says nothing in that client", async () => {
    let resolve!: (v: unknown) => void
    state.create.mockReturnValue(new Promise((r) => { resolve = r }))
    await render("client-a"); await choosePerson(); await click(byText(/Give health access/))
    state.data = management("client-b")
    await render("client-b")
    await act(async () => { resolve({ id: "grant-2" }); await new Promise((r) => setTimeout(r, 0)) })
    expect(toast.success).not.toHaveBeenCalled()
    expect(state.mutate).not.toHaveBeenCalled()
  })
})
