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
    expect(exactRequest(a)).toContain('"stage": "closed_won"')
    expect(exactRequest(normalizeApproval({ id: "1" }))).toBeNull()
  })
  it("treats a long number as something to read, and a hex id as a code", () => {
    expect(looksLikeCode("202612280001")).toBe(false)
    expect(looksLikeCode("a4d2a45a0a144b51")).toBe(true)
    expect(plainLabel(`Run ${ID} failed.`)).toBe("Run failed.")
  })
})
