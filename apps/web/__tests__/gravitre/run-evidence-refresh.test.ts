import { describe, expect, it, vi } from "vitest"
import { refreshRunEvidence } from "@/lib/runs/run-outcome-display"

describe("refreshing run evidence", () => {
  it("refreshes the independent proof for a run whose status has not changed", async () => {
    const refreshRun = vi.fn(async () => ({ status: "completed" }))
    const refreshOutcome = vi.fn(async () => ({ verification: "verified" }))

    expect(await refreshRunEvidence(refreshRun, refreshOutcome)).toEqual([
      { status: "fulfilled", value: { status: "completed" } },
      { status: "fulfilled", value: { verification: "verified" } },
    ])
    expect(refreshRun).toHaveBeenCalledTimes(1)
    expect(refreshOutcome).toHaveBeenCalledTimes(1)
  })

  it("does not prevent either source updating when the other is unavailable", async () => {
    const fail = () => Promise.reject(new Error("unavailable"))
    const succeed = () => Promise.resolve("fresh")

    const runFails = await refreshRunEvidence(fail, succeed)
    const outcomeFails = await refreshRunEvidence(succeed, fail)
    expect(runFails.map((entry) => entry.status)).toEqual(["rejected", "fulfilled"])
    expect(outcomeFails.map((entry) => entry.status)).toEqual(["fulfilled", "rejected"])
  })
})
