// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ObjectiveProgress } from "@/lib/api"

const swr = vi.hoisted(() => ({ data: undefined as unknown, error: undefined as unknown, ledger: undefined as unknown, keys: [] as string[] }))
vi.mock("swr", () => ({
  default: (key: string | null) => {
    if (key) swr.keys.push(key)
    return key?.startsWith("goal-ledger:") ? { data: swr.ledger, error: undefined, mutate: vi.fn() } : { data: swr.data, error: swr.error, mutate: vi.fn() }
  },
}))
vi.mock("next/link", () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/gravitre/nodus-product", () => ({ GravitrePageHeader: ({ title }: { title: string }) => <h1>{title}</h1> }))
vi.mock("@/components/gravitre/illustration", () => ({ Illustration: () => null }))
vi.mock("@/lib/api", () => ({ objectivesApi: { progress: vi.fn() }, playsApi: { outcomes: vi.fn() } }))
import { ObjectiveGoalPage } from "@/components/goals/objective-goal-page"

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
  swr.ledger = undefined
  swr.keys = []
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
  await act(async () => root?.render(<ObjectiveGoalPage objectiveId="obj-1" />))
}

describe("objective progress page", () => {
  it("shows a loading state instead of a blank page", async () => {
    await render()
    expect(container.querySelector('[role="status"][aria-label="Loading goal progress"]')).not.toBeNull()
  })

  it("separates confirmed results from actions still awaiting confirmation", async () => {
    swr.data = progress()
    await render()
    const text = container.textContent ?? ""
    expect(text).toContain("Won revenue, verified in the source system, last 30 days")
    expect(text).toContain("Confirmed from this goal’s Plays")
    expect(text).toMatch(/\$12,000/)
    // Target and remaining use the metric's currency too.
    expect(text).toContain("$115.0K")
    expect(text).toContain("$33,000")
    expect(text).toContain("Done, awaiting confirmation")
    expect(text).toContain("Actions awaiting confirmation aren’t counted as progress.")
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
    expect(text).toContain("Proposed steps. Nothing here has run until it appears in the ledger.")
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

  it("shows Core's truth rule and supporting results confirmed from this goal", async () => {
    const meetings = { ...won, metricKey: "meetings_booked", value: 14, unit: "count", currency: null }
    swr.data = progress({ metrics: [won as never, meetings as never], attributedToObjective: { won_revenue: 12000, meetings_booked: 4 } })
    await render()
    const text = container.textContent ?? ""
    expect(text).toContain("Only results re-read from the source system count.")
    expect(text).toContain("4 confirmed from this goal")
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

  it("builds the ledger from this goal's Core results only, and counts only verified ones", async () => {
    swr.data = progress()
    const meta = (state: string, objective = "obj-1") => ({ objective_id: objective, play_key: "stalled_deal_recovery", verification_state: state, outcome_type: "deal_won", metric_key: "won_revenue", delta_value: 12000, unit: "currency", currency: "USD", source_records: [{ system: "hubspot" }], occurred_at: "2026-12-05T10:00:00Z" })
    swr.ledger = {
      results: [
        { id: "r1", metadata: meta("VERIFIED SUCCESS") },
        { id: "r2", metadata: { ...meta("ACTIONED"), occurred_at: "2026-12-06T10:00:00Z" } },
        { id: "r3", metadata: meta("VERIFIED SUCCESS", "obj-other") },
      ],
      unread: ["lead_enrichment"],
    }
    await render()
    const entries = [...container.querySelectorAll(".gl-entry")]
    expect(entries.map((e) => e.getAttribute("data-kind"))).toEqual(["awaiting", "verified"])
    expect(entries[1].textContent).toContain("Verified +$12,000")
    expect(entries[1].textContent).toContain("Recover stalled deals · Re-read in HubSpot")
    expect(entries[0].textContent).toContain("Awaiting verification")
    expect(entries[0].textContent).not.toContain("$12,000")
    expect(container.textContent).toContain("Couldn’t read results for Enrich new leads.")
    expect(container.textContent).not.toContain("Not every verified result is listed.")
    expect(container.textContent).toContain("Runs and approvals for this goal aren’t listed here yet.")
    expect(swr.keys.some((k) => k === "goal-ledger:default:obj-1:lead_enrichment,stalled_deal_recovery")).toBe(true)
  })

  it("filters the ledger and says when Core's total has more than the list", async () => {
    swr.data = progress({ attributedToObjective: { won_revenue: 30000 } })
    swr.ledger = { results: [{ id: "r1", metadata: { objective_id: "obj-1", play_key: "stalled_deal_recovery", verification_state: "VERIFIED SUCCESS", metric_key: "won_revenue", delta_value: 12000, unit: "currency", currency: "USD" } }], unread: [] }
    await render()
    expect(container.textContent).toContain("Not every verified result is listed.")
    const problems = [...container.querySelectorAll<HTMLButtonElement>(".gl-filter")].find((b) => b.textContent?.startsWith("Problems"))!
    await act(async () => problems.click())
    expect(problems.getAttribute("aria-pressed")).toBe("true")
    expect(container.textContent).toContain("No problems entries.")
  })

  it("offers one next step from Core's state, never a made-up one", async () => {
    swr.data = progress({ actionsAwaitingVerification: 0 })
    await render()
    const next = container.querySelector('.gl-next[data-placement="rail"]')!
    expect(next.textContent).toContain("Start the plan")
    expect(next.textContent).toContain("Writes still pause for your approval.")
    // The narrow-screen copy sits in the page flow, never fixed over content.
    expect(container.querySelector('.gl-next[data-placement="inline"]')).not.toBeNull()
    expect(container.querySelector("[data-gravitre-mobile-action-dock]")).toBeNull()
    swr.data = progress({ plan: [{ playKey: "lead_enrichment", name: "Enrich new leads", why: "", status: "blocked", movesPrimary: false }], actionsAwaitingVerification: 0 })
    await act(async () => root?.render(<ObjectiveGoalPage objectiveId="obj-1" />))
    expect(container.querySelector(".gl-next a")?.getAttribute("href")).toBe("/connectors")
  })

  it("draws the progress bar only when the direction is known", async () => {
    swr.data = progress()
    await render()
    const meter = container.querySelector('[role="meter"]')!
    expect(meter.getAttribute("aria-valuenow")).toBe("71")
    await act(async () => root?.unmount())
    root = undefined
    swr.data = progress({ target: 5, current: 9, remaining: 4 })
    await render()
    expect(container.querySelector('[role="meter"]')).toBeNull()
  })

  it("says the results couldn't be read rather than that nothing happened", async () => {
    swr.data = progress()
    swr.ledger = { results: [], unread: ["stalled_deal_recovery", "lead_enrichment"] }
    await render()
    expect(container.textContent).toContain("Couldn’t read this goal’s results right now.")
    expect(container.textContent).not.toContain("Nothing recorded for this goal yet.")
  })
})
