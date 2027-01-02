"use client"

import Link from "next/link"
import { CitedPassage } from "@/components/gravitre/assistant/cited-passage"
import { ProviderLogo } from "@/components/gravitre/provider-logo"
import type { ToolInvocation } from "@/components/gravitre/assistant/tool-chip"
import { kindLabel } from "@/components/gravitre/assistant/research-cascade-types"
import { providerLogoSrc } from "@/lib/provider-registry"
import { CONTEXT_HELP_HREF, splitSources, type ContextSourceUsed, type ContextSourcesSummary } from "@/lib/context-sources"

function connectorNeedsAuth(result: unknown): boolean {
  if (!result || typeof result !== "object") return false
  const connectors = (result as { connectors?: unknown[] }).connectors
  if (!Array.isArray(connectors)) return false
  return connectors.some((row) => {
    if (!row || typeof row !== "object") return false
    const record = row as { blocking_reason?: string; status?: string }
    return (
      record.blocking_reason === "pending_auth" ||
      record.blocking_reason === "token_expired" ||
      record.status === "pending_auth"
    )
  })
}

export type Citation = { title: string; href: string; snippet?: string; passage?: string; background?: boolean; match?: number; passages?: string[]; texts?: string[] }

/** Not something to open: what Gravitre already knew. Each kind is named once. */
const BACKGROUND = new Set(["memory", "graph", "glossary"])

function knowledgeCitations(result: unknown): Citation[] {
  if (!result || typeof result !== "object") return []
  const data = result as {
    results?: unknown[]
    sources?: unknown[]
  }
  const rows = Array.isArray(data.results)
    ? data.results
    : Array.isArray(data.sources)
      ? data.sources
      : []
  const citations: Citation[] = []
  for (const row of rows) {
    if (!row || typeof row !== "object") continue
    const record = row as {
      title?: string
      sourceId?: string
      passageId?: string
      url?: string
      snippet?: string
      excerpt?: string
      kind?: string
      relevance?: number
    }
    // Answers saved before rows said their kind have it in front of the id.
    const kind = record.kind ?? /^(memory|graph|glossary):/.exec(String(record.sourceId ?? ""))?.[1]
    if (kind && BACKGROUND.has(kind)) {
      const title = kind === "glossary" ? "Company definitions" : kindLabel(kind)
      if (!citations.some((c) => c.background && c.title === title)) citations.push({ title, href: "", background: true })
      continue
    }
    const title = String(record.title || "Source").trim() || "Source"
    // Answers saved before gave a pack's record an id of its own, which is no page here.
    const sourceId = String(record.sourceId || "").trim().replace(/^pack-.*/, "")
    const url = String(record.url || "").trim()
    // A page's own address says more than where it was filed.
    const href = /^https?:\/\//.test(url) ? url : sourceId ? `/sources/${sourceId}` : ""
    const passage = String(record.passageId || "").trim() || undefined
    const snippet = String(record.snippet || record.excerpt || "").trim() || undefined
    if (!href && !passage && !snippet) continue
    citations.push({
      title,
      href,
      passage,
      snippet,
      match: record.relevance,
    })
  }
  return citations
}

