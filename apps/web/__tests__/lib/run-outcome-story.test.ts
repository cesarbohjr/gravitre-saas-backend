import { describe, expect, it } from "vitest"
import {
  noOutcomeDetail,
  outcomeCheck,
  runArtKind,
  runMayReport,
  runExecutionLead,
  runReachedOutcome,
  runStatusLabel,
  runStatusTone,
} from "@/lib/runs/run-outcome-story"

const steps = (...statuses: string[]) => statuses.map((status, i) => ({ name: `Step ${i + 1}`, status }))

describe("run outcome story", () => {
  it("labels and tones run statuses in plain language", () => {
    expect(runStatusLabel("awaiting_approval")).toBe("Waiting for approval")
    expect(runStatusLabel("some_new_state")).toBe("Some new state")
    expect(runStatusTone("completed")).toBe("green")
    expect(runStatusTone("rejected")).toBe("red")
    expect(runStatusTone("awaiting_approval")).toBe("amber")
  })

  it("describes execution without claiming the outcome", () => {
    expect(runExecutionLead("completed", steps("completed", "completed"))).toBe("All 2 steps finished.")
    expect(runExecutionLead("awaiting_approval", steps("awaiting_approval", "pending"))).toContain("Paused at “Step 1”")
    expect(runExecutionLead("rejected", steps("pending", "skipped"))).toBe(
      "The approval was rejected, so the run stopped. 1 later step was skipped.",
    )
    // Skipped steps do not count as finished work.
    expect(runExecutionLead("failed", steps("completed", "failed", "skipped"))).toBe(
      "Stopped when “Step 2” failed. 1 of 3 steps finished before that.",
    )
    // An analysis the run can do without failed first; the change after it is what stopped the run.
    const [read, analysis, change] = steps("completed", "failed", "failed")
    expect(runExecutionLead("failed", [read, { ...analysis, optional: true }, change])).toBe(
      "Stopped when “Step 3” failed. 1 of 3 steps finished before that.",
    )
    // Nothing else is marked as failed: the page doesn't know what stopped the run, and doesn't guess.
    expect(runExecutionLead("failed", [read, { ...analysis, optional: true }])).toBe("The run failed. 1 of 2 steps finished.")
    expect(runExecutionLead("verification_inconclusive", [read, { ...analysis, optional: true }])).toBe(
      "1 of 2 steps finished. Gravitre couldn’t confirm the result.",
    )
    expect(runExecutionLead("completed", [read, { ...analysis, optional: true }])).toContain("carried on without it")
    for (const status of ["completed", "awaiting_approval", "rejected"]) {
      expect(runExecutionLead(status, steps("completed"))).not.toMatch(/verif/i)
    }
  })

  it("a change the app never confirmed is 'Not confirmed', and a Goal run points at the Goal's own check", () => {
    const base = { loading: false, error: false, effects: [], hasProjection: true }
    expect(outcomeCheck({ ...base, unconfirmed: true }).value).toBe("Not confirmed")
    expect(outcomeCheck({ ...base, onGoal: true })).toMatchObject({ value: "See the Goal", tone: "amber" })
    // An unconfirmed change outranks the pointer: it needs checking first.
    expect(outcomeCheck({ ...base, onGoal: true, unconfirmed: true }).value).toBe("Not confirmed")
  })

  it("a run where no step finished has no result to check, and a partly done one names what didn't finish", () => {
    const base = { loading: false, error: false, effects: [], hasProjection: true, nothingFinished: true }
    expect(outcomeCheck(base)).toMatchObject({ value: "None", sentence: "Nothing was verified." })
    // A change that may have been made still has to be checked first.
    expect(outcomeCheck({ ...base, unconfirmed: true }).value).toBe("Not confirmed")
    expect(runExecutionLead("partial_success", steps("completed", "failed"))).toContain("1 of 2 steps finished. “Step 2” didn’t.")
  })

  it("only reports Verified from independent effects, never from the projection", () => {
    expect(outcomeCheck({ loading: false, error: false, effects: [], hasProjection: true }).value).toBe("Not checked")
    expect(outcomeCheck({ loading: false, error: false, effects: [{ result: "success" }], hasProjection: true }).value).toBe("Verified")
    expect(outcomeCheck({ loading: false, error: false, effects: [{ result: "success" }, { result: "failure" }], hasProjection: false })).toMatchObject({
      value: "Target missed",
      tone: "red",
    })
    expect(outcomeCheck({ loading: false, error: true, effects: [], hasProjection: true }).value).toBe("Unavailable")
    expect(outcomeCheck({ loading: false, error: false, effects: [], hasProjection: false }).value).toBe("None reported")
  })

  it("never says every step finished when a completed run has a step that didn't", () => {
    expect(runExecutionLead("completed", steps("completed", "failed", "completed"))).toBe(
      "2 of 3 steps finished. “Step 2” failed, and the run carried on without it.")
    expect(runExecutionLead("completed", steps("completed", "skipped"))).toBe("1 of 2 steps finished. 1 step was skipped.")
    expect(runExecutionLead("completed", steps("completed", "failed", "skipped", "skipped"))).toBe(
      "1 of 4 steps finished. “Step 2” failed, and the run carried on without it. 2 steps were skipped.")
    expect(runExecutionLead("completed", steps("completed", "pending"))).toBe("1 of 2 steps finished.")
  })

  it("doesn't count an interrupted attempt that a later attempt replaced", () => {
    expect(runExecutionLead("completed", steps("completed", "interrupted", "completed", "completed"))).toBe("All 3 steps finished.")
    expect(runExecutionLead("completed", steps("completed", "interrupted", "failed"))).toBe(
      "1 of 2 steps finished. “Step 3” failed, and the run carried on without it.")
    expect(runExecutionLead("partial_success", steps("completed", "interrupted", "failed"))).toContain("1 of 2 steps finished.")
  })

  it("never says every step finished when an inconclusive run has a step that didn't", () => {
    expect(runExecutionLead("verification_inconclusive", steps("completed", "completed", "failed")))
      .toBe("“Step 3” couldn't be confirmed. 2 of 3 steps finished before that.")
    expect(runExecutionLead("verification_inconclusive", steps("completed"))).toMatch(/couldn’t confirm the result/)
  })

  it.each([
    ["flagged_for_review", "The run was flagged for a person to review."],
    ["verifying", "Gravitre is checking the result in the connected app."],
    ["verification_inconclusive", "Gravitre couldn’t confirm the result."],
  ])("counts the steps that finished when a run is %s", (status, then) => {
    expect(runExecutionLead(status, steps("completed", "completed", "running"))).toBe(`2 of 3 steps finished. ${then}`)
    expect(runExecutionLead(status, steps("completed", "completed"))).toBe(`All 2 steps finished. ${then}`)
    expect(runExecutionLead(status, [])).toBe(then)
  })

  it("explains a missing outcome by run state", () => {
    expect(noOutcomeDetail("awaiting_approval")).toMatch(/remaining steps/)
    expect(noOutcomeDetail("rejected")).toMatch(/stopped before finishing/)
    expect(noOutcomeDetail("completed")).toMatch(/did not report a business result/)
    expect(runReachedOutcome("completed")).toBe(true)
    expect(runReachedOutcome("rejected")).toBe(false)
  })

  it("has nothing to report while it runs with no step finished", () => {
    expect(runMayReport("running", steps("running", "pending"))).toBe(false)
    expect(runMayReport("running", [])).toBe(false)
    expect(runMayReport("approved", steps("running"))).toBe(false)
    expect(runMayReport("paused", steps("running", "pending"))).toBe(false)
    expect(runMayReport("pending_approval", steps("pending"))).toBe(false)
    expect(runMayReport("running", steps("completed", "running"))).toBe(true)
    expect(runMayReport("awaiting_approval", steps("completed", "awaiting_approval"))).toBe(true)
    expect(runMayReport("failed", steps("failed"))).toBe(true)
  })

  it("picks hero art that matches the state", () => {
    expect(runArtKind("failed")).toBe("timeline-failed")
    expect(runArtKind("awaiting_approval")).toBe("decision-waiting")
    expect(runArtKind("rejected")).toBe("decision-done")
    expect(runArtKind("completed")).toBe("timeline")
  })
})
