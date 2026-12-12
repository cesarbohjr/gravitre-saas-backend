/**
 * The one source of copy for the result of an approval decision, built only from what Core
 * returned. Used by the Approvals queue, Trust & Safety and (as `runApprovalReceipt`) the run
 * page, so a decision reads the same everywhere. A recorded decision is not necessarily final
 * approval, and never a completed execution or a verified outcome.
 */

/** Core 409s and stale-state messages meaning someone else decided first. */
export const ALREADY_DECIDED =
  /already started|already resolved|already being decided|not pending approval|already approved|no longer pending/i

export const ALREADY_DECIDED_NOTICE = {
  title: "Someone already decided this",
  description: "Your decision was not applied. The queue now shows the current state.",
} as const

export type Decision = "approved" | "rejected" | "batch"

const STILL_NEEDS_APPROVAL = new Set(["pending_approval", "awaiting_approval", "needs_approval", "awaiting_admin_approval"])

/** What a decision did, given the run status Core reported (if any). */
export function decisionReceipt(decision: Decision, reportedStatus?: string | null): string {
  const status = reportedStatus?.trim().toLowerCase()
  if (decision === "rejected") {
    return status === "cancelled" || status === "rejected" ? "Run rejected" : "Rejection submitted"
  }
  const prefix = decision === "batch" ? "Batch decisions submitted" : "Approval submitted"
  if (status && STILL_NEEDS_APPROVAL.has(status)) return `${prefix}. This run still needs approval.`
  switch (status) {
    case "queued":
      return `${prefix}. This run is queued.`
    case "running":
      return `${prefix}. This run is executing.`
    case "verifying":
      return `${prefix}. Outcome verification is in progress.`
    case "cancelled":
    case "rejected":
    case "failed":
      return `${prefix}. Run status: ${status}.`
    default:
      return prefix
  }
}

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
  const body = value && typeof value === "object" ? (value as Record<string, unknown>) : {}
  const nested = body.run && typeof body.run === "object" ? (body.run as Record<string, unknown>) : {}
  const normalize = (status: unknown) => typeof status === "string" ? status.trim().toLowerCase() : ""
  const status = normalize(body.status ?? nested.status)
  const approval_status = normalize(body.approval_status)
  const { dispatch_state, success, verified } = body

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
  if (STILL_NEEDS_APPROVAL.has(status) || STILL_NEEDS_APPROVAL.has(approval_status)) {
    // Core recorded the approval but its claim kept the run pending (e.g. the Objective changed, or a
    // reviewer lost eligibility). Show Core's own reason rather than a generic "still needs approval".
    const hold = holdReason(body.reason)
    if (hold) return { tone: "warning", title: "Approval recorded, run not started", description: hold, keepSelected: true }
    return { tone: "info", title: "Decision recorded", description: decisionReceipt("approved", "pending_approval"), keepSelected: true }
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

/**
 * What approving an agent assignment did, from the job Core returned. Core's job status says
 * whether the work continues; it never says the result is verified.
 */
export function assignmentDecisionReceipt(job: unknown): DecisionReceipt {
  const raw = job && typeof job === "object" ? (job as Record<string, unknown>).status : undefined
  const status = typeof raw === "string" ? raw.trim().toLowerCase() : ""
  switch (status) {
    case "queued":
    case "running":
      return { tone: "info", title: "Approval recorded", description: "The assignment is continuing. Check it for its result." }
    case "completed":
      return { tone: "info", title: "Assignment finished", description: "Check the assignment for its result." }
    case "paused":
      return { tone: "info", title: "Decision recorded", description: "The assignment is paused. Check it for what it needs next.", keepSelected: true }
    case "cancelled":
      return { tone: "warning", title: "Assignment cancelled", description: "Check the assignment for its final state." }
    case "failed":
      return { tone: "error", title: "Assignment failed", description: "Check the assignment for details.", keepSelected: true }
    default:
      return { tone: "warning", title: "Decision not confirmed", description: "Check the assignment's current state.", keepSelected: true }
  }
}

/** Core's claim-hold detail: `{ code, message }`, both non-empty strings. Anything else is ignored. */
function holdReason(value: unknown): string | null {
  if (!value || typeof value !== "object") return null
  const { code, message } = value as Record<string, unknown>
  if (typeof code !== "string" || !code.trim() || typeof message !== "string" || !message.trim()) return null
  return message.trim()
}
