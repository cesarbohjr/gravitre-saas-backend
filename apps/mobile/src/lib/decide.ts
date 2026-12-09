import type { Approval } from "@web/components/approvals/decision-queue/model"
import { DesktopSessionChangedError, type Api } from "@companion/api"
import { approvalFailure, approvalOutcomeUnknown, approvalReceipt, APPROVAL_UNCONFIRMED, type Receipt } from "@companion/receipt"
import { isUnconfirmed, markUnconfirmed } from "@companion/recovery"

export type Decision = "approve" | "reject"

export type DecideResult = Receipt & { held: boolean }

export const OFFLINE_DECISIONS = "You're offline. Approve and reject are off until this phone reconnects. Nothing is queued."
export const HELD = "Gravitre couldn't confirm your earlier decision on this. Check it in the list before deciding again."

/**
 * One tap, one request. There is no retry and nothing is queued offline: when the answer doesn't
 * come back, the request is held for this workspace until Core's own lists say what happened.
 */
export async function decide(args: {
  api: Pick<Api, "approve" | "reject">
  scope: string
  approval: Approval
  decision: Decision
  comment?: string
  online: boolean
  stillCurrent: () => boolean
}): Promise<DecideResult> {
  const { api, scope, approval, decision } = args
  const title = approval.title || "This request"
  if (isUnconfirmed(scope, approval.id)) return { tone: "error", text: HELD, held: true }
  if (!args.online) return { tone: "error", text: OFFLINE_DECISIONS, held: false }
  try {
    if (decision === "approve") {
      const result = await api.approve(approval.id, args.stillCurrent)
      return { ...approvalReceipt(title, result), held: false }
    }
    if (!args.stillCurrent()) throw new DesktopSessionChangedError()
    await api.reject(approval.id, args.comment ?? "")
    return { tone: "ok", text: `Rejected: ${title}`, held: false }
  } catch (err) {
    if (err instanceof DesktopSessionChangedError) {
      return { tone: "error", text: "Your workspace changed. Nothing was sent. Review the request again.", held: false }
    }
    if (approvalOutcomeUnknown(err)) {
      markUnconfirmed(scope, { id: approval.id, title })
      return { tone: "error", text: APPROVAL_UNCONFIRMED, held: true }
    }
    return { ...approvalFailure(err), held: false }
  }
}
