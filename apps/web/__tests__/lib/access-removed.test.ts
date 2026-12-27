import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import { ACCESS_REMOVED_MESSAGE, extractApiErrorMessage, isMembershipDenied } from "@/lib/api-error-message"
import { parseChatError } from "@/lib/chat-errors"
import { ApiError } from "@/lib/fetcher"
import { describeGoalLoadError, goalAccessRefused } from "@/lib/goals/goal-load-error"

const CORE = "Not a member of the requested organization"

describe("access to the workspace was removed", () => {
  it("is said in the same words Core returns and Voice speaks", () => {
    const policy = readFileSync(path.resolve(__dirname, "../../../../backend/app/workflows/policy.py"), "utf8")
    expect(policy).toContain(`ACCESS_REMOVED_MESSAGE = "${ACCESS_REMOVED_MESSAGE}"`)
  })

  it("reads the same from every shape of Core's refusal", () => {
    for (const body of [{ detail: CORE }, { error: CORE, detail: CORE }, { detail: { code: "not_a_member", message: ACCESS_REMOVED_MESSAGE } }])
      expect(extractApiErrorMessage(body)).toBe(ACCESS_REMOVED_MESSAGE)
    expect(parseChatError(new Error(JSON.stringify({ detail: CORE })))).toBe(ACCESS_REMOVED_MESSAGE)
    expect(parseChatError(new Error(JSON.stringify({ detail: ACCESS_REMOVED_MESSAGE })))).toBe(ACCESS_REMOVED_MESSAGE)
  })

  it("is not claimed for another refusal", () => {
    expect(extractApiErrorMessage({ detail: "Role not permitted" })).toBe("Role not permitted")
    expect(isMembershipDenied("Organization membership temporarily unavailable — retry shortly")).toBe(false)
    expect(describeGoalLoadError(new ApiError("Role not permitted", 403)).title).toBe("No access to this goal")
  })

  it("a refusal takes the Goal off the page; an outage does not", () => {
    expect(goalAccessRefused(new ApiError(ACCESS_REMOVED_MESSAGE, 403))).toBe(true)
    expect(goalAccessRefused(new ApiError("down", 503))).toBe(false)
    expect(goalAccessRefused(undefined)).toBe(false)
  })
})
