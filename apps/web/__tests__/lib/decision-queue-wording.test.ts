import { describe, expect, it } from "vitest"
import { approveOffered, cannotApproveNote, changeLine, changeSummary, normalizeApproval, policyCopy, reviewKey, reviewLabel, slaLine, summarySentence, whatWillHappen, whoDecides } from "@/components/approvals/decision-queue/model"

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
  describe("what will change, said above the phone buttons", () => {
    const status = { text: "Set it", action: "freshservice.tickets.update_status", access: "write", arguments: { ticket_id: 4242, status: 4 } }
    const agent = { text: "Decide", access: "read", may_change: true }
    const run = (steps: unknown[], over = {}) => changeSummary(item({ gate_type: "execute", steps, ...over }))
    const connector = (context: Record<string, unknown>, title = "Request") =>
      changeSummary(item({ type: "connector", title, gate_type: context.gate_type, context, steps: [{ text: context.label ?? title, action: context.invoke_action, app: "hubspot", access: "write" }] }))

    it("asks for the rest to be read first exactly when one line can't hold it", () => {
      const of = (steps: unknown[], over = {}) => item({ gate_type: "execute", steps, ...over })
      const label = (steps: unknown[], cut = false) => reviewLabel(of(steps), cut)
      expect(label([status])).toBeNull()
      expect(label([status], true)).toBe("Review the full change")
      expect(label([status, { ...status, arguments: { ticket_id: 4243, status: 4 } }])).toBe("Review all 2 changes")
      expect(label([status, agent, agent])).toBe("Review all 3 changes")
      expect(label(Array.from({ length: 20 }, () => status))).toBe("Review the full request")
      expect(label([])).toBe("Review the full request")
      expect(label([{ text: "Look it up", access: "read" }])).toBeNull()
      expect(label([{ text: "Note", access: "write", arguments: { note: "x".repeat(200) } }])).toBe("Review the full change")
      // An edited request has to be read again.
      expect(reviewKey(of([status]))).not.toBe(reviewKey(of([{ ...status, arguments: { ticket_id: 4242, status: 5 } }])))
    })
    it("the full details name every field being cleared, for workflow and connector requests", () => {
      const run = whatWillHappen(item({ gate_type: "execute", steps: [{ text: "Update deal", access: "write", action: "hubspot.deals.update", arguments: { owner: null, note: "" } }] }))
      expect(run.find((r) => r.term === "Change")?.value).toBe("Update deal. Owner: (empty) · Note: (empty)")
      const chat = whatWillHappen(item({ type: "connector", context: { label: "Update ticket", args: { ticket_id: 4242, tags: [], owner: null } } }))
      expect(chat.filter((r) => ["Tags", "Owner"].includes(r.term)).map((r) => r.value)).toEqual(["(empty)", "(empty)"])
    })
    it("lists each planned change, and what an agent may change", () => {
      const { lines, note } = run([status, agent])
      expect(lines).toEqual([expect.stringContaining("4242"), expect.stringMatching(/^May change: Decide/)])
      expect(note).toBeNull()
    })
    it("says so when a field is emptied", () => {
      expect(run([{ text: "Update deal", access: "write", action: "hubspot.deals.update", arguments: { owner: null, note: "" } }]).lines[0]).toBe("Update deal. Owner: (empty) · Note: (empty)")
    })
    it("shows a chat request's app and values as one change", () => {
      const { lines } = connector({ gate_type: "chat_connector_write", label: "Create contact", integration: "hubspot", invoke_action: "hubspot.contacts.create", parameters: { status: "awaiting_confirm", args: { email: "a@example.com", owner: null } } })
      expect(lines).toEqual(["Create contact in HubSpot. Email: a@example.com · Owner: (empty)"])
    })
    it("says a field inside a group is emptied, and names the connected server", () => {
      const { lines } = connector({ gate_type: "chat_connector_write", label: "Update deal", integration: "mcp", entity: "Acme tools", args: { properties: { owner: null, email: "a@example.com" }, tags: [] } })
      expect(lines).toEqual(["Update deal in Acme tools. Properties: Owner: (empty); Email: a@example.com · Tags: (empty)"])
    })
    it("says a request marked as reading only lists no change", () => {
      expect(changeSummary(item({ type: "connector", gate_type: "chat_connector_write", steps: [{ text: "Search contacts", access: "read" }] }))).toMatchObject({ lines: [], note: "This request is marked as reading only." })
    })
    it("puts an extension change in words, not its code", () => {
      const { lines } = connector({ gate_type: "browser_extension_write", invoke_action: "hubspot.contacts.create", action: "hubspot.contacts.create", args: { email: "a@example.com", page_url: "https://x.example" } }, "Approve extension write: hubspot.contacts.create")
      expect(lines).toHaveLength(1)
      expect(lines[0]).toMatch(/HubSpot/)
      expect(lines[0]).toContain("Email: a@example.com")
      expect(lines[0]).not.toMatch(/contacts\.create|Approve extension|x\.example/)
    })
    it("says an extension workflow's own changes aren't listed", () => {
      const s = connector({ gate_type: "browser_extension_workflow", workflow_name: "Refunds" })
      expect(s).toEqual({ lines: ["Runs the workflow Refunds"], note: "This request doesn't list what that workflow changes.", partial: true })
    })
    it("never claims a full list when it may be cut, only read, out of date or missing", () => {
      expect(run(Array(20).fill(status))).toMatchObject({ partial: true, note: expect.stringContaining("may be more") })
      expect(run([{ text: "Read", access: "read" }]).note).toContain("only read")
      expect(run([status], { plan_changed: true })).toMatchObject({ lines: [], note: expect.stringMatching(/^Nothing/) })
      expect(run([]).note).toContain("doesn't say")
    })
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
