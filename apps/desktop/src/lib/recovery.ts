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
      ? `Your earlier decision on ${d.title} is confirmed: Core recorded it as approved${d.by ? ` by ${d.by}` : ""}.`
      : d.status === "rejected"
        ? `${d.title} was decided in Core: rejected${d.by ? ` by ${d.by}` : ""}.`
        : `${d.title} is still waiting for another approver.`),
    ...r.waiting.map((w) => `${w.title} still shows as waiting. Gravitre couldn't confirm your earlier decision, so check it before deciding again.`),
  ]
}
