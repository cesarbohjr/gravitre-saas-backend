import { describe, expect, it, vi } from "vitest"
import { followRunOutcomeTransition, formatRunOutcomeProjection, outcomeMatchesRun, presentRunOutcomeProjection, runMatchesWorkspace, scopedDurableEffects } from "@/lib/runs/scoped-run-outcome"

import { runDetailRefreshInterval } from "@/lib/runs/run-outcome-display"

const scope = { orgId: "org-a", environment: "staging" }
const runId = "run-a"

describe("run detail scope", () => {
  it("accepts only the requested run in the requested environment", () => {
    expect(runMatchesWorkspace({ id: runId, environment: "staging" }, runId, scope)).toBe(true)
    expect(runMatchesWorkspace({ id: runId, environment: "production" }, runId, scope)).toBe(false)
    expect(runMatchesWorkspace({ id: "run-b", environment: "staging" }, runId, scope)).toBe(false)
    expect(runMatchesWorkspace({ id: runId }, runId, scope)).toBe(false)
    expect(runMatchesWorkspace(undefined, runId, scope)).toBe(false)
  })

  it("does not join an outcome from another run or organization", () => {
    const outcome = { id: runId, runId, orgId: "org-a" }
    expect(outcomeMatchesRun(outcome, runId, scope)).toBe(true)
    expect(outcomeMatchesRun({ ...outcome, orgId: "org-b" }, runId, scope)).toBe(false)
    expect(outcomeMatchesRun({ ...outcome, runId: "run-b" }, runId, scope)).toBe(false)
    expect(outcomeMatchesRun({ ...outcome, id: "run-b" }, runId, scope)).toBe(false)
    expect(outcomeMatchesRun({ ...outcome, runId: null }, runId, scope)).toBe(false)
    expect(outcomeMatchesRun(null, runId, scope)).toBe(false)
  })
})

describe("run detail projection presentation", () => {
  it("does not elevate legacy verification flags or confidence to durable proof", () => {
    for (const verification of [{ verified: true }, { confidence: "verified" as const }]) {
      const source = { id: runId, title: "Outcome", sections: { verification: { ...verification, detail: "Verified by projection", method: "legacy" } } }
      const shown = presentRunOutcomeProjection(source)
      expect(shown.title).toBe(source.title)
      expect(shown.sections?.verification).toMatchObject({ confidence: "unverified", verified: false })
      expect(shown.sections?.verification?.detail).toBeUndefined()
      expect(source.sections.verification.detail).toBe("Verified by projection")
      expect(formatRunOutcomeProjection(source)).toBeNull()
    }
  })

  it("withholds positive projection status, lifecycle and history even without a verification section", () => {
    for (const positive of [
      { status: "verified" },
      { lifecycleState: "Verified " },
      { lifecycleStatesReached: ["created", "verified", "presented"] },
    ]) {
      const source = { id: runId, title: "Outcome", ...positive }
      const shown = presentRunOutcomeProjection(source)
      expect(shown.status).toBeUndefined()
      expect(shown.lifecycleState).toBeUndefined()
      expect(shown.lifecycleStatesReached ?? []).not.toContain("verified")
      expect(formatRunOutcomeProjection(source)).toBeNull()
    }
  })

  it("retains actual workflow completion and non-verification lifecycle signals", () => {
    const source = { id: runId, title: "Outcome", status: "completed", lifecycleState: "presented", lifecycleStatesReached: ["created", "presented"] }
    expect(presentRunOutcomeProjection(source)).toBe(source)
    expect(formatRunOutcomeProjection(source)).toContain("Run outcome status: completed")
  })

  it("retains an unconfirmed acknowledgement and review signals", () => {
    const verification = {
      confidence: "accepted_unproven" as const,
      verified: true,
      reviewState: "flagged_for_review",
      checkFailed: "readback",
    }
    const source = { id: runId, status: "partial_success", sections: { verification } }
    expect(presentRunOutcomeProjection(source)).toMatchObject({
      status: "partial_success",
      sections: { verification: { ...verification, verified: false } },
    })
    const unverified = { id: runId, sections: { verification: { verified: false } } }
    expect(presentRunOutcomeProjection(unverified)).toBe(unverified)
    expect(formatRunOutcomeProjection({ ...unverified, title: "Scoped result" })).toContain(
      "Workflow summary only. This is not independent verification of the outcome.",
    )
  })
})

describe("independent business effects", () => {
  const environmentId = "00000000-0000-0000-0000-000000000001"
  const effect = { outcomeId: "00000000-0000-0000-0000-000000000002",
    receiptId: "00000000-0000-0000-0000-000000000003",
    verifiedAt: "2026-12-05T00:50:00Z", result: "failure" }
  const run = { id: runId, environment: scope.environment, environmentId }
  const evidence = { orgId: scope.orgId, environmentId, runId, effects: [effect] }

  it("shows a verified negative result without promoting workflow completion", () => {
    expect(scopedDurableEffects(evidence, run, runId, scope)).toEqual([effect])
    expect(scopedDurableEffects({ status: "completed", verified: true }, run, runId, scope)).toEqual([])
  })

  it("fails closed on identity mismatches, invalid rows or duplicate outcomes", () => {
    for (const invalid of [
      { ...evidence, orgId: "another-tenant" },
      { ...evidence, runId: "another-run" },
      { ...evidence, environmentId: "00000000-0000-0000-0000-000000000009" },
      { ...evidence, effects: [{ ...effect, receiptId: "missing" }] },
      { ...evidence, effects: [{ ...effect, verifiedAt: "2026-12-05" }] },
      { ...evidence, effects: [effect, effect] },
    ]) expect(scopedDurableEffects(invalid, run, runId, scope)).toEqual([])
    expect(scopedDurableEffects(evidence, { ...run, environmentId: null }, runId, scope)).toEqual([])
  })
})

describe("run-detail evidence refresh", () => {
  it("keeps watching approved and queued runs without polling completed ones", () => {
    expect(["approved", "queued", "pending", "verifying"].map(runDetailRefreshInterval)).toEqual([2000, 2000, 2000, 2000])
    expect(["completed", "failed", "cancelled", undefined].map(runDetailRefreshInterval)).toEqual([0, 0, 0, 0])
  })

  it("refreshes a changed run, then allows a bounded late-measurement window", () => {
    vi.useFakeTimers()
    try {
      const refresh = vi.fn()
      followRunOutcomeTransition(undefined, "running", () => true, refresh)
      followRunOutcomeTransition("running", "running", () => true, refresh)
      expect(refresh).not.toHaveBeenCalled()
      followRunOutcomeTransition("verifying", "completed", () => true, refresh)
      expect(refresh).toHaveBeenCalledTimes(1)
      vi.advanceTimersByTime(4000)
      expect(refresh).toHaveBeenCalledTimes(2)
      vi.advanceTimersByTime(11000)
      expect(refresh).toHaveBeenCalledTimes(3)
      vi.advanceTimersByTime(60000)
      expect(refresh).toHaveBeenCalledTimes(3)
    } finally {
      vi.useRealTimers()
    }
  })

  it("does not revalidate old evidence after switching scope or unmounting", () => {
    vi.useFakeTimers()
    try {
      let current = true
      const refresh = vi.fn()
      const stop = followRunOutcomeTransition("queued", "completed", () => current, refresh)
      expect(refresh).toHaveBeenCalledTimes(1)
      current = false
      vi.advanceTimersByTime(4000)
      expect(refresh).toHaveBeenCalledTimes(1)
      stop?.()
      current = true
      vi.advanceTimersByTime(15000)
      expect(refresh).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })
})
