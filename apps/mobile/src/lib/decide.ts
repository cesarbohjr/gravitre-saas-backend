import type { Approval } from "@web/components/approvals/decision-queue/model"
import { DesktopSessionChangedError, type Api } from "@companion/api"
import { askedFor } from "@companion/decision"
import { approvalFailure, approvalOutcomeUnknown, approvalReceipt, APPROVAL_UNCONFIRMED, type Receipt } from "@companion/receipt"
import { isUnconfirmed, markUnconfirmed } from "@companion/recovery"
import type { ConfirmApprove } from "./approval-lock"

export type Decision = "approve" | "reject"

/** stay: nothing was sent and the request is still open (the unlock was refused), so keep it on screen. */
export type DecideResult = Receipt & { held: boolean; stay?: boolean }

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
  /** Face ID / screen lock before an approve (approval-lock.ts). Required, so no caller can skip it. */
  confirmApprove: ConfirmApprove
}): Promise<DecideResult> {
  const { api, scope, approval, decision } = args
  const title = askedFor(approval) || "This request"
  if (isUnconfirmed(scope, approval.id)) return { tone: "error", text: HELD, held: true }
  if (!args.online) return { tone: "error", text: OFFLINE_DECISIONS, held: false }
  if (decision === "approve") {
    // Asked only once the request could actually be sent; a refusal sends nothing.
    const gate = await args.confirmApprove(approval.context?.riskLevel ?? null, title)
    if (!gate.ok) return { tone: "error", text: gate.text, held: false, stay: true }
  }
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
