import { describe, expect, it } from "vitest"
import { normalizeApproval } from "@web/components/approvals/decision-queue/model"
import { approvalDetail } from "../lib/approval-detail"

const now = Date.parse("2026-12-08T12:00:00Z")

describe("approval detail on the phone uses the web wording", () => {
  it("workflow run: who asked, workflow link, approvals needed and when it is due", () => {
    const a = normalizeApproval({
      id: "w1", title: "Run renewal workflow", status: "pending", type: "workflow", gate_type: "execute",
      environment: "production", required_approvals: 2, approvals_received: 1,
      requested_at: "2026-12-08T11:00:00Z", sla_deadline: "2026-12-08T14:00:00Z",
      context: { workflow_name: "Renewals", workflow_id: "wf-1" },
    })
    const d = approvalDetail(a, "production", now)
    expect(d.asked).toBe("Gravitre asked 1 hour ago")
    expect(d.canApprove).toBe(true)
    expect(d.rows).toContainEqual({ term: "Workflow", value: "Renewals", href: "/workflows/wf-1" })
    expect(d.rows).toContainEqual({ term: "Approvals needed", value: "2 (1 received)" })
    expect(d.waiting).toBe("Waiting for a decision · 1 of 2 approvals")
    expect(d.due?.text).toMatch(/^Due in/)
    expect(d.environmentMismatch).toBeNull()
  })

  it("leads with the one change, and says who must decide when this person can't approve", () => {
    const a = normalizeApproval({
      id: "w2", title: "SLA Rescue", status: "pending", type: "workflow", gate_type: "execute", viewer_can_approve: false,
      requested_by_name: "Maya Torres",
      context: { workflow_name: "SLA Rescue" },
      steps: [{ text: "Read the ticket", access: "read" }, { text: "Set the ticket status", access: "write", app: "freshservice", action: "freshservice.tickets.update_status", arguments: { ticket_id: 4242, status: 3 } }],
    })
    const d = approvalDetail(a, "production", now)
    expect(d.heading).toBe("Set Freshservice ticket 4242 to Pending")
    expect(d.rows.some((r) => r.value === d.heading)).toBe(false)
    expect(d.rows).toContainEqual({ term: "Other steps", value: "1 step that only reads" })
    expect(d.canApprove).toBe(false)
    expect(d.lock).toMatch(/approve/i)
    expect(d.lock).not.toMatch(/^Approving/)
  })

  it("an empty environment from Core is not treated as a mismatch", () => {
    expect(approvalDetail(normalizeApproval({ id: "x", status: "pending" }), "production", now).environmentMismatch).toBeNull()
  })

  it("a different environment is a mismatch, with both named", () => {
    const d = approvalDetail(normalizeApproval({ id: "x", status: "pending", environment: "Staging" }), "production", now)
    expect(d.environmentMismatch).toMatch(/for Staging, and this phone is signed in to Production/)
  })
})
