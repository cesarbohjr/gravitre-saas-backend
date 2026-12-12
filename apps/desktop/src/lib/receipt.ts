import { ApiError, SignedOutError } from "./api"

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
    // Core recorded the approval but kept the run pending for a reason of its own (the Objective
    // changed, a reviewer lost eligibility): say that, not "another approver is still needed".
    const hold = holdReason(result?.reason)
    if (hold) return { tone: "error", text: `Recorded for ${title}, but it didn't start. ${hold}` }
    return { tone: "ok", text: `Recorded for ${title}. Another approver is still needed.` }
  }
  return { tone: "ok", text: `Approved: ${title}` }
}

/** Core's claim-hold detail: `{ code, message }`, both non-empty strings. Anything else is ignored. */
function holdReason(value: unknown): string | null {
  if (!value || typeof value !== "object") return null
  const { code, message } = value as Record<string, unknown>
  if (typeof code !== "string" || !code.trim() || typeof message !== "string" || !message.trim()) return null
  return message.trim()
}

/** fetch rejects with a TypeError when no HTTP answer came back at all (offline, DNS, TLS, dropped connection). */
export function isNetworkError(err: unknown): boolean {
  return err instanceof TypeError
}

/** Shown instead of the engine's "Failed to fetch" / "Load failed". The app polls and reloads when the connection returns. */
export const CANT_REACH = "Can't reach Gravitre right now. Check your connection. Gravitre tries again on its own."

/**
 * The request may have reached Core and been applied, but no answer came back: a dropped connection,
 * a timeout or a server error. Neither "approved" nor "not approved" is true yet.
 */
export function approvalOutcomeUnknown(err: unknown): boolean {
  return isNetworkError(err) || (err instanceof ApiError && !(err instanceof SignedOutError) && (err.status >= 500 || err.status === 408))
}

export const APPROVAL_UNCONFIRMED = "Gravitre couldn't confirm this decision. Check Approvals before deciding again."

/** An approval call that threw. A decision someone else already made is not shown as a failure of yours, nor as a success. */
export function approvalFailure(err: unknown, fallback = "That approval didn't go through"): Receipt {
  const text = err instanceof Error ? err.message : ""
  if (err instanceof ApiError && (err.status === 409 || ALREADY_DECIDED.test(text))) {
    return { tone: "ok", text: "Someone already decided this. Your decision was not applied." }
  }
  if (approvalOutcomeUnknown(err)) return { tone: "error", text: APPROVAL_UNCONFIRMED }
  return { tone: "error", text: text || fallback }
}

/** Plain-language text for a failed load or action: never the engine's raw "Failed to fetch". */
export function errorText(err: unknown, fallback: string): string {
  if (isNetworkError(err)) return CANT_REACH
  return err instanceof Error && err.message ? err.message : fallback
}
