import { describe, expect, it } from "vitest"
import type { AgentJob } from "../lib/api"
import { STATUS, toAssignment, UNCONFIRMED_OUTCOME } from "../lib/model"

// F-01 in the companions: a finished job is not a finished objective. Core's write rollup
// (result.outcome, outcome_verification.outcome_from_tool_calls) decides; the job status alone does not.
const job = (result: Record<string, unknown>, status = "completed"): AgentJob => ({
  jobId: "job-1",
  kind: "agent",
  status,
  result: { task: { description: "Update the CRM contact" }, ...result },
  error: null,
  createdAt: "2026-12-13T10:00:00Z",
  finishedAt: "2026-12-13T10:01:00Z",
})

const write = (result: Record<string, unknown>) => ({ tool: "hubspot", result: { action: "hubspot.update_contact", ...result } })

describe("F-01: companion assignments need Core's proof before Done", () => {
  it("a completed job whose writes Core could not verify is not Done", () => {
    const a = toAssignment(job({ outcome: { status: "verification_inconclusive", consequential: 1, unverified: 1 }, tool_calls: [write({ success: true })] }))
    expect(a.status).toBe("unconfirmed")
    expect(STATUS[a.status].label).toBe("Not confirmed")
    expect(a.outcome).toBe(UNCONFIRMED_OUTCOME)
    expect(a.outcome).not.toMatch(/^Finished\.$/)
  })

  it("a partial success is not Done either", () => {
    expect(toAssignment(job({ outcome: { status: "partial_success" } })).status).toBe("unconfirmed")
  })

  it("Core's failed rollup wins over the job status", () => {
    expect(toAssignment(job({ outcome: { status: "failed" } })).status).toBe("failed")
  })

  it("a proven rollup (or a job with no writes) stays Done", () => {
    expect(toAssignment(job({ outcome: { status: "completed", consequential: 1, verified: 1 } })).status).toBe("done")
    expect(toAssignment(job({ summary: "Here is the answer" })).status).toBe("done")
  })

  it("a write whose outcome is uncertain is neither done nor failed", () => {
    for (const res of [{ success: true, outcome_uncertain: true }, { success: false, error_code: "outcome_uncertain" }]) {
      const [step] = toAssignment(job({ outcome: { status: "verification_inconclusive" }, tool_calls: [write(res)] })).steps
      expect(step.state).toBe("waiting")
      expect(step.detail).toBe("Couldn't confirm this change")
    }
  })

  it("a plain successful tool call still reads Done", () => {
    const [step] = toAssignment(job({ tool_calls: [write({ success: true })] })).steps
    expect(step.state).toBe("done")
  })
})
