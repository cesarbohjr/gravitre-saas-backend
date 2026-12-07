// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const api = vi.hoisted(() => ({ execute: vi.fn(), replan: vi.fn() }))
vi.mock("next/link", () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }))
vi.mock("@/lib/api", () => ({ objectivesApi: { execute: api.execute, replan: api.replan } }))
import { ObjectivePlanActions } from "@/components/objectives/objective-plan-actions"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
const ORG_KEY = "gravitre:selectedOrg"
let root: Root | undefined
let container: HTMLDivElement
const onChanged = vi.fn()

function render(props: Partial<React.ComponentProps<typeof ObjectivePlanActions>> = {}) {
  container = document.createElement("div")
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root!.render(<ObjectivePlanActions objectiveId="obj-1" orgId="org-a" hasReadyStep onChanged={onChanged} {...props} />))
}
const all = () => document.body.textContent ?? ""
const button = (label: RegExp) => [...document.body.querySelectorAll("button")].find((b) => label.test(b.textContent ?? "")) as HTMLButtonElement | undefined

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.setItem(ORG_KEY, JSON.stringify({ id: "org-a", name: "Workspace A" }))
})
afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  document.body.innerHTML = ""
  window.localStorage.clear()
})

describe("objective plan actions", () => {
  it("starts nothing until the user confirms, then reports each step from Core", async () => {
    api.execute.mockResolvedValue({
      objectiveId: "obj-1",
      started: ["book"],
      steps: [
        { playKey: "book", name: "Meeting booker", state: "started", playRunId: "run-1", runStatus: "pending_approval" },
        { playKey: "enrich", name: "Enrich leads", state: "needs_setup" },
      ],
    })
    render()
    await act(async () => button(/Start ready steps/)!.click())
    expect(api.execute).not.toHaveBeenCalled()
    expect(all()).toContain("Start the ready steps?")
    await act(async () => button(/^Start steps$/)!.click())
    expect(api.execute).toHaveBeenCalledTimes(1)
    expect(api.execute).toHaveBeenCalledWith("obj-1", "org-a")
    expect(all()).toContain("1 run started")
    expect(all()).toContain("Started, waiting for your approval")
    expect(all()).toContain("Not started: the Play is not installed")
    expect(all()).not.toMatch(/completed|succeeded/i)
    // A second start would create duplicate runs.
    expect(button(/Start ready steps/)!.disabled).toBe(true)
    expect(onChanged).toHaveBeenCalled()
  })

  it("refuses to act after the workspace changed in another tab", async () => {
    render()
    window.localStorage.setItem(ORG_KEY, JSON.stringify({ id: "org-b", name: "Workspace B" }))
    await act(async () => button(/Start ready steps/)!.click())
    await act(async () => button(/^Start steps$/)!.click())
    await act(async () => button(/Re-check plan/)!.click())
    expect(api.execute).not.toHaveBeenCalled()
    expect(api.replan).not.toHaveBeenCalled()
    expect(all()).toContain("The workspace changed to Workspace B. Nothing was done.")
  })

  it("shows Core's error and claims no change when starting fails", async () => {
    api.execute.mockRejectedValue(new Error("Not a member of the requested organization"))
    render()
    await act(async () => button(/Start ready steps/)!.click())
    await act(async () => button(/^Start steps$/)!.click())
    expect(all()).toContain("Not a member of the requested organization")
    expect(document.body.querySelector('[data-testid="objective-execution"]')).toBeNull()
    expect(button(/Start ready steps/)!.disabled).toBe(false)
  })

  it("re-checks the plan and says whether it changed", async () => {
    api.replan.mockResolvedValue({ objectiveId: "obj-1", changed: false, revision: 3 })
    render()
    await act(async () => button(/Re-check plan/)!.click())
    expect(api.replan).toHaveBeenCalledWith("obj-1", "org-a")
    expect(all()).toContain("Plan checked. Nothing changed.")
  })

  it("cannot start when Core lists no ready step", () => {
    render({ hasReadyStep: false })
    expect(button(/Start ready steps/)!.disabled).toBe(true)
    expect(all()).toContain("No step is ready to run")
  })
})
