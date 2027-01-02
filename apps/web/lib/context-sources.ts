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

/** The tools whose results are sources. */
export const SOURCE_TOOLS = ["searchKnowledgeBase", "searchWeb", "web_search"]

const KNOWN: Record<string, { name: string; kind: string }> = {
  memory: { name: "Agent memory", kind: "Memory" },
  graph: { name: "Knowledge graph", kind: "Org memory" },
  glossary: { name: "Company definitions", kind: "Org memory" },
}

/**
 * The sources of an answer for the desktop, phone and side panel: the record sent with it, and what its searches
 * found. Chat's default path sends no record, so there the searches are all that says where an answer came from.
 */
export function answerSources(record: unknown, searches: unknown[]): ContextSourcesSummary | null {
  const sent = parseContextSources(record)
  const used = (sent?.used ?? []).map((u) => ({ ...u }))
  const before = used.length
  const from = new Map<ContextSourceUsed, string>() // Two files can share a name.
  for (const search of searches) {
    const found = search && typeof search === "object" ? (search as { results?: unknown; sources?: unknown }) : {}
    for (const item of Array.isArray(found.results) ? found.results : Array.isArray(found.sources) ? found.sources : []) {
      if (!item || typeof item !== "object") continue
      const row = item as Record<string, unknown>
      const background = KNOWN[str(row.kind)]
      if (background) {
        // The record already says which memory and definitions were used.
        if (!before && !used.some((u) => u.name === background.name)) used.push({ ...background })
        continue
      }
      const passage = str(row.passageId)
      const page = str(row.url)
      const url = /^https?:\/\//.test(page) ? page : ""
      const own = Boolean(passage || str(row.sourceId))
      // A page or an app's record opens at its own words. A document of the workspace opens at its passage or not at all.
      const text = passage || (own && !url) ? "" : str(row.snippet) || str(row.excerpt)
      if (!own && !text && !url) continue
      if (passage && used.some((u) => u.passages?.includes(passage))) continue
      const name = str(row.title) || "Source"
      const kind = row.kind === "intelligence_pack" ? "Intelligence pack" : own ? "Your knowledge" : "Web"
      const opens: Pick<ContextSourceUsed, "passages" | "texts"> = passage ? { passages: [passage] } : text ? { texts: [text] } : {}
      const source = str(row.sourceId)
      const same = used.find((u) => u.name === name && (from.get(u) ?? source) === source && (u.url ?? "") === (passage ? "" : url) && Boolean(u.passages) === Boolean(passage))
      if (!same) {
        const added = { name, kind, ...opens, ...(url && !passage ? { url } : {}) }
        used.push(added)
        from.set(added, source)
      }
      else if (passage) same.passages = [...same.passages!, passage]
      else if (text && !same.texts?.includes(text)) same.texts = [...(same.texts ?? []), text]
    }
  }
  if (!used.length) return sent
  return { summary: sent?.summary ?? "", skipped: [], ...sent, used, usedCount: (sent?.usedCount ?? before) + used.length - before }
}
