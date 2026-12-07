import { ApiError } from "./api"

/** Core's wording when someone else got there first (409 and older 400 bodies). */
export const ALREADY_DECIDED = /already started|already resolved|already being decided|not pending approval|already approved|no longer pending/i

export type Receipt = { tone: "ok" | "error"; text: string }

/**
 * What to tell the person after Core answered an approval. Only Core's response counts:
 * nothing here says "approved" unless Core did not report a failure or a pending state.
 */
export function approvalReceipt(title: string, result: Record<string, unknown> | null | undefined): Receipt {
  if (result && result.success === false) {
    return { tone: "error", text: String(result.message || `${title} was not approved.`) }
  }
  const run = result && typeof result.run === "object" && result.run ? (result.run as Record<string, unknown>) : null
  const status = String(result?.status ?? run?.status ?? "")
  if (status === "pending_approval" || status === "awaiting_admin_approval") {
    return { tone: "ok", text: `Recorded for ${title}. Another approver is still needed.` }
  }
  return { tone: "ok", text: `Approved: ${title}` }
}

/** An approval call that threw. A decision someone else already made is not shown as a failure of yours, nor as a success. */
export function approvalFailure(err: unknown): Receipt {
  const text = err instanceof Error ? err.message : ""
  if (err instanceof ApiError && (err.status === 409 || ALREADY_DECIDED.test(text))) {
    return { tone: "ok", text: "Someone already decided this. Your decision was not applied." }
  }
  return { tone: "error", text: text || "That approval didn't go through" }
}
