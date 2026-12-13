import { describe, expect, it } from "vitest"
import { assignmentFlag } from "@/lib/assignment-signals"
import { ASSIGNMENT_UNCONFIRMED, mapJobToAssignment } from "@/lib/assignments-list"
import type { AgentJob } from "@/lib/assignments"

// F-01 on web Assignments: Core's write rollup (result.outcome.status) decides, not the job status alone.
const job = (result: Record<string, unknown>, status = "completed") =>
  ({
    jobId: "job-1",
    kind: "agent",
    status,
    result: { task: { description: "Update the CRM contact" }, ...result },
    error: null,
    createdAt: "2026-12-13T10:00:00Z",
    finishedAt: "2026-12-13T10:01:00Z",
  }) as unknown as AgentJob

describe("F-01: web assignments read Core's write rollup", () => {
  for (const rollup of ["verification_inconclusive", "partial_success"]) {
    it(`${rollup}: flagged Not confirmed, with the reason`, () => {
      const a = mapJobToAssignment(job({ outcome: { status: rollup } }))
      expect(a.flag).toEqual({ label: "Not confirmed", tone: "amber", needsLook: true })
      expect(a.blocker).toBe(ASSIGNMENT_UNCONFIRMED)
    })
  }

  it("Core's failed rollup makes the assignment failed", () => {
    expect(mapJobToAssignment(job({ outcome: { status: "failed" } })).status).toBe("failed")
  })

  it("a proven rollup, or none, keeps the plain completed reading", () => {
    for (const result of [{ outcome: { status: "completed", verified: 1 } }, {}]) {
      const a = mapJobToAssignment(job(result))
      expect(a.status).toBe("completed")
      expect(a.flag).toBeNull()
      expect(a.blocker).toBeUndefined()
    }
  })

  it("a reported failure still outranks the rollup flag", () => {
    const flag = assignmentFlag({ status: "completed", error: null, result: { error: "Rate limited", outcome: { status: "partial_success" } } } as never)
    expect(flag?.label).not.toBe("Not confirmed")
  })
})
