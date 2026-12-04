import { describe, expect, it } from "vitest"
import { runOutcomeProjectionKey } from "@/lib/runs/run-outcome-display"

describe("run detail business outcome projection", () => {
  it("requests a fresh same-run projection when Core finishes verifying", () => {
    const activeKey = runOutcomeProjectionKey("run-17", "verifying")
    const verifiedKey = runOutcomeProjectionKey("run-17", "completed")
    const failedKey = runOutcomeProjectionKey("run-17", "failed")

    expect(activeKey).toEqual(["/api/business-outcomes/run-17", "verifying"])
    expect(verifiedKey).toEqual(["/api/business-outcomes/run-17", "completed"])
    expect(failedKey).toEqual(["/api/business-outcomes/run-17", "failed"])
  })

  it("keeps repeated polls stable and isolates other runs", () => {
    expect(runOutcomeProjectionKey("run-17", "VERIFYING")).toEqual(
      runOutcomeProjectionKey("run-17", "verifying"),
    )
    expect(runOutcomeProjectionKey("run-18", "verifying")).not.toEqual(
      runOutcomeProjectionKey("run-17", "verifying"),
    )
  })

  it("waits for an observed run status rather than using the placeholder", () => {
    expect(runOutcomeProjectionKey("run-17")).toBeNull()
    expect(runOutcomeProjectionKey("", "verifying")).toBeNull()
  })
})
