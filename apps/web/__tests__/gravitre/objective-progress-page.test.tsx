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
    expect(text).toContain("Ready to run · Moves the main number")
    expect(text).toContain("Blocked until set up · Supporting")
  })

  it("explains an empty plan", async () => {
    swr.data = progress({ plan: [] })
    await render()
    expect(container.textContent).toContain("No plan steps yet.")
  })
})
