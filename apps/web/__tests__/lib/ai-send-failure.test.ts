import { describe, expect, it } from "vitest"
import { aiSendFailureFrom } from "@/lib/ai-send-failure"

describe("aiSendFailureFrom", () => {
  it("treats Gravitre's JSON error answer as answered, with the readable reason", () => {
    expect(aiSendFailureFrom(new Error(JSON.stringify({ detail: "Payment required" })))).toEqual({
      reason: "AI usage limit reached — check billing settings",
      answered: true,
    })
    expect(aiSendFailureFrom(new Error(JSON.stringify({ detail: "Unauthorized" }))).reason).toBe("Please sign in again to continue")
  })

  it("treats a dropped connection with no answer as not answered", () => {
    const failure = aiSendFailureFrom(new Error("network error"))
    expect(failure.answered).toBe(false)
    expect(failure.reason.length).toBeGreaterThan(0)
  })

  it("does not count an empty detail as an answer", () => {
    expect(aiSendFailureFrom(new Error(JSON.stringify({ detail: "" }))).answered).toBe(false)
  })
})
