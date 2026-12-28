import { describe, expect, it } from "vitest"
import { everyStepRecorded, changeNeverStarted, runChange } from "@/lib/planned-change"

const read = { name: "Read ticket", config: { action: "freshservice.tickets.get", params: { ticket_id: 4242 } } }
const write = (params: Record<string, unknown> = { ticket_id: 4242, status: 4 }, more = {}) =>
  ({ name: "Update ticket", config: { action: "freshservice.tickets.update_status", params, ...more } })

describe("what a run will change, in words", () => {
  it("names the ticket and its new status", () => {
    expect(runChange({ steps: [read, write()] })).toBe("Set Freshservice ticket 4242 to Resolved")
    expect(runChange({ _core_objective_binding: { action: "freshservice.tickets.update_status", arguments: { ticket_id: 7, status: 3 } } })).toBe("Set Freshservice ticket 7 to Pending")
  })
  it.each([
    ["an unknown status", [write({ ticket_id: 4242, status: 99 })]],
    ["an input an earlier step supplies", [write(undefined, { param_sources: { status: {} } })]],
    ["another change it can't describe", [write(), { name: "Email", config: { action: "gmail.messages.send", params: {} } }]],
    ["two different changes", [write(), write({ ticket_id: 4243, status: 4 })]],
    ["no change at all", [read]],
  ])("says nothing rather than part of it: %s", (_why, steps) => {
    expect(runChange({ steps })).toBeNull()
  })
  it("says nothing when another step also changes something, or an agent decides", () => {
    const ticket = { name: "Set it", config: { invoke_action: "freshservice.tickets.update_status", params: { ticket_id: 4242, status: 4 } } }
    expect(runChange({ steps: [ticket] })).toBe("Set Freshservice ticket 4242 to Resolved")
    for (const extra of [
      { name: "Email", type: "email_send" },
      { name: "Post", node_type: "slack_post_message" },
      { name: "Send", config: { tool_action: "gmail.messages.send" } },
      { name: "Send", invoke_action: "gmail.messages.send" },
      { name: "Decide", type: "agent" },
    ]) expect(runChange({ steps: [ticket, extra] })).toBeNull()
    expect(runChange({ steps: [ticket, { name: "Look", config: { tool_action: "freshservice.tickets.get" } }] })).toBe("Set Freshservice ticket 4242 to Resolved")
  })
  it("knows whether every planned step has a record, and says no when the plan can't be read", () => {
    const plan = { graph: { nodes: [{ name: "Start", node_type: "trigger" }, { name: "A" }, { name: "A" }, { name: "B" }] } }
    expect(everyStepRecorded(plan, ["A", "A", "B"])).toBe(true)
    expect(everyStepRecorded(plan, ["A", "B"])).toBe(false)
    for (const unread of [null, {}, { steps: [] }]) expect(everyStepRecorded(unread, ["A"])).toBe(false)
  })
  it("says nothing for a step that names only a capability", () => {
    const ticket = { name: "Set it", config: { action: "freshservice.tickets.update_status", params: { ticket_id: 1, status: 4 } } }
    expect(runChange({ steps: [ticket, { name: "X", config: { capability_id: "crm.update" } }] })).toBeNull()
  })
  it("says a change wasn't started only when the record shows its step never ran", () => {
    const def = { steps: [read, write()] }
    const rows = (status: string) => [{ name: "Read ticket", status: "failed" }, { name: "Update ticket", status }]
    expect(changeNeverStarted(def, rows("pending"))).toBe(true)
    expect(changeNeverStarted(def, rows("skipped"))).toBe(true)
    for (const status of ["running", "failed", "completed"]) expect(changeNeverStarted(def, rows(status))).toBe(false)
    expect(changeNeverStarted(def, rows("pending").slice(0, 1))).toBe(false)
    expect(changeNeverStarted(null, rows("pending"))).toBe(false)
  })
})
