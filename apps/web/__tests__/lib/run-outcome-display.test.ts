import { describe, expect, it } from "vitest"
import {
  collectRunActions,
  collectRunSystems,
  lastCompletedStepSummary,
  runHeadlineFallback,
  runOutcomeHeadline,
} from "@/lib/runs/run-outcome-display"

describe("run-outcome-display", () => {
  it("prefers a recorded business title and never invents a result", () => {
    expect(
      runOutcomeHeadline({
        businessTitle: "Contact assigned",
        goal: "Route inbound",
        lastCompletedSummary: "wrote owner",
      }),
    ).toBe("Contact assigned")
    expect(runOutcomeHeadline({})).toBeNull()
  })

  it("collects systems and actions only from recorded snapshots", () => {
    const steps = [
      {
        name: "CRM write",
        status: "completed",
        outputSnapshot: { invoke_action: "hubspot.contacts.update", summary: "owner set" },
      },
      { name: "Notify", status: "pending", outputSnapshot: {} },
    ]
    expect(collectRunSystems(steps)).toEqual(["hubspot"])
    expect(collectRunActions(steps)).toEqual(["hubspot.contacts.update", "Notify"])
    expect(lastCompletedStepSummary(steps)).toBe("owner set")
  })

  it("falls back to the run state and never reads as success when nothing was recorded", () => {
    expect(runHeadlineFallback("failed")).toBe("Run failed before a result was recorded")
    expect(runHeadlineFallback("verifying")).toBe("Checking results with your systems")
    expect(runHeadlineFallback("completed")).toBe("Finished, no result recorded")
    expect(runHeadlineFallback("Not reported")).toBe("No result recorded for this run")
    expect(runHeadlineFallback(undefined)).toBe("No result recorded for this run")
  })
})
