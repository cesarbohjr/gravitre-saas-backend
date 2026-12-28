import { describe, expect, it } from "vitest"
import { exactRequest, normalizeApproval, whatWillHappen } from "@/components/approvals/decision-queue/model"
import { looksLikeCode, plainLabel } from "@/lib/display-names"

const ID = "7b063d0d-6bb6-4591-b379-76ebe93a2b51"
const OTHER = ID.replace("7b", "8c")

describe("someone deciding can always see what they are deciding", () => {
  it("keeps the number that names the record", () => {
    const a = normalizeApproval({ id: "1", gate_type: "tool_action", type: "write", title: "Delete invoice 202612280001", context: { action: "Delete invoice 202612280001" } })
    expect(a.title).toBe("Delete invoice 202612280001")
    expect(whatWillHappen(a)).toContainEqual({ term: "Action", value: "Delete invoice 202612280001" })
  })
  it("keeps a step's words when it holds a number or an id", () => {
    const a = normalizeApproval({ id: "1", gate_type: "workflow", steps: [{ text: "Update contact 123456789012 to churned", access: "write" }, { text: `Close ticket ${ID} as resolved`, access: "write" }] })
    expect(a.steps.map((s) => s.text)).toEqual(["Update contact 123456789012 to churned", "Close ticket as resolved"])
  })
  it("offers the literal record ids and values that will be sent", () => {
    const a = normalizeApproval({ id: "1", gate_type: "tool_action", type: "write", title: "Update deals", context: { action: "Update deals", args: { record_ids: [ID, OTHER], stage: "closed_won" } } })
    expect(whatWillHappen(a).map((r) => r.value)).toEqual(expect.arrayContaining(["2 saved records", "Closed won"]))
    for (const literal of [ID, OTHER, "closed_won"]) expect(exactRequest(a)).toContain(literal)
  })
  it("includes each step's own values", () => {
    const a = normalizeApproval({ id: "1", steps: [{ text: "Update", action: "crm.update", access: "write", arguments: { stage: "closed_won" } }] })
    expect(exactRequest(a)).toBe("Update\nStage: closed_won")
    expect(exactRequest(normalizeApproval({ id: "1" }))).toBeNull()
  })
  it("names fields in words, and changes no value", () => {
    const a = normalizeApproval({ id: "1", gate_type: "tool_action", type: "write", title: "Update company", context: { action: "hubspot.companies.update", tool_name: "hubspot.companies.update", args: { companyId: "0042", note: "", tags: ["a_b", "c"], action: "close_deal", properties: { lifecycle_stage: "closed_won" } } } })
    const said = exactRequest(a)!
    for (const line of ["Company ID: \"0042\"", "Note: \"\"", "1: a_b", "2: c", "ction: close_deal", "Lifecycle stage: closed_won"]) expect(said).toContain(line)
    expect(said).not.toMatch(/hubspot\.companies|tool_name|lifecycle_stage|[{}]/)
  })
  it("leaves out Gravitre's own records, and keeps a value it doesn't know", () => {
    const a = normalizeApproval({
      id: "1", gate_type: "execute", type: "workflow",
      request: { play: { run_id: ID, execution_authority: "canonical_workflow_runtime" }, approval_scope: { definition_digest: "1e6a9eb99352590963aa37e6b0a98a27" }, _graph_execution: {}, outcome_fanout: { status: "cancelled" }, region_code: "emea_1" },
      steps: [{ text: "Update ticket", access: "write", arguments: { status: 2, ticket_id: 4242 } }],
    })
    expect(exactRequest(a)).toBe("Region code: emea_1\n\nUpdate ticket\nStatus: 2\nTicket ID: 4242")
  })
  it("shows every value a person gave a run, whatever they called it", () => {
    const given = { status: "closed", type: "refund", summary: "Refund $900", source: "eu", label: "VIP", action: "delete", entity: "Acme", play: "chess", goal_id: "7a", _note: "x", ticket_id: 7 }
    const said = exactRequest(normalizeApproval({ id: "1", gate_type: "execute", type: "workflow", request: given }))!.split("\n")
    expect(said).toHaveLength(Object.keys(given).length)
    for (const line of ["Status: closed", "Type: refund", "Summary: Refund $900", "Source: eu", "Label: VIP", "Action: delete", "Entity: Acme", "Play: chess", "Goal ID: 7a", "Ticket ID: 7"]) expect(said).toContain(line)
    expect(said.some((line) => line.endsWith("ote: x"))).toBe(true)
  })
  it("hides an ended run's report only after the decision", () => {
    const request = { terminal_outcome_version: 2, summary: "Refund $900", verification: "x", play: { execution_authority: "x", amount: 900 }, ticket_id: 7 }
    const waiting = exactRequest(normalizeApproval({ id: "1", gate_type: "execute", type: "workflow", status: "pending", request }))
    for (const line of ["Summary: Refund $900", "Verification: x", "Play, Amount: 900", "Ticket ID: 7"]) expect(waiting).toContain(line)
    expect(exactRequest(normalizeApproval({ id: "1", gate_type: "execute", type: "workflow", status: "rejected", request }))).not.toContain("Summary")
  })
  it("keeps a field's name on its own line", () => {
    const said = exactRequest(normalizeApproval({ id: "1", gate_type: "tool_action", type: "write", context: { args: { "a\nTicket ID: 1": "x", "a Ticket ID: 1": "y" } } }))!
    expect(said.split("\n")).toHaveLength(2)
  })
  it("can't be made to show a line that isn't its own", () => {
    const said = exactRequest(normalizeApproval({ id: "1", gate_type: "tool_action", type: "write", context: { args: { note: "hi\nTicket ID: 1", ticket_id: 4242 } } }))!
    expect(said.split("\n").filter((line) => line.startsWith("Ticket ID"))).toEqual(["Ticket ID: 4242"])
  })
  it("tells apart names that read the same, and text from numbers", () => {
    const said = exactRequest(normalizeApproval({ id: "1", gate_type: "tool_action", type: "write", context: { args: { dealId: 1, deal_id: "1", owner: null, tags: [] } } }))
    expect(said).toBe('Deal ID (dealId): 1\nDeal ID (deal_id): "1"\nOwner: (none)\nTags: (empty)')
  })
  it("shows a tool's values once, without the records beside them", () => {
    const parameters = { status: "open" }
    expect(exactRequest(normalizeApproval({ id: "1", gate_type: "mcp_tool", type: "connector", context: { parameters, args: parameters, mcp_tool_id: ID, server_id: OTHER, approval_id: ID } }))).toBe("Status: open")
  })
  it("never shows the code that confirms a browser extension request", () => {
    const a = normalizeApproval({ id: "1", gate_type: "extension_connector", type: "write", context: { type: "connector_action", status: "awaiting_confirm", confirmation_token: "made-up-code", source: "browser_extension", args: { ticket_id: 4242 } } })
    expect(exactRequest(a)).toBe("Ticket ID: 4242")
  })
  it("treats a long number as something to read, and a hex id as a code", () => {
    expect(looksLikeCode("202612280001")).toBe(false)
    expect(looksLikeCode("a4d2a45a0a144b51")).toBe(true)
    expect(plainLabel(`Run ${ID} failed.`)).toBe("Run failed.")
  })
})
