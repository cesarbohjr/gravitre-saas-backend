import { describe, expect, it } from "vitest"
import { ApiError, PlanRequiredApiError, RateLimitError, RequestTimeoutError, WorkspaceChangedError } from "@/lib/fetcher"
import { describeGoalLoadError } from "@/lib/goals/goal-load-error"

const DB_TEXT = "Cannot coerce the result to a single JSON object"

describe("describeGoalLoadError", () => {
  it("not found: plain words, no retry, status kept for diagnostics, server detail never shown", () => {
    const error = new ApiError(DB_TEXT, 404)
    const p = describeGoalLoadError(error)
    expect(p).toMatchObject({ title: "Goal not found", retry: false, status: 404 })
    expect(JSON.stringify(p)).not.toContain(DB_TEXT)
    // The refusal and its detail stay on the error itself.
    expect(error.message).toBe(DB_TEXT)
    expect(error.status).toBe(404)
  })

  it("refused (403) and signed out (401) do not offer a retry", () => {
    expect(describeGoalLoadError(new ApiError("Not a member of the requested organization", 403))).toMatchObject({ title: "No access to this workspace", retry: false, status: 403 })
    expect(describeGoalLoadError(new ApiError("Role not permitted", 403))).toMatchObject({ title: "No access to this goal", retry: false, status: 403 })
    expect(describeGoalLoadError(new ApiError("Session expired", 401))).toMatchObject({ retry: false, status: 401 })
  })

  it("server failures and unknown errors offer a retry without the server's words", () => {
    const p = describeGoalLoadError(new ApiError('relation "x" does not exist', 500))
    expect(p).toMatchObject({ retry: true, status: 500 })
    expect(p.message).not.toContain("relation")
    expect(describeGoalLoadError(new Error(DB_TEXT))).toMatchObject({ retry: true, status: null })
    expect(describeGoalLoadError(new Error(DB_TEXT)).message).not.toContain(DB_TEXT)
    expect(describeGoalLoadError("boom").retry).toBe(true)
  })

  it("keeps Gravitre's own messages (workspace changed, plan required)", () => {
    const changed = new WorkspaceChangedError(false)
    expect(describeGoalLoadError(changed).message).toBe(changed.message)
    const plan = new PlanRequiredApiError({ error: "plan_required", message: "Your trial has ended. Upgrade to continue using Gravitre." } as never)
    expect(describeGoalLoadError(plan)).toMatchObject({ message: "Your trial has ended. Upgrade to continue using Gravitre.", retry: false, status: 402 })
  })

  it("timeouts and rate limits read plainly and offer a retry", () => {
    const timeout = Object.create(RequestTimeoutError.prototype) as RequestTimeoutError
    expect(describeGoalLoadError(timeout)).toMatchObject({ retry: true, status: null })
    const limited = Object.create(RateLimitError.prototype) as RateLimitError
    expect(describeGoalLoadError(limited)).toMatchObject({ retry: true, status: 429 })
  })
})
