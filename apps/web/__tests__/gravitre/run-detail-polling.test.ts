import { describe, expect, it } from "vitest"
import { runDetailRefreshInterval, runOutcomeProjectionKey } from "@/lib/runs/run-outcome-display"

describe("run details lifecycle polling", () => {
  it.each([
    "pending", "queued", "pending_approval", "awaiting_approval", "needs_approval",
    "approved", "running", "verifying", "paused",
  ])("keeps observing Core while %s may advance", (status) => {
    expect(runDetailRefreshInterval(status)).toBe(2000)
  })

  it.each([
    "completed", "partial_success", "flagged_for_review", "verification_inconclusive",
    "failed", "cancelled", "rejected", "constructor", "unknown", undefined,
  ])("does not poll terminal or unrecognized state %s", (status) => {
    expect(runDetailRefreshInterval(status)).toBe(0)
  })

  it("still polls a queued same-run outcome until Core reports completion", () => {
    const statuses = ["queued", "approved", "running", "verifying", "completed"]
    expect(statuses.map(runDetailRefreshInterval)).toEqual([2000, 2000, 2000, 2000, 0])
    expect(statuses.map((status) => runOutcomeProjectionKey("run-1", status))).toEqual(
      statuses.map((status) => ["/api/business-outcomes/run-1", status]),
    )
  })
})
