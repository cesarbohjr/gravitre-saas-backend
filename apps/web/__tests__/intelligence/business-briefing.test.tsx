// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server"
import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }))

import { BusinessBriefingCard, briefingUnderWay, change, figure } from "@/components/intelligence/overview/business-briefing"
import { suggestGoal, takeSuggestedGoal } from "@/lib/goal-suggestion"
import type { BusinessBriefing, BusinessMetric } from "@/lib/api"

const overdue: BusinessMetric = {
  id: "quickbooks:overdue", area: "finance", label: "Overdue invoices", value: 10000, unit: "money", currency: "USD", period: "Now", before: null, change: null,
  better: null, meaning: "Unpaid invoices whose due date has gone by.", source: "QuickBooks", confidence: "measured",
}
const briefing: BusinessBriefing = {
  generated_at: new Date().toISOString(), complete: false,
  summary: ["10,000 USD is overdue. 2 invoices of 3 unpaid.", "Couldn't read Zendesk, so this is incomplete."],
  coverage: {
    areas: [
      { area: "finance", label: "Finance", state: "checked", apps: [{ app: "quickbooks", label: "QuickBooks", state: "checked", records: 5, reason: null }] },
      { area: "customers", label: "Customers", state: "couldnt_check", apps: [{ app: "zendesk", label: "Zendesk", state: "couldnt_check", records: null, reason: "It didn't answer." }] },
    ],
    connected_but_not_read: ["Canva"],
  },
  metrics: [overdue],
  findings: [{
    id: "quickbooks:overdue", areas: ["finance"], kind: "risk", title: "10,000 USD is overdue", detail: "2 invoices of 3 unpaid.", why: "This is money already earned.",
    metrics: ["quickbooks:overdue"], records: [{ id: "1", name: "Invoice 1", value: "9,000 USD", date: "2026-10-18" }], record_count: 2, sources: ["QuickBooks"],
  }],
  recommendations: [{
    id: "quickbooks:overdue", area: "finance", title: "Collect it", why_this_place: "Here because it is urgent.", why_it_matters: "", finding_id: "quickbooks:overdue",
    goal: { text: "Collect the 10,000 USD overdue in QuickBooks", baseline: 10000, target: 0, unit: "USD", days: 30, needs: ["QuickBooks"] },
  }],
  no_action: "You can leave all of this as it is.", limits: [],
}
const shown = (b: BusinessBriefing | null, sweep: Parameters<typeof BusinessBriefingCard>[0]["sweep"]) =>
  renderToStaticMarkup(<BusinessBriefingCard briefing={b} sweep={sweep} />).replace(/&#x27;/g, "'")

describe("the business briefing", () => {
  beforeEach(() => sessionStorage.clear())

  it("isn't shown before one was asked for", () => {
    expect(shown(null, null)).toBe("")
    expect(shown(null, { id: "s", status: "completed" })).toBe("")
  })

  it("names the app being read, and shows no result before there is one", () => {
    const html = shown(null, { id: "s", status: "running", results: { progress: { reading: "HubSpot", done: 1, total: 3 } } })
    expect(html).toContain("Reading HubSpot, app 2 of 3.")
    expect(html).not.toContain("was read")
    expect(shown(null, { id: "s", status: "queued" })).toContain("Waiting to start.")
    expect(["queued", "running", "partial", "completed", "failed"].map((status) => briefingUnderWay({ id: "s", status }))).toEqual([true, true, false, false, false])
  })

  it("doesn't claim that connected apps were read when there are none", () => {
    const runs = { area: "operations", label: "Operations", state: "checked" as const, apps: [{ app: "gravitre", label: "Gravitre workflows", state: "checked" as const, records: 0, reason: null }] }
    const done = { id: "s", status: "completed" }
    const empty = shown({ ...briefing, complete: true, coverage: { areas: [runs], connected_but_not_read: [] } }, done)
    expect(empty).toContain("No connected app was read, only Gravitre's own runs.")
    expect(empty).not.toContain("Everything connected was read")
    expect(shown({ ...briefing, complete: true }, done)).toContain("Everything connected was read.")
  })

  it("says it is incomplete, and shows each finding with its figure, records and next step", () => {
    const html = shown(briefing, { id: "s", status: "partial" })
    for (const text of ["Not everything could be read.", "Couldn't read Zendesk", "10,000 USD is overdue", "Overdue invoices, QuickBooks", "See 1 of 2 records", "Invoice 1", "Make this a goal", "You can leave all of this as it is."])
      expect(html).toContain(text)
  })

  it("keeps the earlier briefing when a later one fails, and says so", () => {
    expect(shown(briefing, { id: "t", status: "failed" })).toContain("The last analysis didn't finish, so this is the one before it.")
  })

  it("never shows an unknown figure as 0", () => {
    expect([figure(overdue, null), figure(overdue, 0), figure({ unit: "share", currency: null }, 0.333), figure({ unit: "money", currency: "" }, 20000)]).toEqual(["Not known", "0 USD", "33%", "20,000"])
    expect(change({ ...overdue, before: 50000, change: -0.6 })).toBe("Down 60%, from 50,000 USD in the 30 days before")
    expect(change(overdue)).toBeNull()
  })

  it("hands a goal to the form once, and not through the address", () => {
    suggestGoal({ objective: "Collect it within 30 days", area: "customers", metric: "Overdue invoices" })
    expect(takeSuggestedGoal()).toEqual({ objective: "Collect it within 30 days", department: "support", metric: "Overdue invoices" })
    expect(takeSuggestedGoal()).toBeNull()
  })
})
