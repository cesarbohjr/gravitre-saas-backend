import { describe, expect, it } from "vitest"
import { describeGoalDraftFailure, goalDraftAttempt } from "@/lib/goal-draft-request"

const body = { goal: "Reduce overdue balances", goalId: "g1", department: undefined, connectors: ["hubspot"] }

describe("goalDraftAttempt (Core CH-70 request identity)", () => {
  it("reuses the request id while the body is unchanged, ignoring undefined fields and key order", () => {
    const first = goalDraftAttempt(null, body)
    expect(first.requestId).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
    const again = goalDraftAttempt(first, { connectors: ["hubspot"], goalId: "g1", goal: "Reduce overdue balances" })
    expect(again.requestId).toBe(first.requestId)
  })
  it("issues a new id when the body changes, so Core never sees one id with two bodies", () => {
    const first = goalDraftAttempt(null, body)
    expect(goalDraftAttempt(first, { ...body, goal: "Cut churn" }).requestId).not.toBe(first.requestId)
  })
})

const http = (status: number, payload: unknown, message = "x") => Object.assign(new Error(message), { status, payload })

describe("describeGoalDraftFailure", () => {
  it("Core's 503 goal_draft_completion_pending keeps the attempt and says no second draft is made", () => {
    const f = describeGoalDraftFailure(http(503, { detail: { code: "goal_draft_completion_pending", id: "wf", requestId: "r" } }))
    expect(f.keepAttempt).toBe(true)
    expect(f.message).toContain("No second draft is created")
  })
  it("a 409 (same id, different body) drops the attempt", () => {
    expect(describeGoalDraftFailure(http(409, { detail: "Request ID already used for another draft" })).keepAttempt).toBe(false)
  })
  it("no answer (network error, client timeout 408, abort) keeps the attempt", () => {
    for (const e of [new TypeError("Failed to fetch"), http(408, undefined, "timed out"), Object.assign(new Error("a"), { name: "AbortError" })]) {
      const f = describeGoalDraftFailure(e)
      expect(f.keepAttempt).toBe(true)
      expect(f.message).toContain("No answer from the server")
    }
  })
  it("other 5xx keep the attempt; a refusal keeps Core's message", () => {
    expect(describeGoalDraftFailure(http(500, {})).message).toContain("didn't confirm")
    expect(describeGoalDraftFailure(http(403, {}, "Admin access required")).message).toBe("Admin access required")
  })
  it("a plain Error from the caller keeps its own wording", () => {
    expect(describeGoalDraftFailure(new Error("The server did not return a workflow")).message).toBe("The server did not return a workflow")
  })
})
