import { describe, expect, it } from "vitest"
import { approvalDecisionReceipt } from "@/components/approvals/decision-queue/decision-receipt"

describe("approval decision receipts", () => {
  it.each([
    [{ status: "cancelled", approval_status: "revoked" }, "Approval revoked", "warning"],
    [{ status: "cancelled", approval_status: "rejected" }, "Request rejected", "warning"],
    [{ status: "cancelled" }, "Run cancelled", "warning"],
    [{ status: "failed", approval_status: "approved" }, "Run failed", "error"],
    [{ status: "pending_approval" }, "Decision recorded", "info"],
    [{ status: "partial_success" }, "Run needs review", "warning"],
    [{ status: "partial_success", dispatch_state: "verified", verified: true, success: true }, "Run needs review", "warning"],
    [{ status: "completed" }, "Run finished", "info"],
    [{ status: "running" }, "Run in progress", "info"],
    [{ status: "verifying" }, "Verification in progress", "info"],
    [{ success: false, dispatch_state: "uncertain" }, "Outcome unconfirmed", "warning"],
    [{ success: false, dispatch_state: "reported_failure_unverified" }, "Provider reported a failure", "warning"],
    [{ success: true, dispatch_state: "reported_success_unverified", verified: false }, "Approval recorded", "info"],
    [{ success: true, status: "approved", provider_accepted: true, verified: false }, "Approval recorded", "info"],
    [{ success: true, dispatch_state: "verified", verified: true }, "Outcome verified", "success"],
    [{ success: true, dispatch_state: "verified", verified: false }, "Decision not confirmed", "warning"],
    [{ verified: true, status: "completed", message: "Provider says: completed successfully" }, "Run finished", "info"],
    [null, "Decision not confirmed", "warning"],
  ] as const)("projects %j as %s, not generic approval success", (response, title, tone) => {
    expect(approvalDecisionReceipt(response)).toMatchObject({ title, tone })
  })

  it.each([
    ["objective_revision_changed", "The Objective changed after this run was opened; its approvals no longer apply."],
    ["role_permissions_changed", "Workspace role permissions changed while approving; approve again to continue."],
    ["approvals_not_eligible", "Not enough approvals are from reviewers who are still eligible; the run stays pending."],
  ])("shows Core's hold reason %s when an approval is recorded but the run stays pending", (code, message) => {
    // Core 6d0351a: an Objective run's claim can refuse after the approval is recorded (HTTP 200).
    const receipt = approvalDecisionReceipt({
      status: "pending_approval", approval_status: "pending_approval", message: "Approval recorded",
      reason: { code, message },
    })
    expect(receipt).toMatchObject({ tone: "warning", title: "Approval recorded, run not started", description: message, keepSelected: true })
  })

  it("ignores a hold reason without Core's code and message", () => {
    expect(approvalDecisionReceipt({ status: "pending_approval", reason: "x" })).toMatchObject({ title: "Decision recorded", tone: "info" })
    expect(approvalDecisionReceipt({ status: "pending_approval", reason: { message: "no code" } })).toMatchObject({ title: "Decision recorded" })
  })

  it("does not present provider error text as an authoritative outcome", () => {
    const receipt = approvalDecisionReceipt({ success: false, message: "this should not become the receipt" })
    expect(receipt).toMatchObject({ keepSelected: true, tone: "warning" })
    expect(receipt.description).not.toContain("this should not")
  })
})

it("preserves a pending Core vote in a nested run without claiming success", () => {
  expect(approvalDecisionReceipt({ run: { status: "awaiting_admin_approval" } })).toMatchObject({
    tone: "info",
    title: "Decision recorded",
    keepSelected: true,
  })
  expect(approvalDecisionReceipt({ success: true })).toMatchObject({ tone: "warning" })
})
