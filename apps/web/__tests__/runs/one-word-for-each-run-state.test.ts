import { describe, expect, it } from "vitest"
import { plainStatus, statusWord } from "@/app/(app)/activity/activity-words"
import { runStatusLabel as onWorkflows } from "@/components/workflows/workflow-fleet-model"
import { RUN_LABEL } from "@/lib/goals/outcome-ledger"
import { runProgressPresentation } from "@/lib/runs/run-outcome-display"
import { runStatusLabel } from "@/lib/runs/run-outcome-story"
import { agendaLine, runStateOf, type CalendarEntry } from "@/app/(app)/schedules/_components/month-model"
import { fromRun, itemStatusLabel, runWord, type ScheduleOccurrence } from "@/lib/schedules"
import type { BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"
import type { Run } from "@/types/api"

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

  it("lists what a running run is doing, when that is known, and still counts it as running", () => {
    for (const [stage, word] of [["queued", "Queued"], ["verifying", "Checking the result"], [null, "Running"]] as const) {
      const item = fromRun({ id: "r", workflow_id: "w", status: "running", stage, started_at: "2026-12-30T12:00:00Z" } as Run)
      expect([item.subtitle, item.meta?.Status, itemStatusLabel(item), item.status]).toEqual([word, word, word, "running"])
      const occurrence = { item, date: new Date("2026-12-30T12:00:00Z") } as ScheduleOccurrence
      const state = runStateOf(occurrence, new Date())
      expect([state, agendaLine({ occurrence, state } as CalendarEntry)]).toEqual(["running", word])
      expect(statusWord({ id: "r", status: "running", stage } as BusinessOutcomeDto)).toBe(word)
    }
  })

  it("says so on the Goal page and beside a run's steps too", () => {
    expect([RUN_LABEL.queued, RUN_LABEL.approval, RUN_LABEL.in_progress, RUN_LABEL.awaiting, RUN_LABEL.flagged]).toEqual(
      ["queued", "pending_approval", "running", "verifying", "flagged_for_review"].map((state) => STATES[state]))
    for (const state of ["queued", "pending_approval", "verifying"]) expect(runProgressPresentation(state).label).toBe(STATES[state])
  })
})
