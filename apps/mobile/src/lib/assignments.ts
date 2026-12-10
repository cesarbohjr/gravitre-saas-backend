import { DesktopSessionChangedError, type Api } from "@companion/api"
import type { Assignment } from "@companion/model"
import { approvalFailure, approvalOutcomeUnknown, errorText, type Receipt } from "@companion/receipt"
import { isUnconfirmed, markUnconfirmed } from "@companion/recovery"
import { OFFLINE_DECISIONS } from "./decide"
import type { ConfirmApprove } from "./approval-lock"

export type AssignmentAction = "approve" | "reject" | "pause"

export type AssignmentResult = Receipt & { held: boolean }

export const ASSIGNMENT_HELD =
  "Gravitre couldn't confirm your earlier decision on this assignment. Check it before deciding again."
export const ASSIGNMENT_UNCONFIRMED =
  "Gravitre couldn't confirm this decision. Core's assignment list will show what happened; check it before deciding again."
export const WORKSPACE_CHANGED = "Your workspace changed. Nothing was sent. Review the assignment again."
export const ROLE_CANT_APPROVE = "Your role can't approve changes. An admin can."

/** Approve and reject are offered only for an assignment Core shows as waiting for a person. */
export function canDecide(a: Pick<Assignment, "status">): boolean {
  return a.status === "waiting"
}

/** Pause is offered only while Core shows the assignment running. */
export function canPause(a: Pick<Assignment, "status">): boolean {
  return a.status === "running"
}

/**
 * One tap, one request, the same rules as approvals and as the desktop companion:
 * - offline, nothing is sent and nothing is queued;
 * - a decision already held for this workspace is never sent again;
 * - the workspace is checked immediately before sending;
 * - no answer (lost connection, timeout, 5xx) holds an approve/reject until Core's list settles it;
 * - a pause with no answer is not held (pausing twice is harmless) but is never called done;
 * - Core's refusal is shown as Core wrote it.
 */
export async function actOnAssignment(args: {
  api: Pick<Api, "approveJob" | "rejectJob" | "pauseJob">
  jobScope: string
  assignment: Pick<Assignment, "id" | "title" | "status">
  action: AssignmentAction
  reason?: string
  online: boolean
  stillCurrent: () => boolean
  /** Face ID / screen lock before an approve. Gravitre sends no risk for assignments, so it counts as unknown. */
  confirmApprove: ConfirmApprove
}): Promise<AssignmentResult> {
  const { api, jobScope, assignment, action } = args
  const title = assignment.title || "This assignment"
  if (action !== "pause" && isUnconfirmed(jobScope, assignment.id)) return { tone: "error", text: ASSIGNMENT_HELD, held: true }
  if (action === "pause" ? !canPause(assignment) : !canDecide(assignment)) {
    return { tone: "error", text: `${title} isn't ${action === "pause" ? "running" : "waiting for a decision"} any more. Nothing was sent.`, held: false }
  }
  if (!args.online) return { tone: "error", text: OFFLINE_DECISIONS, held: false }
  if (!args.stillCurrent()) return { tone: "error", text: WORKSPACE_CHANGED, held: false }
  if (action === "approve") {
    const gate = await args.confirmApprove(null, title)
    if (!gate.ok) return { tone: "error", text: gate.text, held: false }
    // The unlock prompt takes time: the workspace may have changed under it.
    if (!args.stillCurrent()) return { tone: "error", text: WORKSPACE_CHANGED, held: false }
  }
  try {
    if (action === "approve") {
      await api.approveJob(assignment.id)
      return { tone: "ok", text: `Approved: ${title}`, held: false }
    }
    if (action === "reject") {
      await api.rejectJob(assignment.id, (args.reason ?? "").trim().slice(0, 500))
      return { tone: "ok", text: `Rejected: ${title}`, held: false }
    }
    await api.pauseJob(assignment.id)
    return { tone: "ok", text: `Pause requested: ${title}`, held: false }
  } catch (err) {
    if (err instanceof DesktopSessionChangedError) return { tone: "error", text: WORKSPACE_CHANGED, held: false }
    if (approvalOutcomeUnknown(err)) {
      if (action === "pause") {
        return { tone: "error", text: `Gravitre couldn't confirm the pause for ${title}. Check this assignment before asking again.`, held: false }
      }
      markUnconfirmed(jobScope, { id: assignment.id, title })
      return { tone: "error", text: ASSIGNMENT_UNCONFIRMED, held: true }
    }
    if (action === "pause") return { tone: "error", text: errorText(err, "That pause didn't go through"), held: false }
    return { ...approvalFailure(err, action === "approve" ? "That approval didn't go through" : "That rejection didn't go through"), held: false }
  }
}
