import { describe, expect, it } from "vitest"
import { activityFromProgress, normalizeOutcomes, normalizeRuns, outcomeClaim, runStatusLabel } from "@/lib/objectives/objective-activity"

describe("CR-3 objective activity (progress.activity)", () => {
  it("reads as unavailable while Core omits the block, never as empty", () => {
    expect(activityFromProgress(undefined)).toEqual({ state: "unavailable" })
    expect(activityFromProgress(null)).toEqual({ state: "unavailable" })
    expect(activityFromProgress("junk")).toEqual({ state: "unavailable" })
  })

  it("treats a partial block as unavailable rather than reporting the missing lists as empty", () => {
    expect(activityFromProgress({ runs: [], approvals: [] })).toEqual({ state: "unavailable" })
    expect(activityFromProgress({ runs: [], approvals: {}, outcomes: [] })).toEqual({ state: "unavailable" })
  })

  it("validates every list Core sends", () => {
    const result = activityFromProgress({
      runs: [{ playRunId: "r1", playKey: "sla-rescue", status: "RUNNING" }],
      approvals: [{ id: "ap-1", title: "Send renewal emails" }, { title: "no id" }],
      outcomes: [],
    })
    expect(result).toEqual({
      state: "available",
      runs: [{ playRunId: "r1", playKey: "sla-rescue", status: "running", startedAt: null, finishedAt: null }],
      approvals: [{ id: "ap-1", title: "Send renewal emails" }],
      outcomes: [],
    })
  })

  it("drops rows missing their identifiers instead of filling them in", () => {
    expect(normalizeRuns([{ playRunId: "r1", playKey: "stalled_deal_recovery", status: "COMPLETED" }, { playKey: "x" }, null, "junk"])).toEqual([
      { playRunId: "r1", playKey: "stalled_deal_recovery", status: "completed", startedAt: null, finishedAt: null },
    ])
    expect(normalizeOutcomes([{ outcomeId: "o1", verificationStatus: "verified", value: 1200, sourceUrl: "javascript:alert(1)" }, { outcomeId: "o2" }])).toEqual([
      { outcomeId: "o1", playRunId: null, verificationStatus: "verified", confidence: null, value: 1200, verifiedAt: null, sourceUrl: null },
    ])
  })

  it("never words a finished run as a result, and shows a value only when verified", () => {
    expect(runStatusLabel("completed")).toBe("Steps finished")
    expect(runStatusLabel("pending_approval")).toBe("Waiting for approval")
    expect(runStatusLabel("something_new")).toBe("Status not reported")
    expect(outcomeClaim("verified")).toEqual({ label: "Verified in the source system", showsValue: true })
    expect(outcomeClaim("awaiting_verification").showsValue).toBe(false)
    expect(outcomeClaim("failed")).toEqual({ label: "Could not be verified", showsValue: false })
    expect(outcomeClaim("mystery")).toEqual({ label: "Verification not reported", showsValue: false })
  })
})
