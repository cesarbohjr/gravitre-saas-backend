/**
 * The plain-language "which sources did this answer use" record the assistant
 * stream sends on LIVE answers (`data-intelligence` → `contextSources`).
 * Built server-side in backend/app/services/context_sources_summary.py.
 */

export type ContextSourceUsed = {
  name: string
  kind: string
  /** e.g. "updated 2 hours ago" — only present when a real date was recorded. */
  freshness?: string
  /** The passages of this document the answer used. Each opens through /api/rag/passages. */
  passages?: string[]
  /** What a web page, an app's record or a library article said, as the answer read it. Sent with the answer, never saved. */
  texts?: string[]
  /** The page the text is from. */
  url?: string
}

export type ContextSourceSkipped = {
  reason: string
  label: string
  count: number
}

export type ContextSourcesSummary = {
  summary: string
  used: ContextSourceUsed[]
  usedCount?: number
  skipped: ContextSourceSkipped[]
  freshnessChecked?: boolean
}

export const CONTEXT_HELP_HREF = "/ai/help/context"

/** Settings › AI models › Customer data (the customer-context opt-in). */
export const CUSTOMER_DATA_SETTINGS_HREF = "/settings?section=ai-models#customer-data"

/** A source opens at the text the answer used. Memory and company definitions don't, so they are named apart. */
export function splitSources(used: ContextSourceUsed[]): { sources: ContextSourceUsed[]; alsoUsed: ContextSourceUsed[] } {
  const opens = (u: ContextSourceUsed) => Boolean(u.passages?.length || u.texts?.length)
  return { sources: used.filter(opens), alsoUsed: used.filter((u) => !opens(u)) }
}

function str(value: unknown): string {
  return typeof value === "string" ? value.trim() : ""
}

/** Accepts the raw stream value; returns null for anything that is not a usable record. */
export function parseContextSources(value: unknown): ContextSourcesSummary | null {
  if (!value || typeof value !== "object") return null
  const row = value as Record<string, unknown>
  const summary = str(row.summary)
  const used: ContextSourceUsed[] = Array.isArray(row.used)
    ? row.used.flatMap((item) => {
        if (!item || typeof item !== "object") return []
        const rec = item as Record<string, unknown>
        const name = str(rec.name)
        if (!name) return []
        const freshness = str(rec.freshness)
        const passages = Array.isArray(rec.passages) ? rec.passages.map(str).filter(Boolean) : []
        const texts = Array.isArray(rec.texts) ? rec.texts.map(str).filter(Boolean) : []
        const url = str(rec.url)
        return [{ name, kind: str(rec.kind) || "Source", ...(freshness ? { freshness } : {}), ...(passages.length ? { passages } : {}), ...(texts.length ? { texts } : {}), ...(/^https?:\/\//.test(url) ? { url } : {}) }]
      })
    : []
  const skipped: ContextSourceSkipped[] = Array.isArray(row.skipped)
    ? row.skipped.flatMap((item) => {
        if (!item || typeof item !== "object") return []
        const rec = item as Record<string, unknown>
        const count = Number(rec.count)
        const label = str(rec.label)
        if (!label || !Number.isFinite(count) || count <= 0) return []
        return [{ reason: str(rec.reason), label, count }]
      })
    : []
  if (!summary && used.length === 0 && skipped.length === 0) return null
  return {
    summary,
    used,
    usedCount: typeof row.usedCount === "number" ? row.usedCount : undefined,
    skipped,
    freshnessChecked: row.freshnessChecked === true,
  }
}
