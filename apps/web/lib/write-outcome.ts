import { ApiError, RateLimitError, RequestTimeoutError, WorkspaceChangedError } from "@/lib/fetcher"

/**
 * What the Front actually knows after a write did not return a success. Core stays the authority:
 * only an answer from Core counts as a refusal, and anything short of an answer is "uncertain".
 *
 * - `not_sent`: stopped in the browser before transmission. Nothing reached Core.
 * - `refused`: Core answered with a refusal (most 4xx). Core did not accept the request.
 * - `existing`: Core answered that a matching request already exists (409). Inspect that one.
 * - `uncertain`: timeout, lost connection, a 5xx, or an answer withheld after a workspace switch.
 *   The request may have been carried out. Never retry it automatically.
 */
export type WriteFailureKind = "not_sent" | "refused" | "existing" | "uncertain"

export type WriteFailure = {
  kind: WriteFailureKind
  /** HTTP status Core answered with, when it answered. */
  status?: number
  /** Core's own reason, when it gave one. */
  detail?: string
}

const UNCERTAIN_STATUSES = new Set([408, 425, 499])

export function classifyWriteFailure(error: unknown): WriteFailure {
  if (error instanceof WorkspaceChangedError) return error.sent ? { kind: "uncertain" } : { kind: "not_sent" }
  if (error instanceof RequestTimeoutError) return { kind: "uncertain", status: 408 }
  if (error instanceof RateLimitError) return { kind: "refused", status: 429, detail: error.message }
  const status = statusOf(error)
  if (status !== null) {
    const detail = error instanceof Error && error.message ? error.message : undefined
    if (status === 409) return { kind: "existing", status, detail }
    if (status >= 500 || UNCERTAIN_STATUSES.has(status)) return { kind: "uncertain", status, detail }
    if (status >= 400) return { kind: "refused", status, detail }
    return { kind: "uncertain", status, detail }
  }
  // A network failure, an abort, or an error without a status: Core's answer is unknown.
  return { kind: "uncertain" }
}

/** Sentence-case wording for a failed attempt to start a governed play. */
export function playStartFailureMessage(failure: WriteFailure): string {
  switch (failure.kind) {
    case "not_sent":
      return "Nothing was sent, because your workspace or environment changed. Reopen this in the workspace it belongs to."
    case "refused":
      return `Gravitre refused this request, so no play was started.${failure.detail ? ` Reason: ${trimStop(failure.detail)}.` : ""}`
    case "existing":
      return "A play request for this recommendation already exists. Check its status below instead of sending another."
    case "uncertain":
      return "We couldn't confirm whether the play started. Don't send it again: check its status below or in Plays first."
  }
}

const STATUS_ERROR_NAMES = new Set(["ApiRequestError", "MspRequestError", "SettingsRequestError", "AgentPermissionError"])

/** HTTP status carried by `ApiError` (fetcher), `ApiRequestError` (api client), `MspRequestError` (MSP program) or `SettingsRequestError` (settings helpers). */
function statusOf(error: unknown): number | null {
  if (error instanceof ApiError) return error.status
  if (error instanceof Error && STATUS_ERROR_NAMES.has(error.name)) {
    const status = (error as Error & { status?: unknown }).status
    return typeof status === "number" ? status : null
  }
  return null
}

/**
 * Wording for a failed save of a setting. Only a refusal from Core says nothing changed; an unknown
 * result tells the person to reload and look before trying again.
 */
export function saveFailureMessage(error: unknown, refusedFallback: string): { message: string; uncertain: boolean } {
  const failure = classifyWriteFailure(error)
  switch (failure.kind) {
    case "not_sent":
      return { message: "Nothing was sent, because your workspace or environment changed.", uncertain: false }
    case "refused":
      return { message: `${trimStop(failure.detail || refusedFallback)}. Nothing was changed.`, uncertain: false }
    case "existing":
      return { message: `${trimStop(failure.detail || "This changed since you opened it")}. Reload and review it again.`, uncertain: true }
    case "uncertain":
      return { message: "We couldn't confirm whether this was saved. Reload to see the current setting before trying again.", uncertain: true }
  }
}

function trimStop(text: string): string {
  return text.trim().replace(/[.\s]+$/, "")
}
