import type { AgentJob } from "@/hooks/use-async-job"

/**
 * A push writes outside Gravitre, and Core has no assignment-level guarantee that a second push
 * returns the first one's result. So a push the Front couldn't confirm stays held across reloads,
 * tabs and sign-ins:
 *
 * - Core recorded `push_status: "outcome_uncertain"`: held, whatever this browser remembers.
 * - This browser holds a push: held. Core's job record carries no identifier for a push attempt,
 *   so a later `pushed_at` can't be tied to the push this browser sent. A newer delivery time is
 *   shown as what Core recorded, never taken as the outcome of this attempt.
 * - The hold is cleared only by Core's own answer to the push request itself (a confirmed push or
 *   a refusal). Nothing expires it, and the Front never releases it on its own reading of the
 *   record. Durable reconciliation of an unanswered push is Core's to provide.
 *
 * Holds are kept per signed-in user and workspace (the approval identity key), per assignment.
 */
export type CorePushRecord = {
  status: string | null
  pushedAt: string | null
  attemptedAt: string | null
  destination: string | null
}

export type StoredPushHold = { baselinePushedAt: string | null; heldAt: string }

export type PushHoldState = "core_uncertain" | "held" | "none"

const STORAGE_PREFIX = "gravitre:assignment-push-holds:v1:"

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null
}

export function corePushRecord(job: AgentJob | null | undefined): CorePushRecord {
  const result = (job?.result ?? null) as Record<string, unknown> | null
  return {
    status: text(result?.push_status),
    pushedAt: text(result?.pushed_at),
    attemptedAt: text(result?.push_attempted_at),
    destination: text(result?.push_destination) ?? text(result?.destination),
  }
}

export function pushHoldState(record: CorePushRecord, stored: StoredPushHold | null): PushHoldState {
  if (record.status === "outcome_uncertain") return "core_uncertain"
  return stored ? "held" : "none"
}

/**
 * Core's delivery time, when it is a readable instant later than the one Core had when the held
 * push was sent. For display only: it does not say this push was the one delivered.
 */
export function laterDeliveryRecorded(record: CorePushRecord, stored: StoredPushHold | null): string | null {
  return stored && deliveredAfter(record.pushedAt, stored.baselinePushedAt) ? record.pushedAt : null
}

/** True only when `pushedAt` is a readable instant strictly after `baseline` (or no baseline). */
function deliveredAfter(pushedAt: string | null, baseline: string | null): boolean {
  const after = instant(pushedAt)
  if (after === null) return false
  if (baseline === null) return true
  const before = instant(baseline)
  return before !== null && after > before
}

function instant(value: string | null): number | null {
  if (!value) return null
  const ms = Date.parse(value)
  return Number.isFinite(ms) ? ms : null
}

function storageKey(identityKey: string): string {
  return `${STORAGE_PREFIX}${identityKey}`
}

function readAll(identityKey: string): Record<string, StoredPushHold> {
  try {
    const raw = window.localStorage.getItem(storageKey(identityKey))
    const parsed: unknown = raw ? JSON.parse(raw) : null
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? (parsed as Record<string, StoredPushHold>) : {}
  } catch {
    return {}
  }
}

export function readPushHold(identityKey: string, jobId: string): StoredPushHold | null {
  const hold = readAll(identityKey)[jobId]
  return hold && typeof hold === "object" && typeof hold.heldAt === "string" ? hold : null
}

/**
 * Remembers a push before it is sent. Returns true only when the hold reads back as written, so a
 * denied, full or silently failing store returns false and the caller must not send the push.
 */
export function writePushHold(identityKey: string, jobId: string, baselinePushedAt: string | null): boolean {
  try {
    const all = readAll(identityKey)
    const hold: StoredPushHold = { baselinePushedAt, heldAt: new Date().toISOString() }
    all[jobId] = hold
    window.localStorage.setItem(storageKey(identityKey), JSON.stringify(all))
    const saved = readPushHold(identityKey, jobId)
    return saved !== null && saved.heldAt === hold.heldAt && saved.baselinePushedAt === baselinePushedAt
  } catch {
    return false
  }
}

export const PUSH_SAFEGUARD_NOT_SAVED = "Nothing was sent. This browser couldn't save the delivery safeguard."
export const PUSH_WORKSPACE_CHANGED = "Nothing was sent, because your workspace or environment changed."

/** Only called on Core's own answer to the push request: a confirmed push or a refusal. */
export function clearPushHold(identityKey: string, jobId: string): void {
  try {
    const all = readAll(identityKey)
    if (!(jobId in all)) return
    delete all[jobId]
    if (Object.keys(all).length) window.localStorage.setItem(storageKey(identityKey), JSON.stringify(all))
    else window.localStorage.removeItem(storageKey(identityKey))
  } catch {
    // Leaving the entry in place keeps the push held, which is the safe side.
  }
}
