import type { AgentJob } from "@/hooks/use-async-job"

/**
 * A push writes outside Gravitre, and Core has no assignment-level guarantee that a second push
 * returns the first one's result. So a push the Front couldn't confirm stays held across reloads,
 * tabs and sign-ins until Core's own record of the job settles it:
 *
 * - Core recorded `push_status: "outcome_uncertain"`: held, whatever this browser remembers.
 * - This browser holds a push and Core has since recorded a delivery (`pushed_at` differs from the
 *   value Core had when the push was sent): reconciled, so the hold is released.
 * - Otherwise a remembered hold stays. Nothing expires it, and the Front never releases it itself.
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

export type PushHoldState = "core_uncertain" | "held" | "reconciled" | "none"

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
  if (!stored) return "none"
  if (record.pushedAt && record.pushedAt !== stored.baselinePushedAt) return "reconciled"
  return "held"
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

/** Remembers an unconfirmed push. Returns false when the browser couldn't store it. */
export function writePushHold(identityKey: string, jobId: string, baselinePushedAt: string | null): boolean {
  try {
    const all = readAll(identityKey)
    all[jobId] = { baselinePushedAt, heldAt: new Date().toISOString() }
    window.localStorage.setItem(storageKey(identityKey), JSON.stringify(all))
    return true
  } catch {
    return false
  }
}

/** Only called once Core's record shows a delivery after the held push. */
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
