// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { PlayRunControl } from "@/components/plays/play-run-control"

const state = vi.hoisted(() => ({ start: vi.fn(), current: true }))
vi.mock("@/lib/play-run-handoff", async (orig) => ({ ...(await orig<typeof import("@/lib/play-run-handoff")>()), startPlayWithApproval: state.start }))
vi.mock("@/components/agents/overlays/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const HOLDS = "gravitre:play-start-holds:v1:k"
const INSTALL = { id: "11111111-1111-4111-8111-111111111111", operatingMode: "ACT WITH APPROVAL" as const, status: "ready" }
const scope = { orgId: "org", environment: "production", isCurrent: () => state.current }
let root: Root
let container: HTMLDivElement

async function mount() {
  await act(async () => {
    root.render(<PlayRunControl playKey="first-play" workspaceKey="k" installation={INSTALL} readiness={{ act_with_approval_ready: true }} scope={scope} setupBusy={false} canStart={() => true} />)
  })
}
const button = () => [...container.querySelectorAll("button")].find((b) => /Run play|Starting/.test(b.textContent ?? "")) as HTMLButtonElement
const click = async (el: HTMLElement) => { await act(async () => { el.click(); await Promise.resolve() }) }

beforeEach(() => {
  window.localStorage.clear(); vi.clearAllMocks(); state.current = true
  container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove(); vi.restoreAllMocks() })

describe("First governed Play start safeguard", () => {
  it("control: a confirmed start runs once and leaves nothing held", async () => {
    state.start.mockResolvedValue({ id: "22222222-2222-4222-8222-222222222222", status: "awaiting_approval", approvals: [] })
    await mount(); await click(button())
    expect(state.start).toHaveBeenCalledTimes(1)
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
    expect(button().disabled).toBe(false)
  })

  it("an unconfirmed start stays held after a reload, so Run play stays off", async () => {
    state.start.mockRejectedValue(new Error("Gateway timeout"))
    await mount(); await click(button())
    expect(container.textContent).toContain("The Play start could not be confirmed.")
    act(() => root.unmount()); root = createRoot(container)
    await mount()
    expect(button().disabled).toBe(true)
    expect(container.textContent).toContain("The Play start could not be confirmed.")
    await click(button())
    expect(state.start).toHaveBeenCalledTimes(1)
  })

  it("the hold is saved before the start is sent", async () => {
    let seen: string | null = "unset"
    state.start.mockImplementation(async () => { seen = window.localStorage.getItem(HOLDS); throw new Error("timeout") })
    await mount(); await click(button())
    expect(seen).not.toBeNull()
    expect(seen).toContain("first-play")
  })

  it("denied storage: nothing is started and the page says so in place", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("denied", "SecurityError") })
    await mount(); await click(button())
    expect(state.start).not.toHaveBeenCalled()
    expect(container.textContent).toContain("Nothing was started. This browser couldn't save the start safeguard.")
  })

  it("a definite refusal releases the hold", async () => {
    const { PlayRequestRejected } = await import("@/lib/play-run-handoff")
    state.start.mockRejectedValue(new PlayRequestRejected("Setup is not ready"))
    await mount(); await click(button())
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
    expect(button().disabled).toBe(false)
  })

  it("the person can release a held start only by saying they checked activity; nothing retries", async () => {
    state.start.mockRejectedValue(new Error("timeout"))
    await mount(); await click(button())
    const release = [...container.querySelectorAll("button")].find((b) => /I checked activity/.test(b.textContent ?? "")) as HTMLButtonElement
    expect(release).toBeTruthy()
    await click(release)
    expect(state.start).toHaveBeenCalledTimes(1)
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
    expect(button().disabled).toBe(false)
  })

  it("holds are per workspace: another workspace's hold does not lock this one", async () => {
    window.localStorage.setItem("gravitre:play-start-holds:v1:other", JSON.stringify({ [`first-play\u0000${INSTALL.id}`]: { playKey: "first-play", installationId: INSTALL.id, heldAt: "2026-12-01T00:00:00Z" } }))
    await mount()
    expect(button().disabled).toBe(false)
  })
})

describe("A Play that takes its values from the business briefing", () => {
  const show = (briefingId: string | null, playKey = "marketing_to_sales_move_budget", briefingItem: string | null = null) => act(async () => root.render(<PlayRunControl playKey={playKey} briefingItem={briefingItem} workspaceKey="k" installation={INSTALL} readiness={{ act_with_approval_ready: true }} scope={scope} setupBusy={false} canStart={() => true} briefingId={briefingId} />))

  it("isn't started without one, and says where it starts", async () => {
    await show(null)
    expect(button().disabled).toBe(true)
    expect(container.textContent).toContain("Start this from the business briefing that suggests it.")
    expect(container.querySelector("a")?.getAttribute("href")).toBe("/intelligence/briefing")
    await click(button())
    expect(state.start).not.toHaveBeenCalled()
  })

  it("names only the briefing, and keeps on the page why it can't start now", async () => {
    const { PlayRequestRejected } = await import("@/lib/play-run-handoff")
    state.start.mockRejectedValue(new PlayRequestRejected("Its result can be counted from 30 January."))
    await show("b-1")
    expect(container.textContent).toContain("The amount and campaigns are those of your latest briefing.")
    await click(button())
    expect(state.start).toHaveBeenCalledWith("marketing_to_sales_move_budget", INSTALL.id, scope, "b-1", null)
    expect(container.textContent).toContain("Its result can be counted from 30 January.")
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
  })

  it("says which customer a follow-up is for, and never without a briefing", async () => {
    state.start.mockResolvedValue(null)
    await show(null, "renewals_follow_up", "sub_1")
    expect(button().disabled).toBe(true)
    await show("b-1", "renewals_follow_up", "sub_1")
    expect(container.textContent).toContain("The customer, the date and the text of the task are those of your latest briefing.")
    await click(button())
    expect(state.start).toHaveBeenCalledWith("renewals_follow_up", INSTALL.id, scope, "b-1", "sub_1")
  })
})
