import { describe, expect, it } from "vitest"
import { analysisSummary, briefingNow, dataReadiness, buildFeed, readinessAreas, sevenAbilities } from "@/components/intelligence/overview/overview-model"
import type { Connector, IntelligencePageContextResponse } from "@/lib/api"

const app = (name: string, status = "active") => ({ id: name, name, status }) as unknown as Connector
const readiness = (vendors: string[], extra: Record<string, unknown> = {}) =>
  ({
    tier: vendors.length === 0 ? "insufficient" : vendors.length === 1 ? "limited" : "cross_system_candidate",
    connector_count: vendors.length,
    vendors,
    fresh_connectors: vendors,
    fresh_count: vendors.length,
    coverage_verified: false,
    comprehensive: false,
    recommended_connector_count: 3,
    missing_evidence: [],
    ...extra,
  }) as never

describe("Overview data readiness", () => {
  it("stays limited until two apps are usable", () => {
    expect(dataReadiness({ connectors: [], readiness: readiness([]) }).tier).toBe("limited")
    expect(dataReadiness({ connectors: [app("HubSpot")], readiness: readiness(["hubspot"]) }).tier).toBe("limited")
  })

  it("is cross-system from two apps and never comprehensive without verified coverage", () => {
    const connectors = [app("HubSpot"), app("Stripe"), app("Slack"), app("Zendesk")].map((c) => ({ ...c, vendor: c.name.toLowerCase() }))
    const four = dataReadiness({ connectors, readiness: readiness(["hubspot", "stripe", "slack", "zendesk"], { fresh_count: 3 }) })
    expect(four.tier).toBe("cross-system")
    expect(four.summary).toContain("HubSpot, Stripe")
    expect(four.summary).toContain("3 of 4 synced")
    const verified = dataReadiness({
      connectors,
      readiness: readiness(["hubspot", "stripe", "slack", "zendesk"], { comprehensive: true, coverage_verified: true }),
    })
    expect(verified.tier).toBe("comprehensive")
  })

  it("falls back to the connector list when the Overview contract is unavailable", () => {
    expect(dataReadiness({ connectors: [app("HubSpot"), app("Stripe")] }).tier).toBe("cross-system")
    expect(dataReadiness({ connectors: null, readiness: null }).summary).toContain("couldn't read")
  })
})

describe("Overview seven abilities", () => {
  it("lists the router's seven abilities with the tenant's saved mode", () => {
    const list = sevenAbilities({
      predictive: { mode: "proactive", description: "Estimates future risks." },
      sentiment: { mode: "balanced", description: "", enabled: false },
      temporal: { mode: "balanced", description: "", enabled: false },
    })
    expect(list.map((a) => a.id)).toEqual(["contextual", "sentiment", "temporal", "relational", "causal", "predictive", "adaptive"])
    expect(list.find((a) => a.id === "predictive")).toMatchObject({ mode: "proactive", label: "Predicts", enabled: true })
    expect(list.find((a) => a.id === "sentiment")?.enabled).toBe(false)
    // Time can't be turned off, so a stored "off" is ignored.
    expect(list.find((a) => a.id === "temporal")?.enabled).toBe(true)
    expect(list[0].mode).toBeNull()
  })
})

describe("Overview readiness by business area", () => {
  it("rates each area from what is connected and fresh, never inventing depth", () => {
    const areas = readinessAreas({
      connectors: [],
      readiness: {
        tier: "cross_system_candidate",
        connector_count: 2,
        vendors: ["hubspot", "stripe"],
        fresh_connectors: ["hubspot"],
        fresh_count: 1,
        coverage_verified: false,
        comprehensive: false,
        recommended_connector_count: 4,
        missing_evidence: [],
      },
    })
    expect(areas.map((a) => [a.name, a.depth])).toEqual([
      ["Customers and sales", "Good"],
      ["Support", "Missing"],
      ["Billing", "Partial"],
      ["Marketing", "Missing"],
      ["Accounting", "Missing"],
    ])
    expect(areas[1].cta).toBe("Connect Zendesk or Intercom")
  })
})

