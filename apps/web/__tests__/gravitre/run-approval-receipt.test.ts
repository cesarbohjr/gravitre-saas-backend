import { describe, expect, it } from "vitest"
import { runApprovalReceipt } from "@/lib/runs/run-outcome-display"

describe("governed approval receipts", () => {
  it.each(["pending_approval", "awaiting_approval", "needs_approval"])(
    "does not claim execution started while Core reports %s",
    (status) => {
      expect(runApprovalReceipt("approved", status)).toBe("Approval submitted. This run still needs approval.")
      expect(runApprovalReceipt("batch", status)).toBe("Batch decisions submitted. This run still needs approval.")
    },
  )
  it("distinguishes actual execution, verification, and failure", () => {
    expect(runApprovalReceipt("approved", "running")).toBe("Approval submitted. This run is executing.")
    expect(runApprovalReceipt("approved", "verifying")).toBe("Approval submitted. Outcome verification is in progress.")
    expect(runApprovalReceipt("approved", "failed")).toBe("Approval submitted. Run status: failed.")
  })
  it("does not infer a completed outcome or a rejected run from a submission response", () => {
    expect(runApprovalReceipt("approved", "completed")).toBe("Approval submitted")
    expect(runApprovalReceipt("rejected", undefined)).toBe("Rejection submitted")
    expect(runApprovalReceipt("rejected", "cancelled")).toBe("Run rejected")
  })
})
