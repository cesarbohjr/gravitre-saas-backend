import { describe, expect, it } from "vitest"
import { approveOffered, cannotApproveNote, changeLine, normalizeApproval, policyCopy, slaLine, summarySentence, whatWillHappen, whoDecides } from "@/components/approvals/decision-queue/model"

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

describe("late requests and who can approve, in plain words", () => {
  it("says overdue, never SLA", () => {
    const now = Date.parse("2026-12-28T12:00:00Z")
    const late = item({ requested_at: "2026-12-28T08:00:00Z", sla_deadline: "2026-12-28T10:00:00Z" })
    expect(slaLine(late, now)).toEqual({ text: expect.stringMatching(/^Overdue · waiting 4 h/), breached: true })
    expect(summarySentence(1, 1).rest).toBe(" and overdue. Nothing changes until someone approves.")
    expect(summarySentence(3, 2).rest).toBe(", 2 overdue. Nothing changes until someone approves.")
    expect(summarySentence(2, 0).rest).toBe(". Nothing changes until someone approves.")
  })
  it("names the roles that can approve, all of them and no others", () => {
    const body = (approverRoles?: string[]) =>
      policyCopy({ ...item(), policy: { source: "workflow_policy", scope: "org", approverRoles } } as unknown as Parameters<typeof policyCopy>[0])?.body
    expect(body(["admin", "owner"])).toBe("Admins and owners can approve.")
    expect(body(["admin"])).toBe("Admins can approve.")
    expect(body()).toBe("Workspace admins can approve.")
  })
})