describe("Overview recent activity", () => {
  it("marks a forecast with suggested actions as a recommendation and drops a subject that repeats the title", () => {
    const ctx = {
      snapshot: {
        predictions: [
          { semanticKey: "renewal", subject: "Northwind may not renew", recommendedActions: ["Book a check-in"] },
        ],
      },
    } as unknown as IntelligencePageContextResponse
    const feed = buildFeed({
      ctx,
      forecasts: [{ key: "prediction:renewal", title: "Northwind may not renew", summary: "Usage fell", area: "Customer success", whenLabel: "In 2 months" }] as never,
      cards: [],
      routes: { forecasts: "/f", activity: "/a", reports: "/r", memory: "/m" },
    })
    const item = feed.find((row) => row.id === "forecast:prediction:renewal")
    expect(item?.kind).toBe("recommendation")
    expect(item?.suggestion).toBe("Book a check-in")
    expect(item?.meta).toEqual(["Customer success", "In 2 months"])
  })
})

describe("what an analysis says when it ends", () => {
  const nothing = { insights: 0, recommendations: 0, unchecked: [], workflows: { total: 3, failed: 0 }, deeper: null }

  it("says nothing new only when everything was checked", () => {
    expect(analysisSummary(nothing)).toEqual({ partial: false, text: "Analysis finished just now. Nothing new turned up." })
    for (const gap of [{ unchecked: ["approvals"] }, { workflows: { total: 3, failed: 1 } }]) {
      const said = analysisSummary({ ...nothing, ...gap })
      expect(said.partial).toBe(true)
      expect(said.text).toMatch(/^Only part of the analysis finished/)
      expect(said.text).not.toMatch(/Nothing new/)
    }
  })

  it("names each part once and still shows what it found", () => {
    expect(
      analysisSummary({ insights: 2, recommendations: 1, unchecked: ["forecasts", "approvals", "forecasts"], workflows: { total: 4, failed: 2 }, deeper: "failed" }).text,
    ).toBe(
      "Only part of the analysis finished. Gravitre couldn't check forecasts, approvals and 2 of 4 workflows, so something may be missing. " +
        "It found 2 new insights and 1 new recommendation, marked New below. The business briefing couldn't be started.",
    )
  })

  it("doesn't call a sweep that is off or has no apps a failure", () => {
    for (const deeper of ["off", "no-apps"] as const) expect(analysisSummary({ ...nothing, deeper })).toEqual(analysisSummary(nothing))
  })

  it("isn't finished while the briefing it asked for is still being written", () => {
    const asked = (latest?: { id: string; status: string; created_at?: string }) => analysisSummary({ ...nothing, deeper: briefingNow("queued", { id: "b", status: "queued", created_at: "2027-01-01T10:00:00+00:00" }, latest) })
    for (const latest of [undefined, { id: "a", status: "completed", created_at: "2027-01-01T09:00:00+00:00" }, { id: "a", status: "completed" }, { id: "b", status: "queued" }, { id: "b", status: "running" }])
      expect(asked(latest)).toEqual({
        partial: false,
        text: "The quick checks are done. They found nothing new. Your business briefing is still being written from your apps' records, and will appear on this page.",
      })
    expect(analysisSummary({ ...nothing, workflows: { total: 3, failed: 1 }, deeper: "queued" }).text).toMatch(/^The quick checks ended, but not all of them finished/)
    expect(asked({ id: "b", status: "completed" })).toEqual({ partial: false, text: "Analysis finished just now. Your business briefing is ready." })
    expect(asked({ id: "b", status: "partial" })).toEqual({ partial: true, text: "Analysis finished just now. Your business briefing is ready, but not everything could be read." })
    expect(asked({ id: "c", status: "completed", created_at: "2027-01-01T10:00:09+00:00" }).text).toMatch(/is ready/) // A newer one took its place.
    expect(asked({ id: "b", status: "failed" }).text).not.toMatch(/Analysis finished/)
    expect(briefingNow("failed", null, { id: "a", status: "completed" })).toBe("failed")
  })
})
