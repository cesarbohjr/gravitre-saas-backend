// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ObjectiveProgress } from "@/lib/api"

const swr = vi.hoisted(() => ({ data: undefined as unknown, error: undefined as unknown }))
vi.mock("swr", () => ({ default: () => ({ data: swr.data, error: swr.error, mutate: vi.fn() }) }))
vi.mock("next/navigation", () => ({ useParams: () => ({ objectiveId: "obj-1" }) }))
vi.mock("next/link", () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/gravitre/nodus-product", () => ({ GravitrePageHeader: ({ title }: { title: string }) => <h1>{title}</h1> }))
vi.mock("@/components/gravitre/illustration", () => ({ Illustration: () => null }))
vi.mock("@/lib/api", () => ({ objectivesApi: { progress: vi.fn() } }))
vi.mock("@/components/objectives/objective-activity-section", () => ({ ObjectiveActivitySection: () => <section data-testid="objective-activity" /> }))
import ObjectiveProgressPage from "@/app/(app)/objectives/[objectiveId]/page"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let container: HTMLDivElement

const won = {
  metricKey: "won_revenue",
  value: 82000,
  unit: "currency",
  currency: "USD",
  status: "verified",
  reason: null,
  verifiedResultCount: 9,
  assistedResultCount: 0,
  latestVerifiedAt: null,
} as const

function progress(overrides: Partial<ObjectiveProgress> = {}): ObjectiveProgress {
  return {
    objectiveId: "obj-1",
    statement: "Increase won revenue by 15% this month",
    status: "active",
    metricKey: "won_revenue",
    target: 115000,
    period: "month",
    current: 82000,
    currentStatus: "verified",
    remaining: 33000,
    metrics: [won as never],
    attributedToObjective: { won_revenue: 12000 },
    actionsAwaitingVerification: 3,
    plan: [
      { playKey: "stalled_deal_recovery", name: "Recover stalled deals", why: "Moves won revenue", status: "ready", movesPrimary: true },
      { playKey: "lead_enrichment", name: "Enrich new leads", why: "Feeds pipeline", status: "blocked", movesPrimary: false },
    ],
    planHistory: [{ revision: 1, reason: "initial" }],
    truthRule: "Only results re-read from the source system count.",
    ...overrides,
  }
}

beforeEach(() => {
  swr.data = undefined
  swr.error = undefined
})
afterEach(async () => {
  if (root) await act(async () => root?.unmount())
  root = undefined
  container?.remove()
})
async function render() {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => root?.render(<ObjectiveProgressPage />))
}

describe("objective progress page", () => {
  it("shows a loading state instead of a blank page", async () => {
    await render()
    expect(container.querySelector('[role="status"][aria-label="Loading objective progress"]')).not.toBeNull()
  })

  it("separates confirmed results from actions still awaiting confirmation", async () => {
    swr.data = progress()
    await render()
    const text = container.textContent ?? ""
    expect(text).toContain("Verified in the source system, last 30 days")
    expect(text).toContain("Confirmed from this objective’s Plays")
    expect(text).toMatch(/\$12,000/)
    // Target and remaining use the metric's currency too.
    expect(text).toContain("$115.0K")
    expect(text).toContain("$33,000")
    expect(text).toContain("Done, awaiting confirmation")
    expect(text).toContain("Not counted as progress")
    expect(container.querySelector('[role="status"]')).toBeNull()
  })

  it("says nothing is confirmed yet instead of showing zero", async () => {
    swr.data = progress({ attributedToObjective: {}, actionsAwaitingVerification: 0 })
    await render()
    expect(container.textContent).toContain("None yet")
  })

  it("labels proposed steps with their readiness and never as running", async () => {
    swr.data = progress()
    await render()
    const text = container.textContent ?? ""
    expect(text).toContain("Proposed steps. Nothing here has run until it appears in Activity.")
    expect(text).toContain("Connections ready · Moves the main number")
    expect(text).toContain("Blocked until set up · Supporting")
  })

  it("explains an empty plan", async () => {
    swr.data = progress({ plan: [] })
    await render()
    expect(container.textContent).toContain("No plan steps yet.")
  })

  it("lists plan revisions with Core's reasons and never invents one", async () => {
    swr.data = progress({
      planHistory: [
        { revision: 3, reason: "provider_unavailable" },
        { revision: 2, reason: "something_new" },
        { revision: 1, reason: "initial" },
      ],
    })
    await render()
    const text = container.textContent ?? ""
    expect(text).toContain("Plan revised 2 times")
    expect(text).toContain("Revision 3: A connected provider became unavailable (current)")
    expect(text).toContain("Revision 2: Reason not recorded")
    expect(text).toContain("Revision 1: First plan")
  })

  it("shows Core's truth rule and supporting results confirmed from this objective", async () => {
    const meetings = { ...won, metricKey: "meetings_booked", value: 14, unit: "count", currency: null }
    swr.data = progress({ metrics: [won as never, meetings as never], attributedToObjective: { won_revenue: 12000, meetings_booked: 4 } })
    await render()
    const text = container.textContent ?? ""
    expect(text).toContain("Only results re-read from the source system count.")
    expect(text).toContain("4 confirmed from this objective")
  })

  it("keeps remaining unknown rather than zero, and says when the target is reached", async () => {
    swr.data = progress({ remaining: null, current: null })
    await render()
    expect(container.textContent).toContain("Unknown until both the target and the verified value are known.")
    await act(async () => root?.unmount())
    container.remove()
    swr.data = progress({ remaining: 0 })
    await render()
    expect(container.textContent).toContain("The verified value has reached the target.")
  })

  it("names a non-active objective status and stays quiet for active", async () => {
    swr.data = progress({ status: "paused" })
    await render()
    expect(container.textContent).toContain("Status: Paused")
    await act(async () => root?.unmount())
    container.remove()
    swr.data = progress({ status: "completed" })
    await render()
    expect(container.textContent).toContain("Marked complete. The verified numbers below show what was actually reached.")
    await act(async () => root?.unmount())
    container.remove()
    swr.data = progress()
    await render()
    expect(container.textContent).not.toContain("Status:")
  })
})
