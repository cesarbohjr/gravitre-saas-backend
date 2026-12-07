import { describe, expect, it } from "vitest"
import type { ObjectiveBrief } from "@/lib/api"
import { humanizeMetricKey, readableReason } from "@/lib/dashboard/business-kpis"
import {
  connectionsFor,
  measurementText,
  providerState,
  rankResources,
  resourceView,
  runReadiness,
  vendorName,
  watchedMetrics,
} from "@/lib/objectives/objective-solution"
// Generated from Core's real planner (MSP Service Desk, Freshservice connected).
import msp from "@/lib/e2e-shot-msp-service-desk.json"

const brief = msp.mspTarget as unknown as ObjectiveBrief

function withInstall(b: ObjectiveBrief, playKey: string, operatingMode: string): ObjectiveBrief {
  return {
    ...b,
    resources: (b.resources ?? []).map((r) => (r.playKey === playKey ? { ...r, installation: { id: "inst-1", operatingMode, status: "active" } } : r)),
  }
}

describe("objective solution presentation", () => {
  it("names vendors and keeps unknown ones visible", () => {
    expect(vendorName("freshservice")).toBe("Freshservice")
    expect(vendorName("acme_psa")).toBe("Acme Psa")
    expect(vendorName(null)).toBe("Not chosen")
    expect(providerState("not_connected")).toBe("not connected")
    expect(providerState("something_new")).toBe("state not reported")
  })

  it("ranks Plays that move the main number first and never drops one", () => {
    const ranked = rankResources(brief.resources ?? [])
    expect(ranked).toHaveLength(brief.resources?.length ?? 0)
    const firstSupporting = ranked.findIndex((r) => !r.movesPrimary)
    expect(ranked.slice(firstSupporting).every((r) => !r.movesPrimary)).toBe(true)
    expect(ranked.at(-1)?.status).toBe("blocked")
  })

  it("says which connection a Play uses or still needs", () => {
    const blocked = (brief.resources ?? []).find((r) => r.status === "blocked")!
    expect(connectionsFor(blocked)[0]).toEqual({ text: "Needs one of: Okta", ok: false })
    const ready = (brief.resources ?? []).find((r) => r.playKey === "intelligent-ticket-intake")!
    expect(connectionsFor(ready)[0]).toEqual({ text: "Uses Freshservice", ok: true })
  })

  it("describes a Play without claiming it is installed or has run", () => {
    const v = resourceView((brief.resources ?? []).find((r) => r.playKey === "intelligent-ticket-intake")!, "sla_compliance")
    expect(v.readiness).toBe("Connections ready")
    expect(v.installed).toBe(false)
    expect(v.moves).toContain("SLA compliance (main number)")
    expect(v.approvals).toBe("Reads only. It writes nothing to your systems.")
    expect(v.providers[0].others.join("; ")).toContain("Zendesk: not connected")
  })

  it("explains when results are checked", () => {
    expect(measurementText({ sourceSystem: "freshservice", afterHours: 1, windowDays: 14 } as never)).toBe(
      "Checked in Freshservice from 1 hour after each action, for up to 14 days.",
    )
    expect(measurementText(undefined)).toBeNull()
  })

  it("mirrors Core's run rule: nothing starts until a Play is installed and set to act", () => {
    const none = runReadiness(brief)
    expect(none.startable).toEqual([])
    expect(none.notInstalled.length).toBe(6)
    expect(none.blocked.map((b) => b.name)).toEqual(expect.arrayContaining(["Containment Coordinator", "Security Incident Brief"]))
    expect(none.cadence).toBe("Results are measured every day, and the plan is re-checked every 7 days.")
    expect(none.approvals).toMatch(/waits for approval/)

    const observing = runReadiness(withInstall(brief, "sla-rescue", "OBSERVE"))
    expect(observing.observeOnly.map((s) => s.playKey)).toEqual(["sla-rescue"])
    expect(observing.startable).toEqual([])

    const acting = runReadiness(withInstall(brief, "sla-rescue", "ACT WITH APPROVAL"))
    expect(acting.startable.map((s) => s.playKey)).toEqual(["sla-rescue"])
  })

  it("lists the watched metrics with the main number first", () => {
    const metrics = watchedMetrics(brief)
    expect(metrics[0]).toMatchObject({ metricKey: "sla_compliance", main: true })
    expect(metrics.map((m) => m.label)).toContain("Mean time to acknowledge")
  })
})

describe("metric wording", () => {
  it("keeps abbreviations readable", () => {
    expect(humanizeMetricKey("sla_compliance")).toBe("SLA compliance")
    expect(humanizeMetricKey("first_contact_csat")).toBe("First contact CSAT")
    expect(humanizeMetricKey("")).toBe("Business metric")
  })

  it("rewrites field keys inside Core's reasons and leaves the sentence alone", () => {
    expect(readableReason("Needs verified tickets_resolved_within_sla and tickets_resolved.")).toBe(
      "Needs verified tickets resolved within SLA and tickets resolved.",
    )
    expect(readableReason("No data yet.")).toBe("No data yet.")
    expect(readableReason(undefined)).toBe("")
  })
})
