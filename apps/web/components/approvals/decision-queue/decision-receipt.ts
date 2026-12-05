type DecisionReceipt = {
  tone: "success" | "info" | "warning" | "error"
  title: string
  description: string
  keepSelected?: boolean
}

/**
 * Approval consent and execution are separate. Core's approve route returns
 * different receipt shapes for workflows, connector actions, MCP and browser
 * extension requests. In particular, a resolved HTTP request (or even a
 * completed run) is not by itself independent provider verification.
 */
export function approvalDecisionReceipt(value: unknown): DecisionReceipt {
  const { approval_status, status, dispatch_state, success, verified } =
    value && typeof value === "object" ? (value as Record<string, unknown>) : {}

  if (approval_status === "revoked" || status === "revoked") {
    return { tone: "warning", title: "Approval revoked", description: "Check the run record before taking further action." }
  }
  if (approval_status === "rejected" || status === "rejected") {
    return { tone: "warning", title: "Request rejected", description: "The current decision is rejection, not approval." }
  }
  if (status === "cancelled") {
    return { tone: "warning", title: "Run cancelled", description: "Check the run record for its final state." }
  }
  if (dispatch_state === "uncertain" || status === "verification_inconclusive") {
    return { tone: "warning", title: "Outcome unconfirmed", description: "Review the current record before trying again.", keepSelected: true }
  }
  if (dispatch_state === "reported_failure_unverified") {
    return { tone: "warning", title: "Provider reported a failure", description: "The final outcome has not been independently verified.", keepSelected: true }
  }
  if (status === "failed") {
    return { tone: "error", title: "Run failed", description: "Review the run record for details.", keepSelected: true }
  }
  if (success === false) {
    return { tone: "warning", title: "Outcome not confirmed", description: "Review the current approval or run record.", keepSelected: true }
  }
  if (status === "pending_approval" || approval_status === "pending_approval") {
    return { tone: "info", title: "Decision recorded", description: "Another approval is still needed.", keepSelected: true }
  }
  if (status === "partial_success" || status === "flagged_for_review") {
    return { tone: "warning", title: "Run needs review", description: "Review the run record before treating the outcome as complete.", keepSelected: true }
  }
  if (dispatch_state === "verified" && verified === true && success === true) {
    return { tone: "success", title: "Outcome verified", description: "Core confirmed the result independently." }
  }
  if (dispatch_state === "reported_success_unverified") {
    return { tone: "info", title: "Approval recorded", description: "The provider reported success. Independent verification is pending." }
  }
  if (status === "running") {
    return { tone: "info", title: "Run in progress", description: "Check the run for its outcome." }
  }
  if (status === "verifying") {
    return { tone: "info", title: "Verification in progress", description: "Check the run for its outcome." }
  }
  if (status === "completed") {
    return { tone: "info", title: "Run finished", description: "Check the recorded outcome for verification." }
  }
  if (approval_status === "approved" || status === "approved") {
    return { tone: "info", title: "Approval recorded", description: "The decision does not confirm an execution outcome." }
  }
  return { tone: "warning", title: "Decision not confirmed", description: "Check the current approval record.", keepSelected: true }
}
