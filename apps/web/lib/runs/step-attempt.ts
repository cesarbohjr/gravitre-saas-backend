/**
 * Interrupted step attempts in Core's run readback (run detail `steps[]` and observability `replay[]`).
 *
 * Core may add two optional fields to a step: `attemptDisposition` ("interrupted" or null) and
 * `supersededBy` (the id of the later attempt of the same step, or null). Core keeps the stored
 * `status` as "running" on an interrupted attempt, so without these fields the row looks active.
 *
 * Rules (directive 7659316621):
 * - A step is historical only when `attemptDisposition` is exactly "interrupted". Anything else,
 *   including a missing field (older payloads), leaves the step exactly as before.
 * - `supersededBy` says a later attempt replaced this one. It says nothing about that attempt's
 *   result, so the copy never implies a successful effect; the later attempt shows its own status.
 * - Core owns the serializer. The fields are branch-only today, so nothing here is announced as an
 *   available feature: it only changes how a payload that already carries them reads.
 */

export const INTERRUPTED_ATTEMPT_LABEL = "Interrupted attempt"

type MaybeAttempt = { attemptDisposition?: unknown; supersededBy?: unknown } | null | undefined

export function isInterruptedAttempt(raw: MaybeAttempt): boolean {
  return raw?.attemptDisposition === "interrupted"
}

/** The later attempt's step id, only for an interrupted attempt; null otherwise. */
export function supersededByOf(raw: MaybeAttempt): string | null {
  if (!isInterruptedAttempt(raw)) return null
  const id = raw?.supersededBy
  return typeof id === "string" && id.trim() ? id : null
}

/** What the person reads under an interrupted attempt. Never says the later attempt worked. */
export function interruptedAttemptNote(hasLaterAttempt: boolean): string {
  return hasLaterAttempt
    ? "This attempt stopped before it finished and isn't running. It's kept for the record. A later attempt of this step replaced it; check that attempt's own status for what happened."
    : "This attempt stopped before it finished and isn't running. It's kept for the record."
}
