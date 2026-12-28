import { describe, expect, it } from "vitest"
import type { ObjectiveLinkedRun } from "@/lib/api"
import { buildLedger } from "@/lib/goals/outcome-ledger"
import { lastVerifiedLine, runTrace, traceLine } from "@/lib/goals/outcome-trace"

const run = (over: Partial<ObjectiveLinkedRun> = {}): ObjectiveLinkedRun => ({
  runId: "r1",
  playRunId: "p1",
  status: "completed",
  approvalStatus: null,
  approvals: [],
  approvalsTruncated: false,
  verifiedOutcomes: null,
  ...over,
})
const effect = (result: "success" | "failure") => ({ outcomeId: "o1", receiptId: "rcpt_1", verifiedAt: "2026-12-08T07:30:00Z", result })
const trace = (over: Partial<ObjectiveLinkedRun>) => {
  const [row] = buildLedger({ status: "available", truncated: false, runs: [run(over)] })
  return Object.fromEntries(runTrace(row).map((s) => [s.key, s]))
}

describe("one run's trace: proposed, decided, confirmed, measured", () => {
  it("before approval: the decision is the person's, nothing is confirmed or counted", () => {
    const t = trace({ status: "pending", approvalStatus: "pending_approval", approvals: [{ approvalId: "a1", status: "pending" }], viewerCanApprove: true })
    expect([t.decision.state, t.decision.text]).toEqual(["action", "Waiting on you"])
    expect(t.confirmed.state).toBe("waiting")
    expect(t.measured.text).toBe("Not counted until the source system confirms a change")
  })

  it.each([[false, "Waiting for an approver"], [null, "Waiting for a decision"], [undefined, "Waiting for a decision"]] as const)(
    "never says the decision is theirs unless Core said they may approve it (%s)", (viewerCanApprove, text) => {
      const t = trace({ status: "pending_approval", approvalStatus: "pending_approval", approvals: [{ approvalId: "a1", status: "pending" }], viewerCanApprove })
      expect([t.decision.state, t.decision.text]).toEqual(["waiting", text])
    },
  )

  it("a sent change nobody could confirm is neither made nor not made", () => {
    const t = trace({ status: "verification_inconclusive", approvalStatus: "approved", approvals: [{ approvalId: "a1", status: "approved" }],
      stopReason: { reason: "change_unconfirmed", message: "x" } })
    expect([t.confirmed.state, t.confirmed.text]).toEqual(["unknown", "Not confirmed. The change may or may not have been made"])
  })

  it("a run that stopped partway never says nothing was changed", () => {
    const t = trace({ status: "partial_success", approvalStatus: "approved", approvals: [{ approvalId: "a1", status: "approved" }],
      stopReason: { reason: "partly_done", message: "x" } })
    expect([t.confirmed.state, t.confirmed.text]).toEqual(["unknown", "Stopped partway. A change may have been made"])
    expect(t.measured.text).toBe("Not counted")
  })

  it("a verified ticket update is confirmed with its receipt, but is not an SLA result", () => {
    const t = trace({ approvalStatus: "approved", approvals: [{ approvalId: "a1", status: "approved" }], verifiedOutcomes: [effect("success")] })
    expect([t.decision.state, t.decision.text]).toEqual(["done", "Approved"])
    expect([t.confirmed.state, t.confirmed.receiptId]).toEqual(["done", "rcpt_1"])
    // Never "done": Core measures the goal, not this run.
    expect(t.measured.state).toBe("waiting")
    expect(t.measured.text).toMatch(/only when Core measures the goal/)
    expect(Object.values(t).map((s) => s.text).join(" ")).not.toMatch(/SLA met|counted toward|moved the goal|\bwin\b/i)
  })

  it("missing proof is unknown, never zero or failure", () => {
    const t = trace({ approvalStatus: "not_required", verifiedOutcomes: null })
    expect([t.decision.state, t.confirmed.state, t.confirmed.text]).toEqual(["skipped", "unknown", "Proof unavailable. Unknown, not a failure"])
    expect(t.confirmed.text).not.toMatch(/\b0\b|failed/i)
  })

  it("a confirmed failure is stopped and carries its receipt, not a measurement", () => {
    const t = trace({ approvalStatus: "approved", verifiedOutcomes: [effect("failure")] })
    expect([t.confirmed.state, t.confirmed.receiptId, t.measured.text]).toEqual(["stopped", "rcpt_1", "Not counted"])
  })

  it("declined stops at the decision", () => {
    const t = trace({ status: "cancelled", approvalStatus: "rejected", approvals: [{ approvalId: "a2", status: "rejected" }] })
    expect([t.decision.state, t.confirmed.text, t.measured.text]).toEqual(["stopped", "Nothing to confirm", "Not counted"])
  })

  it("waiting for the source system after a verified write", () => {
    const t = trace({ status: "verifying", approvalStatus: "approved" })
    expect([t.confirmed.state, t.confirmed.text]).toEqual(["waiting", "Waiting for the source system"])
  })

  it("no recorded decision status reads Not recorded, not Approved", () => {
    const t = trace({ approvalStatus: null, verifiedOutcomes: [] })
    expect([t.decision.state, t.decision.text, t.confirmed.text]).toEqual(["unknown", "Not recorded", "No confirmed change"])
  })

  it("each step reads as one line, with the confirmation time", () => {
    const t = trace({ approvalStatus: "approved", verifiedOutcomes: [effect("success")] })
    expect(traceLine(t.confirmed, new Date("2026-12-09T12:00:00Z"))).toBe("Provider confirmation: Confirmed by the source system · Yesterday")
  })

  it("the goal's freshness is Core's time only, no score", () => {
    expect(lastVerifiedLine(null, false)).toBe("Not verified yet")
    // A verified value Core sent without a time is not "not verified".
    expect(lastVerifiedLine(null, true)).toBe("Verification time not reported")
    expect(lastVerifiedLine("2026-12-01T10:00:00Z", true, new Date("2026-12-09T12:00:00Z"))).toBe("Last verified Dec 1")
  })
})
