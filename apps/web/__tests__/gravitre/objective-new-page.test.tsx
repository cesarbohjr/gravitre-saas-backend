// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ObjectiveBrief } from "@/lib/api"

const api = vi.hoisted(() => ({ preview: vi.fn(), create: vi.fn(), push: vi.fn() }))
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: api.push }) }))
vi.mock("next/link", () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/gravitre/nodus-product", () => ({ GravitrePageHeader: ({ title }: { title: string }) => <h1>{title}</h1> }))
vi.mock("@/lib/api", () => ({ objectivesApi: { preview: api.preview, create: api.create } }))
import NewObjectivePage from "@/app/(app)/objectives/new/page"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let container: HTMLDivElement
const ORG_KEY = "gravitre:selectedOrg"

function brief(over: Partial<ObjectiveBrief["contract"]> = {}): ObjectiveBrief {
  return {
    contract: {
      statement: "Book more meetings",
      status: "proposed",
      metricKey: "meetings_booked",
      metricLabel: "Meetings booked",
      unit: "count",
      definition: "A meeting on the calendar with a prospect",
      definitionSource: "platform",
      target: { value: 20, requested: 20, relative: false, period: "month" },
      baseline: { value: 12, status: "verified", reason: null, range: "30d", verifiedResultCount: 12 },
      gap: 8,
      alternatives: [{ metricKey: "qualified_leads", label: "Qualified leads", score: 0.4 }],
      ...over,
    },
    feasibility: {
      verdict: "partial",
      targetIsNotAPromise: true,
      explanation: "The target is what the plan aims for, not a guarantee.",
      directPlays: 0,
      supportingPlays: 1,
      blockedPlays: 1,
      constraints: [{ kind: "connect", message: "Meeting booker needs Calendly or HubSpot connected." }],
    },
    plan: {
      steps: [
        { playKey: "book", name: "Meeting booker", why: "Books meetings", movesPrimary: true, status: "blocked", approvals: [{ capability: "calendar.write", approval: "always" }] },
        { playKey: "enrich", name: "Enrich leads", why: "Feeds outreach", movesPrimary: false, status: "ready", approvals: [] },
      ],
      unlocks: [{ playKey: "book", name: "Meeting booker" }],
    },
    summary: "One supporting step can run today.",
  }
}

function render() {
  container = document.createElement("div")
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root!.render(<NewObjectivePage />))
}
const text = () => container.textContent ?? ""
const button = (label: RegExp) => [...container.querySelectorAll("button")].find((b) => label.test(b.textContent ?? "")) as HTMLButtonElement

function type(el: HTMLTextAreaElement | HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")!.set!
  act(() => {
    setter.call(el, value)
    el.dispatchEvent(new Event("input", { bubbles: true }))
  })
}

async function submitPreview() {
  await act(async () => {
    container.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }))
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.setItem(ORG_KEY, JSON.stringify({ id: "org-a", name: "Workspace A" }))
})
afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  window.localStorage.clear()
})