function ContextRows({ label, rows }: { label: string; rows: ContextSourceUsed[] }) {
  return (
    <ul className="space-y-1" aria-label={label}>
      {rows.map((row) => (
        <li key={`${row.kind}:${row.name}:${row.url ?? ""}`} className="leading-snug">
          <CitedPassage name={row.name} passages={row.passages} texts={row.texts} url={row.url} />
          <span>
            {" · "}
            {row.kind}
            {row.freshness ? ` · ${row.freshness}` : ""}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** A web page or an app's record opens at what the answer read of it. One that came without any text only opens as a page. */
const opensHere = (c: Citation) => Boolean(!c.background && c.snippet && !c.href.startsWith("/"))

/** What the searches behind an answer found. */
export function citationsOf(invocations: ToolInvocation[]): Citation[] {
  return invocations.flatMap((i) => (i.state === "result" && ["searchKnowledgeBase", "searchWeb", "web_search"].includes(i.toolName) ? knowledgeCitations(i.result) : []))
}

/** What was found under this name, all of it: two passages of one document, or two documents, can share a name. */
export function foundAs(found: Citation[], name: string | null | undefined): Citation | null {
  const same = found.filter((c) => !c.background && c.title === name)
  if (same.length < 2) return same[0] ?? null
  const passages = [...new Set(same.flatMap((c) => c.passage ?? []))]
  const texts = [...new Set(same.flatMap((c) => (!c.passage && opensHere(c) ? c.snippet! : [])))]
  const pages = new Set(same.map((c) => c.href))
  return { ...same[0], href: pages.size === 1 ? same[0].href : "", passages, texts }
}

/** A source's name, opening at what the answer read of it. What Gravitre already knew is named by its kind and opens nothing. */
export function CitationName({ citation }: { citation: Citation }) {
  return citation.passages?.length || citation.texts?.length ? (
    <>
      {citation.passages?.length ? <CitedPassage name={citation.title} passages={citation.passages} /> : null}
      {citation.passages?.length && citation.texts?.length ? " · " : null}
      {citation.texts?.length ? <CitedPassage name={citation.title} texts={citation.texts} url={citation.href || undefined} /> : null}
    </>
  ) : citation.passage ? (
    <CitedPassage name={citation.title} passages={[citation.passage]} />
  ) : opensHere(citation) ? (
    <CitedPassage name={citation.title} texts={[citation.snippet!]} url={citation.href || undefined} />
  ) : citation.background || !citation.href ? (
    <span className="text-foreground">{citation.title}</span>
  ) : (
    <Link href={citation.href} className="text-foreground underline-offset-2 hover:underline">
      {citation.title}
    </Link>
  )
}

function CitationRows({ rows }: { rows: Citation[] }) {
  return (
    <ol className="list-decimal space-y-1 pl-4">
      {rows.map((citation, index) => (
        <li key={`${index}:${citation.passage ?? citation.href}:${citation.title}`} className="leading-snug">
          <CitationName citation={citation} />
          {citation.snippet ? (
            <span className="mt-0.5 block text-[11px] text-muted-foreground line-clamp-2">{citation.snippet}</span>
          ) : null}
        </li>
      ))}
    </ol>
  )
}

/** The apps behind the sources: a logo when we have it, else the first letter. Three at most. */
function SourceLogos({ names }: { names: string[] }) {
  return (
    <span className="lg" aria-hidden>
      {names.slice(0, 3).map((name) => (
        <b key={name}>{providerLogoSrc(name) ? <ProviderLogo provider={name} size="sm" theme="light" decorative className="!h-3 !w-3" /> : name.charAt(0).toUpperCase()}</b>
      ))}
    </span>
  )
}

export function AssistantSourceLinks({
  invocations,
  contextSources,
}: {
  invocations: ToolInvocation[]
  /** Ranked context the answer was built from (documents, memory, connected tools). */
  contextSources?: ContextSourcesSummary | null
}) {
  const contextUsed = contextSources?.used ?? []
  if (!invocations.length && !contextUsed.length) return null

  const links: Array<{ label: string; href: string }> = []
  const citations: Citation[] = []
  const seen = new Set<string>()

  const add = (label: string, href: string) => {
    const key = `${label}:${href}`
    if (seen.has(key)) return
    seen.add(key)
    links.push({ label, href })
  }

  for (const invocation of invocations) {
    if (invocation.state !== "result") continue
    switch (invocation.toolName) {
      case "searchKnowledgeBase": {
        const found = knowledgeCitations(invocation.result)
        if (found.length) {
          citations.push(...found)
        }
        // Honest empty: do not invent a sources chip with no citations.
        break
      }
      case "getConnectorStatus":
        add("Connector status", "/connectors")
        if (connectorNeedsAuth(invocation.result)) {
          add("Fix authentication", "/connectors")
        }
        break
      case "getAnalytics":
        add("Analytics", "/analytics")
        break
      case "getWorkflowRuns":
        add("Workflow runs", "/workflows")
        break
      case "searchWeb":
      case "web_search": {
        const found = knowledgeCitations(invocation.result)
        if (found.length) {
          citations.push(...found)
        }
        // Honest empty when provider returned noise / nothing topical.
        break
      }
      default:
        break
    }
  }

  // The audit trail and how control works are in the window's menu. On their own they aren't worth a button here.
  const related = links.length > 0
  add("View audit trail", "/audit")
  if (contextUsed.length) add("How Gravitre uses your context", CONTEXT_HELP_HREF)
  add("How Gravitre keeps you in control", "/ai/help/control")

  const webOrKbInvoked = invocations.some(
    (inv) =>
      inv.state === "result" &&
      (inv.toolName === "searchWeb" ||
        inv.toolName === "web_search" ||
        inv.toolName === "searchKnowledgeBase"),
  )

  if (!related && !citations.length && !webOrKbInvoked && !contextUsed.length) return null

  const split = splitSources(contextUsed)
  const opens = (c: Citation) => Boolean(c.passage || opensHere(c))
  const passages = citations.filter(opens)
  const pages = citations.filter((c) => !opens(c))
  const sourceCount = passages.length + split.sources.length
  const alsoCount = pages.length + split.alsoUsed.length
  const summary =
    sourceCount > 0
      ? `${sourceCount} source${sourceCount === 1 ? "" : "s"}`
      : alsoCount
        ? `Also used ${alsoCount}`
      : webOrKbInvoked
        ? "No sources"
        : "Related"
  // Kinds read like "HubSpot record" or "Web page", so the first word names the app.
  const apps = [
    ...new Set([
      ...(split.sources.length ? split.sources : split.alsoUsed).map((row) => (providerLogoSrc(row.kind) ? row.kind : row.kind.split(" ")[0])),
      ...(citations.some((c) => !c.background) ? [citations.some((c) => c.passage) ? "Document" : "Web"] : []),
    ]),
  ].filter(Boolean)

  return (
    <details className="gc-srcs not-prose">
      <summary data-plain={apps.length ? undefined : ""}>
        {apps.length ? <SourceLogos names={apps} /> : null}
        {summary}
      </summary>
      <div className="mt-2 space-y-2">
      {split.sources.length ? <ContextRows label="Context used for this answer" rows={split.sources} /> : null}
      {passages.length ? <CitationRows rows={passages} /> : null}
      {alsoCount ? (
        <div className="space-y-1.5">
          {sourceCount ? <p className="font-medium text-foreground/80">Also used</p> : null}
          {split.alsoUsed.length ? <ContextRows label="Also used" rows={split.alsoUsed} /> : null}
          {pages.length ? <CitationRows rows={pages} /> : null}
        </div>
      ) : null}
      {webOrKbInvoked && !citations.length ? (
        <p className="text-[11px] leading-snug text-muted-foreground">
          No relevant sources found for this question.
        </p>
      ) : null}
      {links.length ? (
        <div className="flex flex-wrap items-center gap-x-1 gap-y-1">
          {links.map((link, index) => (
            <span key={link.href + link.label} className="inline-flex items-center">
              {index > 0 ? <span className="mx-1 text-border">·</span> : null}
              <Link href={link.href} className="underline-offset-2 hover:text-foreground hover:underline">
                {link.label}
              </Link>
            </span>
          ))}
        </div>
      ) : null}
      </div>
    </details>
  )
}
