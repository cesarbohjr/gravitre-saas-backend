"use client"

import { ConfidenceBadge } from "@/components/intelligence/confidence-badge"
import { CitedPassage } from "@/components/gravitre/assistant/cited-passage"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

export type KnowledgeCitation = {
  source_name?: string
  citation?: string
  jurisdiction?: string
  last_updated?: string | null
  effective_at?: string | null
  authority_score?: number | null
  freshness_score?: number | null
  authority_is_estimate?: boolean
  confidence_is_estimate?: boolean
  license_type?: string
  web_link?: string
  /** What was read, so the citation opens at it. */
  text?: string | null
  /** Ingest honesty — e.g. curated_summary_live_html_blocked */
  content_mode?: string | null
  fetch_status?: {
    attempted?: boolean
    html_blocked?: boolean
    statuses?: Array<{ url?: string; status?: number | string }>
  } | null
}

export function contentModeHonestyLabel(mode: string | null | undefined): string | null {
  if (!mode) return null
  if (mode === "curated_summary_live_html_blocked") {
    return "A saved summary. The source couldn’t be opened"
  }
  if (mode.startsWith("curated_summary")) {
    return "A saved summary, not the live page"
  }
  if (mode === "live_html" || mode === "live_fetched") {
    return null
  }
  // Unknown non-live modes still surface honestly
  if (mode !== "live") {
    return `Content mode: ${mode.replace(/_/g, " ")}`
  }
  return null
}

/** Module C — knowledge-pack citation provenance (authority + freshness + fetch honesty). */
export function KnowledgeCitationCard({
  citations,
  className,
}: {
  citations: KnowledgeCitation[]
  className?: string
}) {
  if (!citations?.length) return null
  return (
    <div className={className}>
      <p className="text-xs font-medium text-foreground">Gravitre library articles</p>
      <ul className="mt-2 space-y-2">
        {citations.map((c, idx) => {
          const authority = c.authority_score
          const freshness = c.freshness_score
          const stale = typeof freshness === "number" && freshness < 0.6
          const lowAuth = typeof authority === "number" && authority < 0.7
          const honesty = contentModeHonestyLabel(c.content_mode)
          const blocked =
            c.content_mode === "curated_summary_live_html_blocked" ||
            Boolean(c.fetch_status?.html_blocked)
          return (
            <li
              key={`${c.citation || c.source_name || "cite"}-${idx}`}
              className={cn(
                "rounded-lg border px-3 py-2 text-xs",
                blocked
                  ? "border-warning/40 bg-warning/5"
                  : "border-border/60 bg-muted/20",
              )}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-foreground">
                  <CitedPassage name={c.citation || c.source_name || "Source"} texts={c.text ? [c.text] : undefined} url={/^https?:\/\//.test(c.web_link ?? "") ? c.web_link : undefined} />
                </span>
                {typeof authority === "number" ? (
                  <ConfidenceBadge
                    score={authority}
                    isEstimate={Boolean(c.authority_is_estimate ?? (c.confidence_is_estimate || blocked))}
                  />
                ) : null}
              </div>
              {honesty ? (
                <div className="mt-1.5">
                  <Badge
                    variant="outline"
                    className="border-warning/30 bg-warning/5 font-normal text-warning"
                  >
                    {honesty}
                  </Badge>
                </div>
              ) : null}
              <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-muted-foreground">
                {c.jurisdiction ? <span>Applies in: {c.jurisdiction}</span> : null}
                {c.effective_at || c.last_updated ? (
                  <span>Effective: {c.effective_at || c.last_updated}</span>
                ) : null}
                {c.license_type ? <span>License: {c.license_type}</span> : null}
                {typeof freshness === "number" ? (
                  <span>Freshness: {Math.round(freshness * 100)}%</span>
                ) : null}
              </div>
              {stale || lowAuth ? (
                <p className="mt-1 text-[11px] text-warning">
                  {stale && lowAuth
                    ? "Old and not an official source. Don’t rely on it as a current rule."
                    : stale
                      ? "This may be out of date. Check the current version before relying on it."
                      : "Not an official source."}
                </p>
              ) : null}
              {c.web_link ? (
                <a
                  href={c.web_link}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 inline-block text-[11px] text-foreground underline"
                >
                  Open source
                </a>
              ) : null}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
