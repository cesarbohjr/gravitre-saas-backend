import { beforeEach, describe, expect, it, vi } from "vitest"

const api = vi.hoisted(() => ({ runs: vi.fn(), approvals: vi.fn(), outcomes: vi.fn() }))
vi.mock("@/lib/api", () => ({ objectivesApi: api }))

import { loadObjectiveActivity, normalizeOutcomes, normalizeRuns, outcomeClaim, runStatusLabel } from "@/lib/objectives/objective-activity"

const err = (status: number) => Object.assign(new Error(`HTTP ${status}`), { status })

beforeEach(() => {
  api.runs.mockReset()
  api.approvals.mockReset()
  api.outcomes.mockReset()
})

describe("CR-3 objective activity", () => {
  it("reads as unavailable while Core does not serve the routes, never as empty", async () => {
    api.runs.mockRejectedValue(err(404))
    api.approvals.mockResolvedValue([])
    api.outcomes.mockResolvedValue([])
    await expect(loadObjectiveActivity("obj-1", "org-a")).resolves.toEqual({ state: "unavailable" })
    for (const s of [405, 501]) {
      api.runs.mockRejectedValue(err(s))
      await expect(loadObjectiveActivity("obj-1", "org-a")).resolves.toEqual({ state: "unavailable" })
    }
  })

  it("surfaces real errors, including an intentional 403, instead of hiding them", async () => {
    api.runs.mockRejectedValue(err(403))
    api.approvals.mockResolvedValue([])
    api.outcomes.mockResolvedValue([])
    await expect(loadObjectiveActivity("obj-1", "org-a")).rejects.toMatchObject({ status: 403 })
    api.runs.mockRejectedValue(err(500))
    await expect(loadObjectiveActivity("obj-1", "org-a")).rejects.toMatchObject({ status: 500 })
  })

  it("asks Core for the workspace the page is in", async () => {
    api.runs.mockResolvedValue([])
    api.approvals.mockResolvedValue({ items: [{ id: "ap-1", title: "Send renewal emails" }] })
    api.outcomes.mockResolvedValue([])
    const result = await loadObjectiveActivity("obj-1", "org-a")
    expect(api.runs).toHaveBeenCalledWith("obj-1", "org-a")
    expect(api.outcomes).toHaveBeenCalledWith("obj-1", "org-a")
    expect(result).toEqual({ state: "available", runs: [], approvals: [{ id: "ap-1", title: "Send renewal emails" }], outcomes: [] })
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
