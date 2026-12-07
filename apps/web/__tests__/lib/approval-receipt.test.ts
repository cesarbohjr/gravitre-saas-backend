import { describe, expect, it } from "vitest"
import { ALREADY_DECIDED, approvalReceipt, decisionReceipt } from "@/lib/approvals/approval-receipt"

describe("decisionReceipt (shared with the run page as runApprovalReceipt)", () => {
  it("never reads a recorded decision as final approval", () => {
    for (const status of ["pending_approval", "awaiting_approval", "needs_approval", "awaiting_admin_approval"]) {
      expect(decisionReceipt("approved", status)).toBe("Approval submitted. This run still needs approval.")
      expect(decisionReceipt("batch", status)).toBe("Batch decisions submitted. This run still needs approval.")
    }
  })

  it("names the run state Core reported, and claims nothing when it reported none", () => {
    expect(decisionReceipt("approved", "running")).toBe("Approval submitted. This run is executing.")
    expect(decisionReceipt("approved", "verifying")).toBe("Approval submitted. Outcome verification is in progress.")
    expect(decisionReceipt("approved", "failed")).toBe("Approval submitted. Run status: failed.")
    expect(decisionReceipt("approved", "completed")).toBe("Approval submitted")
    expect(decisionReceipt("rejected", undefined)).toBe("Rejection submitted")
    expect(decisionReceipt("rejected", "cancelled")).toBe("Run rejected")
  })
})

describe("approvalReceipt", () => {
  it("reports only what Core returned", () => {
    expect(approvalReceipt({ status: "running" })).toEqual({ ok: true, title: "Approved", description: "Approval submitted. This run is executing." })
    expect(approvalReceipt({ run: { status: "queued" } })).toEqual({ ok: true, title: "Approved", description: "Approval submitted. This run is queued." })
    expect(approvalReceipt({ success: true, message: "Approved and ran Create contact." })).toEqual({ ok: true, title: "Approved", description: "Approved and ran Create contact." })
  })

  it("a vote that still needs another approver is recorded, not approved", () => {
    expect(approvalReceipt({ status: "awaiting_admin_approval" })).toEqual({ ok: true, title: "Approval recorded", description: "Approval submitted. This run still needs approval." })
    expect(approvalReceipt({ run: { status: "pending_approval" }, message: "ok" })).toMatchObject({ title: "Approval recorded" })
  })

  it("never claims progress when Core reported nothing", () => {
    for (const empty of [null, undefined, {}, "ok"]) {
      expect(approvalReceipt(empty)).toEqual({ ok: true, title: "Approved", description: "Approval submitted" })
    }
  })

  it("surfaces a failed execution as a failure", () => {
    expect(approvalReceipt({ success: false, message: "HubSpot rejected the write" })).toEqual({ ok: false, message: "HubSpot rejected the write" })
    expect(approvalReceipt({ success: false })).toEqual({ ok: false, message: "The approved action did not run." })
  })

  it("recognises every Core already-decided response", () => {
    for (const detail of ["Approval already resolved", "Approval already being decided", "Run is not pending approval", "no longer pending"]) {
      expect(ALREADY_DECIDED.test(detail)).toBe(true)
    }
    expect(ALREADY_DECIDED.test("Permission denied")).toBe(false)
  })
})
