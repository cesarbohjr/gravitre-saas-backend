import { describe, expect, it } from "vitest"
import { ALREADY_DECIDED, approvalReceipt } from "@/lib/approvals/approval-receipt"

describe("approvalReceipt", () => {
  it("reports only what Core returned", () => {
    expect(approvalReceipt({ status: "running" })).toEqual({ ok: true, description: "Approval submitted. The run is continuing." })
    expect(approvalReceipt({ run: { status: "queued" } })).toEqual({ ok: true, description: "Approval submitted. The run is continuing." })
    expect(approvalReceipt({ status: "awaiting_admin_approval" })).toEqual({ ok: true, description: "Recorded. Another approver is still needed." })
    expect(approvalReceipt({ success: true, message: "Approved and ran Create contact." })).toEqual({ ok: true, description: "Approved and ran Create contact." })
    expect(approvalReceipt({ status: "verification_inconclusive" })).toEqual({ ok: true, description: "Approval submitted. Run status: verification inconclusive." })
  })

  it("never claims progress when Core reported nothing", () => {
    for (const empty of [null, undefined, {}, "ok"]) {
      expect(approvalReceipt(empty)).toEqual({ ok: true, description: "Approval submitted." })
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
