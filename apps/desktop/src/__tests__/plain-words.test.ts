import { describe, expect, it } from "vitest"
import { normalizeApproval } from "@web/components/approvals/decision-queue/model"
import { askedFor, rowMeta, waitingLine } from "../lib/decision"
import { activityActor, activityNote, activityResults, activityStatus, activityTitle, greeting } from "../lib/model"
import type { ActivityEvent } from "../lib/api"

const ID = "7f3b2c1a-1111-4222-8333-944455556666"
const event = (over: Record<string, unknown>) => ({ id: "e1", title: "Refund sent", occurred_at: "2026-12-28T09:00:00Z", ...over }) as unknown as ActivityEvent

describe("people and results are shown in words, never as codes", () => {
  it("greets by first name, and never by an id", () => {
    expect(greeting("Daniel Kim")).toMatch(/, Daniel$/)
    expect(greeting(ID)).not.toContain(ID.slice(0, 8))
  })

  it("an id in place of a person or a code in place of a title is put into words", () => {
    expect(activityActor(event({ metadata: { actor: ID } }))).not.toContain(ID.slice(0, 8))
    expect(activityTitle(event({ title: "workflow_run_completed" }))).not.toContain("_")
    for (const line of activityResults(event({ metadata: { results: [{ ticket_id: 42, state: { ok: true } }] } }))) expect(line).not.toMatch(/[{}_]/)
  })

  it("a run that finished only in part isn't shown as done", () => {
    expect(activityStatus(event({ status: "completed", title: "Run finished with partial success" })).cls).not.toBe("st-done")
  })

  it("an approval leads with its one change, and says when somebody else decides", () => {
    const a = normalizeApproval({
      id: "a1", title: "SLA Rescue", status: "pending", type: "workflow", gate_type: "execute", requested_by_name: "Maya Torres", viewer_can_approve: false,
      steps: [{ text: "Set the ticket status", access: "write", app: "freshservice", action: "freshservice.tickets.update_status", arguments: { ticket_id: 4242, status: 3 } }],
    })
    expect(askedFor(a)).toBe("Set Freshservice ticket 4242 to Pending")
    expect(rowMeta(a)).toBe("Maya Torres · someone else has to approve")
    expect(waitingLine(1)).toBe("1 request needs a decision.")
  })

  it("a run leads with its workflow's name and never reads partial success as done", () => {
    const run = event({ entity_type: "workflow_run", title: "Workflow run completed", metadata: { workflow_name: "SLA Rescue" } })
    expect([activityTitle(run), activityNote(run)]).toEqual(["SLA Rescue", "Workflow run completed"])
    const partly = { ...run, status: "partial_success" }
    expect(activityStatus(partly)).toEqual({ cls: "st-wait", label: "Partly done" })
    expect(activityNote(partly)).toBe("Workflow run finished partly")
    // No name, or an id instead of one: the event's own title, with nothing under it.
    for (const metadata of [null, { workflow_name: "" }, { workflow_name: ID }]) {
      const plain = event({ entity_type: "workflow_run", title: "Workflow run completed", metadata })
      expect([activityTitle(plain), activityNote(plain)]).toEqual(["Workflow run completed", null])
    }
  })
})
