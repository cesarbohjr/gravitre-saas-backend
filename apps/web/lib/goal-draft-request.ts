
/**
 * Goal → workflow draft (`POST /api/workflows/from-goal`, Core CH-70 `44d857d55`).
 *
 * Core derives the draft's id from the request id, so a second POST with the same
 * `requestId` and the same body finishes the draft already saved instead of generating
 * another. A different body under the same id is refused (409). Without a request id
 * every click creates a new draft, so a lost answer followed by "try again" made two.
 *
 * Retries stay manual: nothing here resends on its own.
 */
export type GoalDraftAttempt = { key: string; requestId: string }

export type GoalDraftBody = Record<string, unknown>

function stableKey(body: GoalDraftBody): string {
  const sorted = Object.keys(body)
    .filter((k) => body[k] !== undefined)
    .sort()
    .map((k) => [k, body[k]])
  return JSON.stringify(sorted)
}

function newRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID()
  // RFC 4122 v4 from getRandomValues, for environments without randomUUID.
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("")
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

/** Same body as the last attempt → same request id; anything changed → a new one. */
export function goalDraftAttempt(previous: GoalDraftAttempt | null, body: GoalDraftBody): GoalDraftAttempt {
  const key = stableKey(body)
  if (previous && previous.key === key) return previous
  return { key, requestId: newRequestId() }
}

export type GoalDraftFailure = {
  message: string
  /** Keep the attempt so "Open builder" again finishes the same draft. */
  keepAttempt: boolean
}

function detailOf(payload: unknown): unknown {
  return payload && typeof payload === "object" ? (payload as { detail?: unknown }).detail : undefined
}

/** An HTTP answer from Core: `ApiRequestError` (status + payload) or the fetcher's `ApiError` (status). Read by shape, not class. */
function httpAnswer(error: unknown): { status: number; payload: unknown; message: string } | null {
  if (!(error instanceof Error)) return null
  const status = (error as { status?: unknown }).status
  if (typeof status !== "number") return null
  return { status, payload: (error as { payload?: unknown }).payload, message: error.message }
}

export function describeGoalDraftFailure(raw: unknown): GoalDraftFailure {
  const error = httpAnswer(raw)
  // 408 is the client's own timeout (RequestTimeoutError): no answer from Core, not a refusal.
  if (error && error.status !== 408) {
    const detail = detailOf(error.payload)
    if (
      error.status === 503 &&
      detail && typeof detail === "object" &&
      (detail as { code?: unknown }).code === "goal_draft_completion_pending"
    ) {
      return {
        message:
          "The workflow draft was saved but isn't finished yet. Select Open builder again to finish it. No second draft is created.",
        keepAttempt: true,
      }
    }
    if (error.status === 409) {
      return {
        message:
          "This proposal changed since the last attempt. Select Open builder again to create a draft for it.",
        keepAttempt: false,
      }
    }
    if (error.status >= 500) {
      return {
        message:
          "The server didn't confirm the workflow draft. Select Open builder again: it finishes the same draft rather than creating another. The saved goal and plan remain.",
        keepAttempt: true,
      }
    }
    return { message: error.message || "Could not create a workflow from this proposal. The saved goal and plan remain.", keepAttempt: true }
  }
  // A timeout, a network TypeError or an AbortError: Core may have saved the draft. Any other Error is the
  // caller's own (for example, a 2xx without a workflow id): keep its wording.
  const noAnswer =
    error?.status === 408 ||
    raw instanceof TypeError ||
    (raw instanceof Error && raw.name === "AbortError") ||
    !(raw instanceof Error)
  if (!noAnswer) return { message: (raw as Error).message, keepAttempt: true }
  // No answer at all: the draft may exist.
  return {
    message:
      "No answer from the server. Select Open builder again: it finishes the same draft rather than creating another. The saved goal and plan remain.",
    keepAttempt: true,
  }
}
