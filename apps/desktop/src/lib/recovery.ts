import type { Approval } from "@web/components/approvals/decision-queue/model"

/**
 * Approvals this computer sent but could not confirm (no answer, a timeout, a server error).
 * Core may or may not have applied them, so they are kept, per workspace, until Core's own lists
 * say what happened: the request shows up decided in history, or still waiting in the queue.
 * Nothing here retries a decision or decides one.
 */
export type Unconfirmed = { id: string; title: string; at: number; toldWaiting?: boolean }

export type Reconciled = {
  /** Core shows these decided: what it recorded, and by whom when it said. */
  decided: { id: string; title: string; status: "approved" | "rejected" | "pending"; by: string | null }[]
  /**
   * Still listed as waiting. Core may still be working on the earlier request, so this does not
   * prove it wasn't applied: said once, and kept until history settles it.
   */
  waiting: { id: string; title: string }[]
}

const PREFIX = "gravitre.desktop.unconfirmed:"
/** After a week, an entry Core never listed again is dropped rather than shown forever. */
export const UNCONFIRMED_TTL_MS = 7 * 24 * 3600_000

export const scopeKey = (orgId: string, environment: string) => `${PREFIX}${orgId}:${environment || "production"}`

function read(key: string): Unconfirmed[] {
  try {
    const raw = localStorage.getItem(key)
    const parsed = raw ? (JSON.parse(raw) as unknown) : []
    if (!Array.isArray(parsed)) return []
    return parsed.filter((e): e is Unconfirmed =>
      Boolean(e) && typeof e.id === "string" && typeof e.title === "string" && typeof e.at === "number")
  } catch {
    return []
  }
}

function write(key: string, entries: Unconfirmed[]) {
  try {
    if (entries.length) localStorage.setItem(key, JSON.stringify(entries))
    else localStorage.removeItem(key)
  } catch {
    /* storage unavailable: the in-app message still told the person to check */
  }
}

export function listUnconfirmed(key: string, now = Date.now()): Unconfirmed[] {
  return read(key).filter((e) => now - e.at < UNCONFIRMED_TTL_MS)
}

export function markUnconfirmed(key: string, entry: { id: string; title: string }, now = Date.now()) {
  const rest = listUnconfirmed(key, now).filter((e) => e.id !== entry.id)
  write(key, [...rest, { ...entry, at: now }])
}

/**
 * Settle entries against Core's pending queue and decision history, both loaded after the entry
 * was made. Only history settles an entry; one still waiting or listed nowhere stays, since
 * neither proves what happened to the earlier request.
 */
export function reconcile(key: string, pending: Approval[], history: Approval[], now = Date.now()): Reconciled {
  const entries = listUnconfirmed(key, now)
  const result: Reconciled = { decided: [], waiting: [] }
  const keep: Unconfirmed[] = []
  for (const entry of entries) {
    const done = history.find((a) => a.id === entry.id)
    if (done) {
      result.decided.push({ id: entry.id, title: entry.title, status: done.status, by: done.reviewedBy })
      continue
    }
    if (pending.some((a) => a.id === entry.id) && !entry.toldWaiting) {
      result.waiting.push({ id: entry.id, title: entry.title })
      keep.push({ ...entry, toldWaiting: true })
      continue
    }
    keep.push(entry)
  }
  write(key, keep)
  return result
}

/** Sentence-case wording for what Core settled. */
export function reconciledText(r: Reconciled): string[] {
  return [
    ...r.decided.map((d) => d.status === "approved"
      ? `Your earlier decision on ${d.title} is confirmed: approved${d.by ? ` by ${d.by}` : ""}.`
      : d.status === "rejected"
        ? `${d.title} was rejected${d.by ? ` by ${d.by}` : ""}.`
        : `${d.title} is still waiting for another approver.`),
    ...r.waiting.map((w) => `${w.title} still shows as waiting. Gravitre couldn't confirm your earlier decision, so check it before deciding again.`),
  ]
}

/**
 * Decisions on agent assignments (approve or reject a run waiting for a person) that this
 * computer could not confirm. Same rules as approvals: kept per workspace, settled only by Core's
 * own assignment list, never retried. Core's list doesn't say who decided, so a settled entry is
 * reported as Core's current status, not as "your decision".
 */
export const jobScopeKey = (orgId: string, environment: string) => `${scopeKey(orgId, environment)}:jobs`

export type JobRow = { id: string; title: string; status: string }

const STATUS_WORDS: Record<string, string> = {
  running: "running",
  queued: "queued",
  paused: "paused",
  done: "done",
  failed: "failed",
  unconfirmed: "finished, but not confirmed",
}

export function reconcileJobs(key: string, rows: JobRow[], now = Date.now()): string[] {
  const lines: string[] = []
  const keep: Unconfirmed[] = []
  for (const entry of listUnconfirmed(key, now)) {
    const row = rows.find((r) => r.id === entry.id)
    if (row && row.status !== "waiting") {
      lines.push(`${entry.title} is no longer waiting for a decision. It is now ${STATUS_WORDS[row.status] ?? "in another state"}.`)
      continue
    }
    if (row && !entry.toldWaiting) {
      lines.push(`${entry.title} still shows as waiting. Gravitre couldn't confirm your earlier decision, so check it before deciding again.`)
      keep.push({ ...entry, toldWaiting: true })
      continue
    }
    keep.push(entry)
  }
  write(key, keep)
  return lines
}

/**
 * The person checked and says the earlier decision didn't land: let them decide again. Only an
 * explicit action does this; nothing clears an entry on its own except Core's history.
 */
export function releaseUnconfirmed(key: string, id: string, now = Date.now()) {
  write(key, listUnconfirmed(key, now).filter((e) => e.id !== id))
}

export function isUnconfirmed(key: string, id: string, now = Date.now()): boolean {
  return listUnconfirmed(key, now).some((e) => e.id === id)
}

/**
 * Forget every unconfirmed decision on this computer. Used at sign-out: the next person to sign
 * in must not be told about "your earlier decision" made under someone else's account.
 */
export function clearAllUnconfirmed() {
  try {
    const keys: string[] = []
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)
      if (key && key.startsWith(PREFIX)) keys.push(key)
    }
    for (const key of keys) localStorage.removeItem(key)
  } catch {
    /* storage unavailable: nothing was kept */
  }
}
