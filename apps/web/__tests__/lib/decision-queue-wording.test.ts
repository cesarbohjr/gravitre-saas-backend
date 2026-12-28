import { describe, expect, it } from "vitest"
import { approveOffered, cannotApproveNote, changeLine, normalizeApproval, summarySentence, whatWillHappen, whoDecides } from "@/components/approvals/decision-queue/model"

const item = (over: Record<string, unknown> = {}) => normalizeApproval({ id: "run-1", status: "pending", title: "SLA Rescue", requested_by: "asker", ...over })

describe("whose decision a listed request is", () => {
  it.each([
    [true, "You can decide this", true],
    [false, "Waiting for someone else to approve", false],
    [null, "Decision pending", true],
    [undefined, "Decision pending", true],
  ])("viewer_can_approve=%s", (viewer_can_approve, who, offered) => {
    const a = item({ viewer_can_approve })
    expect([whoDecides(a), approveOffered(a)]).toEqual([who, offered])
  })
  it("a request whose plan changed is out of date and offers no Approve, even to an approver", () => {
    const a = item({ viewer_can_approve: true, plan_changed: true })
    expect([whoDecides(a), approveOffered(a)]).toEqual(["Out of date", false])
    expect(cannotApproveNote(a, "approver")).toMatch(/plan changed.*Reject it/)
  })
  it("tells the person who asked why they can't approve, and anyone else that it's their role", () => {
    const a = item({ viewer_can_approve: false })
    expect(cannotApproveNote(a, "asker")).toContain("You asked for this")
    expect(cannotApproveNote(a, "viewer")).toContain("Your role can't approve this one")
  })
  it("tells someone who already approved that another person is needed, not that their role can't", () => {
    const a = item({ viewer_can_approve: false, decisions: [{ approver_id: "viewer", status: "approved" }] })
    expect(cannotApproveNote(a, "viewer")).toContain("You already approved this")
    expect(cannotApproveNote(a, "other")).toContain("Your role can't approve this one")
  })
  it("a line about the change is left out when an agent may change more", () => {
    const steps = [{ text: "Set it", action: "freshservice.tickets.update_status", access: "write", arguments: { ticket_id: 4242, status: 4 } }]
    const gate = { gate_type: "execute", steps }
    expect(changeLine(item(gate))).toContain("4242")
    const withAgent = item({ ...gate, steps: [...steps, { text: "Decide", access: "read", may_change: true }] })
    expect(changeLine(withAgent)).toBeNull()
    expect(whatWillHappen(withAgent).find((r) => r.term === "May also change")?.value).toContain("Decide")
  })
  it("the shared count never says the decisions are this person's", () => {
    for (const n of [0, 1, 3]) expect(Object.values(summarySentence(n, 0)).join(" ")).not.toMatch(/waiting on you/i)
  })
  it("shows no change sentence when the plan doesn't say what changes", () => {
    expect(changeLine(item())).toBeNull()
  })
})
