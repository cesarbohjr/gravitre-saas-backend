import { describe, expect, it } from "vitest"
import { plainStatus } from "@/app/(app)/activity/activity-words"
import { runStatusLabel as onWorkflows } from "@/components/workflows/workflow-fleet-model"
import { RUN_LABEL } from "@/lib/goals/outcome-ledger"
import { runProgressPresentation } from "@/lib/runs/run-outcome-display"
import { runStatusLabel } from "@/lib/runs/run-outcome-story"
import { runWord } from "@/lib/schedules"

const STATES: Record<string, string> = {
  queued: "Queued",
  pending_approval: "Waiting for approval",
  awaiting_approval: "Waiting for approval",
  running: "Running",
  verifying: "Checking the result",
  verification_inconclusive: "Couldn’t confirm",
  partial_success: "Partly done",
  flagged_for_review: "Flagged for review",
  paused: "Paused",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  rejected: "Rejected",
}

describe("a run's state is called the same everywhere", () => {
  it.each(Object.entries(STATES))("%s", (state, word) => {
    for (const label of [runStatusLabel, onWorkflows, runWord, plainStatus]) expect(label(state)).toBe(word)
  })

  it("says so on the Goal page and beside a run's steps too", () => {
    expect([RUN_LABEL.queued, RUN_LABEL.approval, RUN_LABEL.in_progress, RUN_LABEL.awaiting, RUN_LABEL.flagged]).toEqual(
      ["queued", "pending_approval", "running", "verifying", "flagged_for_review"].map((state) => STATES[state]))
    for (const state of ["queued", "pending_approval", "verifying"]) expect(runProgressPresentation(state).label).toBe(STATES[state])
  })
})
