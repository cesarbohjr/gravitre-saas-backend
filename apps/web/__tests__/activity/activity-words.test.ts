import { describe, expect, it } from "vitest"
import { plainActions } from "@/lib/plain-english"
import type { BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"
import { outcomeLine, outcomeTitle, plainFields, statusWord, stepStates, verdictOf } from "@/app/(app)/activity/activity-words"

const ID = "f1ebbc9d-73c7-4c09-869e-8df919288005"
const steps = (...status: string[]) => status.map((s, i) => ({ index: i + 1, label: `Step ${i + 1}`, status: s }))
const outcome = (extra: Partial<BusinessOutcomeDto>): BusinessOutcomeDto => ({ id: ID, runId: ID, ...extra })

describe("activity in words", () => {
  it("names the work when the stored title only repeats the status", () => {
    const waiting = outcome({ title: "Awaiting approval", status: "pending_approval", sections: { timeline: steps("pending", "pending") } })
    expect(outcomeTitle(waiting)).toBe("Step 2")
    expect(outcomeTitle({ ...waiting, title: "P1 tickets reassigned" })).toBe("P1 tickets reassigned")
    expect(statusWord(waiting)).toBe("Waiting for approval")
    expect(outcomeLine(waiting)).toBe("Nothing changes until someone approves.")
    expect(verdictOf(waiting).label).toBe("Not checked yet")
  })

  it("says an app action in words", () => {
    const failed = outcome({ title: "hubspot.lists.create may have been applied: [Errno 11] Busy", status: "failed" })
    expect(outcomeTitle(failed)).toBe("HubSpot lists create may have been applied: Busy")
    expect(plainActions("See docs.example.com or a.user@mail.example.com")).toBe("See docs.example.com or a.user@mail.example.com")
  })

  it("a rejected run says rejected, and steps that never ran don't read as waiting", () => {
    const rejected = outcome({
      title: "Run rejected", status: "cancelled",
      sections: { approval: { status: "rejected" }, timeline: steps("pending", "awaiting_approval"), verification: { verified: false, confidence: "unverified", method: "module_a_terminal_status" } },
    })
    expect(statusWord(rejected)).toBe("Rejected")
    expect(stepStates(rejected).map((s) => s.word)).toEqual(["Didn’t run", "Didn’t run"])
    expect(outcomeLine(rejected)).toBe("It stopped before any step ran.")
    expect(verdictOf(rejected).label).toBe("Nothing to check")
  })

  it("never makes an unproven result look verified, and keeps stored method names off screen", () => {
    const base = { title: "Completed work", status: "completed" }
    const unproven = outcome({ ...base, sections: { timeline: steps("completed"), verification: { verified: false, confidence: "accepted_unproven", method: "module_a_x" } } })
    expect(verdictOf(unproven)).toEqual({ tone: "amber", label: "Accepted, not yet proven", detail: null })
    expect(outcomeLine(unproven)).toBe("All 1 step finished.")
    const unverified = outcome({ ...base, sections: { timeline: steps("completed"), verification: { verified: false, confidence: "unverified", method: "module_a_x" } } })
    expect(verdictOf(unverified).label).toBe("Not verified")
    expect(verdictOf(outcome({ ...base, sections: { timeline: steps("completed") } })).label).toBe("Not verified")
  })

  it("stored fields read as words; ids and sign-in values are left out", () => {
    expect(plainFields({ ticketStatus: "closed_won", workflow_id: ID, api_key: "abc", urgent: true })).toEqual([["Ticket status", "Closed won"], ["Urgent", "Yes"]])
  })
})

describe("a result nobody read back", () => {
  const reported = { id: "x", title: "Done", status: "completed", sections: { verification: { verified: true, method: "module_a_verified_output" } } } as never
  it("is never called verified or counted as verified", async () => {
    const { summarizeActivityView } = await import("@/lib/activity-view-summary")
    expect(verdictOf(reported)).toMatchObject({ tone: "", label: "Reported, not checked" })
    expect(summarizeActivityView([reported, { status: "completed", lifecycleState: "verified", sections: { verification: { verified: true, method: "module_a_verified_output" } } }]).verified).toBe(0)
    expect(summarizeActivityView([{ status: "completed", sections: { verification: { verified: true, method: "source_read_back" } } }]).verified).toBe(1)
    const accepted = { status: "completed", lifecycleState: "verified", sections: { verification: { verified: true, confidence: "accepted_unproven", method: "module_a_async_accepted" } } } as never
    expect(verdictOf(accepted).label).toBe("Accepted, not yet proven")
    expect(summarizeActivityView([accepted]).verified).toBe(0)
  })
})

describe("the title of a run that stopped", () => {
  const run = { id: "x", title: "Failed — The connected app wasn't available.", status: "failed" }
  it("names the workflow, and keeps the error only when there is no name", () => {
    expect(outcomeTitle({ ...run, workflowName: "SLA Rescue" } as never)).toBe("SLA Rescue")
    expect(outcomeTitle(run as never)).toBe("The connected app wasn't available.")
  })
})
