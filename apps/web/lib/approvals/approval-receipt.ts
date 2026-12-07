/**
 * Copy for the result of an approval decision, from what Core returned only.
 * Shared by the Approvals queue and Trust & Safety so both say the same thing.
 * (The run page uses `runApprovalReceipt` for run-scoped batch gates.)
 */

/** Core 409s and stale-state messages meaning someone else decided first. */
export const ALREADY_DECIDED =
  /already started|already resolved|already being decided|not pending approval|already approved|no longer pending/i

export const ALREADY_DECIDED_NOTICE = {
  title: "Someone already decided this",
  description: "Your decision was not applied. The queue now shows the current state.",
} as const

export type ApprovalReceipt = { ok: true; description: string } | { ok: false; message: string }

/** Core returns `{success, message}` for chat and MCP gates, a run (`status`) for workflow gates, or `{run}`. */
export function approvalReceipt(result: unknown): ApprovalReceipt {
  const body = result && typeof result === "object" ? (result as Record<string, unknown>) : {}
  if (body.success === false) {
    return { ok: false, message: typeof body.message === "string" && body.message ? body.message : "The approved action did not run." }
  }
  const nested = body.run && typeof body.run === "object" ? (body.run as Record<string, unknown>) : {}
  const status = String(body.status ?? nested.status ?? "").toLowerCase()
  if (status === "pending_approval" || status === "awaiting_admin_approval") {
    return { ok: true, description: "Recorded. Another approver is still needed." }
  }
  if (typeof body.message === "string" && body.message) return { ok: true, description: body.message }
  if (status === "running" || status === "queued") return { ok: true, description: "Approval submitted. The run is continuing." }
  if (status) return { ok: true, description: `Approval submitted. Run status: ${status.replace(/_/g, " ")}.` }
  return { ok: true, description: "Approval submitted." }
}
