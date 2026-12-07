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

export type ApprovalReceipt =
  | { ok: true; title: "Approved" | "Approval recorded"; description: string }
  | { ok: false; message: string }

/** Core returns `{success, message}` for chat and MCP gates, a run (`status`) for workflow gates, or `{run}`. */
export function approvalReceipt(result: unknown): ApprovalReceipt {
  const body = result && typeof result === "object" ? (result as Record<string, unknown>) : {}
  if (body.success === false) {
    return { ok: false, message: typeof body.message === "string" && body.message ? body.message : "The approved action did not run." }
  }
  const nested = body.run && typeof body.run === "object" ? (body.run as Record<string, unknown>) : {}
  const status = String(body.status ?? nested.status ?? "").trim().toLowerCase()
  if (STILL_NEEDS_APPROVAL.has(status)) {
    return { ok: true, title: "Approval recorded", description: decisionReceipt("approved", status) }
  }
  if (!status && typeof body.message === "string" && body.message) return { ok: true, title: "Approved", description: body.message }
  return { ok: true, title: "Approved", description: decisionReceipt("approved", status) }
}
