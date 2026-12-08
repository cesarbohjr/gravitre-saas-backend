/**
 * Starting a Play creates workflow runs in Core. When the Front can't confirm a start (a timeout,
 * a conflict, a service failure, an unreadable receipt), a second start could create a second set
 * of runs. So the start is remembered before it is sent, per signed-in user and workspace (the
 * approval identity key), per Play installation, and survives reloads and tabs.
 *
 * - Written before the start is sent; if it can't be saved and read back, nothing is sent.
 * - Cleared only when Core answers with a confirmed run or a definite refusal.
 * - Otherwise it stays until the person says they checked activity. The Front never clears it
 *   on its own and never retries the start.
 */
export type StoredPlayStartHold = { playKey: string; installationId: string; heldAt: string }

const PREFIX = "gravitre:play-start-holds:v1:"
const storageKey = (identityKey: string) => `${PREFIX}${identityKey}`
const holdId = (playKey: string, installationId: string) => `${playKey}\u0000${installationId}`

function readAll(identityKey: string): Record<string, StoredPlayStartHold> {
  try {
    const raw = window.localStorage.getItem(storageKey(identityKey))
    const parsed: unknown = raw ? JSON.parse(raw) : null
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as Record<string, StoredPlayStartHold> : {}
  } catch {
    return {}
  }
}

export function readPlayStartHold(identityKey: string, playKey: string, installationId: string): StoredPlayStartHold | null {
  const hold = readAll(identityKey)[holdId(playKey, installationId)]
  return hold && typeof hold === "object" && typeof hold.heldAt === "string" ? hold : null
}

/** Returns true only when the hold reads back as written. */
export function writePlayStartHold(identityKey: string, playKey: string, installationId: string): boolean {
  try {
    const all = readAll(identityKey)
    const hold: StoredPlayStartHold = { playKey, installationId, heldAt: new Date().toISOString() }
    all[holdId(playKey, installationId)] = hold
    window.localStorage.setItem(storageKey(identityKey), JSON.stringify(all))
    return readPlayStartHold(identityKey, playKey, installationId)?.heldAt === hold.heldAt
  } catch {
    return false
  }
}

export function clearPlayStartHold(identityKey: string, playKey: string, installationId: string): void {
  try {
    const all = readAll(identityKey)
    const id = holdId(playKey, installationId)
    if (!(id in all)) return
    delete all[id]
    if (Object.keys(all).length) window.localStorage.setItem(storageKey(identityKey), JSON.stringify(all))
    else window.localStorage.removeItem(storageKey(identityKey))
  } catch {
    // Leaving the entry keeps the start held, which is the safe side.
  }
}

export const PLAY_START_SAFEGUARD_NOT_SAVED = "Nothing was started. This browser couldn't save the start safeguard."