describe("new objective page", () => {
  it("shows what is known, what is missing and ranked steps, pinned to the current workspace", async () => {
    api.preview.mockResolvedValue(brief())
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    expect(api.preview).toHaveBeenCalledWith(expect.objectContaining({ statement: "Book more meetings", period: "month" }), "org-a")
    expect(text()).toContain("Read as Meetings booked")
    expect(text()).toContain("Only supporting steps are possible today")
    expect(text()).toContain("Meeting booker needs Calendly or HubSpot connected.")
    // Steps that move the main number come first, even when blocked; nothing claims to have run.
    const items = [...container.querySelectorAll("ol li")].map((li) => li.textContent)
    expect(items[0]).toContain("Meeting booker")
    expect(items[0]).toContain("Blocked until set up")
    expect(items[0]).toContain("1 write always asks you first")
    expect(text()).toContain("Proposed, not started")
    expect(text()).toContain("Saved in Workspace A")
    // A known gap is not described as unknown.
    expect(text()).toContain("Target minus the verified starting point.")
    expect(text()).not.toContain("Unknown until both numbers are known.")
  })

  it("lets the user pick another reading of the objective", async () => {
    api.preview.mockResolvedValue(brief())
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    await act(async () => button(/Qualified leads/).click())
    expect(api.preview).toHaveBeenLastCalledWith(expect.objectContaining({ metricKey: "qualified_leads" }), "org-a")
  })

  it("asks which number should move when Core cannot tell, and offers no save", async () => {
    api.preview.mockResolvedValue({ contract: { statement: "do better", status: "needs_metric", candidates: [], question: "Which business result should move?" }, resources: [], feasibility: null, plan: null, summary: "Which business result should move?" })
    render()
    type(container.querySelector("textarea")!, "do better")
    await submitPreview()
    expect(text()).toContain("Which number should move?")
    expect(button(/Save/)).toBeUndefined()
  })

  it("drops a slow preview that a newer one replaced", async () => {
    let resolveFirst: (b: ObjectiveBrief) => void = () => undefined
    api.preview.mockImplementationOnce(() => new Promise((r) => (resolveFirst = r))).mockResolvedValueOnce(brief({ metricLabel: "Second reading" }))
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    await submitPreview()
    await act(async () => resolveFirst(brief({ metricLabel: "Stale reading" })))
    expect(text()).toContain("Second reading")
    expect(text()).not.toContain("Stale reading")
  })

  it("refuses to save into a workspace switched in another tab", async () => {
    api.preview.mockResolvedValue(brief())
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    window.localStorage.setItem(ORG_KEY, JSON.stringify({ id: "org-b", name: "Workspace B" }))
    await act(async () => button(/Save as draft/).click())
    expect(api.create).not.toHaveBeenCalled()
    expect(text()).toContain("The workspace changed to Workspace B")
    expect(text()).toContain("Nothing was saved")
  })

  it("saves exactly the previewed objective in the pinned workspace, once", async () => {
    api.preview.mockResolvedValue(brief())
    let resolveCreate: (v: unknown) => void = () => undefined
    api.create.mockImplementation(() => new Promise((r) => (resolveCreate = r)))
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    const save = button(/Save as draft/)
    await act(async () => {
      save.click()
      save.click()
    })
    expect(api.create).toHaveBeenCalledTimes(1)
    expect(api.create).toHaveBeenCalledWith(
      expect.objectContaining({ statement: "Book more meetings", metricKey: "meetings_booked", definitionConfirmed: false }),
      "org-a",
    )
    await act(async () => resolveCreate({ objectiveId: "obj-9" }))
    expect(api.push).toHaveBeenCalledWith("/objectives/obj-9")
  })

  it("blocks saving after the objective is edited until it is checked again", async () => {
    api.preview.mockResolvedValue(brief())
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    type(container.querySelector("textarea")!, "Book way more meetings")
    expect(text()).toContain("Check again before saving")
    expect(button(/Save as draft/).disabled).toBe(true)
  })
  it("a role 403 on preview shows Core's reason and no brief", async () => {
    const denied = "Your role doesn't allow this (plan objectives). Ask an admin to change it in Trust & Safety > Role permissions."
    api.preview.mockRejectedValue(new Error(denied))
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    expect(text()).toContain(denied)
    expect(text()).not.toContain("Read as")
    expect(button(/Save/)).toBeUndefined()
  })

  it("a role 403 on save keeps the preview, saves nothing and does not navigate", async () => {
    const denied = "Admin role required"
    api.preview.mockResolvedValue(brief())
    api.create.mockRejectedValue(new Error(denied))
    render()
    type(container.querySelector("textarea")!, "Book more meetings")
    await submitPreview()
    await act(async () => button(/Save as draft/).click())
    expect(text()).toContain(denied)
    expect(api.push).not.toHaveBeenCalled()
    expect(text()).toContain("Read as Meetings booked")
    // The person can try again once their role changes; the button is not stuck.
    expect(button(/Save as draft/).disabled).toBe(false)
  })
})
