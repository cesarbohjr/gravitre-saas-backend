import { describe, expect, it } from "vitest"
import { compensationForContext, refreshRunEvidence } from "@/lib/runs/run-outcome-display"

describe("compensation evidence", () => {
  const summary = { compensated: 1, failed: 1, skipped: 1, results: [] }
  const receipt = { runId: "run-one", environment: "staging", summary }

  it("keeps a partial compensation receipt on its original run and environment", () => {
    expect(compensationForContext(receipt, "run-one", "staging")).toBe(summary)
    expect(compensationForContext(receipt, "run-two", "staging")).toBeNull()
    expect(compensationForContext(receipt, "run-one", "production")).toBeNull()
    expect(compensationForContext(null, "run-one", "staging")).toBeNull()
  })

  it("can revalidate independent proof even while the run's failed status remains unchanged", async () => {
    const refreshed = await refreshRunEvidence(
      async () => ({ status: "failed" }),
      async () => ({ compensation: summary }),
    )
    expect(refreshed).toEqual([
      { status: "fulfilled", value: { status: "failed" } },
      { status: "fulfilled", value: { compensation: summary } },
    ])
  })
})
