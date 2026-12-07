import { describe, expect, it } from "vitest"
import type { ObjectiveBrief, ObjectivePlanStep } from "@/lib/api"
import {
  approvalSummary,
  executionStepView,
  objectiveFacts,
  rankSteps,
  verdictPresentation,
  workspaceChanged,
} from "@/lib/objectives/objective-brief"

function step(over: Partial<ObjectivePlanStep>): ObjectivePlanStep {
  return { playKey: "p", name: "P", why: null, movesPrimary: false, status: "ready", approvals: [], ...over }
}

describe("objective brief presentation", () => {
  it("ranks steps that move the main number first, then by readiness, keeping every step", () => {
    const ranked = rankSteps([
      step({ playKey: "support-ready", status: "ready" }),
      step({ playKey: "primary-blocked", status: "blocked", movesPrimary: true }),
      step({ playKey: "primary-ready", status: "ready", movesPrimary: true }),
      step({ playKey: "support-degraded", status: "degraded" }),
    ])
    expect(ranked.map((s) => s.playKey)).toEqual(["primary-ready", "primary-blocked", "support-ready", "support-degraded"])
  })

  it("keeps unknown baseline, target and gap unknown instead of zero", () => {
    const brief = {
      contract: { statement: "more meetings", status: "proposed", metricKey: "meetings_booked", metricLabel: "Meetings booked", unit: "count", target: { value: null, requested: null, relative: false, period: "month" }, baseline: { value: null, status: "insufficient_data", reason: null, range: "30d", verifiedResultCount: 0 }, gap: null },
      feasibility: null,
      plan: null,
      summary: "",
    } as ObjectiveBrief
    expect(objectiveFacts(brief)).toMatchObject({ metric: "Meetings booked", window: "last 30 days", baseline: "Unknown", target: "Not set", gap: "Unknown" })
    expect(objectiveFacts({ ...brief, contract: { statement: "x", status: "needs_metric", question: "Which?" } })).toBeNull()
  })

  it("never labels a started run as done", () => {
    expect(executionStepView({ playKey: "a", name: "A", state: "started", runStatus: "pending_approval" }).label).toBe("Started, waiting for your approval")
    expect(executionStepView({ playKey: "a", name: "A", state: "started", runStatus: "running" }).label).toBe("Run started")
    expect(executionStepView({ playKey: "a", name: "A", state: "not_started", reason: { message: "Plan limit" } })).toMatchObject({ label: "Did not start", detail: "Plan limit", tone: "stop" })
    expect(executionStepView({ playKey: "a", name: "A", state: "needs_action_mode" }).tone).toBe("stop")
    for (const state of ["started", "not_started", "needs_setup", "needs_action_mode", "weird"]) {
      expect(executionStepView({ playKey: "a", name: "A", state }).label).not.toMatch(/complete|done|success/i)
    }
  })

  it("summarises approvals and verdicts from Core fields only", () => {
    expect(approvalSummary(step({}))).toBe("No writes to your systems")
    expect(approvalSummary(step({ approvals: [{ capability: "crm.write", approval: "always" }, { capability: "email.send", approval: "policy" }] }))).toBe(
      "1 write always asks you first · 1 follows your approval policy",
    )
    expect(verdictPresentation("blocked").tone).toBe("stop")
    expect(verdictPresentation(undefined).label).toBe("Feasibility not reported")
  })

  it("detects a workspace switch between preview and save", () => {
    expect(workspaceChanged("org-a", "org-a")).toBe(false)
    expect(workspaceChanged("org-a", "org-b")).toBe(true)
    expect(workspaceChanged("org-a", null)).toBe(true)
    expect(workspaceChanged(null, "org-b")).toBe(false)
  })
})

import { objectiveHandoffHref, objectivePrefill } from "@/lib/objectives/objective-brief"

describe("goal wizard → objective handoff", () => {
  it("round-trips what the person typed and drops anything malformed", () => {
    const href = objectiveHandoffHref({ statement: "  Book 40 meetings ", target: 40 })
    expect(href).toBe("/objectives/new?statement=Book+40+meetings&target=40")
    expect(objectivePrefill(href.split("?")[1])).toEqual({ statement: "Book 40 meetings", target: "40", period: null })
    expect(objectivePrefill("statement=x&target=lots&period=decade")).toEqual({ statement: "x", target: "", period: null })
    expect(objectivePrefill("period=quarter").period).toBe("quarter")
  })
})
