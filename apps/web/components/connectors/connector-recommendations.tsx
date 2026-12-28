"use client"

import { useRef } from "react"
import useSWR from "swr"
import { motion } from "framer-motion"
import { Plug, Loader2 } from "lucide-react"
import { toast } from "@/components/agents/overlays/toast"
import { Button } from "@/components/ui/button"
import {
  NucleoArrowRight,
  NucleoClose,
  NucleoIntelligence,
} from "@/components/icons/nucleo/semantic"
import { ApiRequestError, enterpriseApi } from "@/lib/api"
import { revalidateOrgRole } from "@/lib/use-org-admin"
import { ESTIMATED_CONFIDENCE_SHORT } from "@/lib/outcome-labels"
import { cn } from "@/lib/utils"
import type { IntegrationSuggestion } from "@/types/api"

interface ConnectorRecommendationsProps {
  /** Called when a recommendation is acted on so the parent can open the add-connector modal pre-filtered. */
  onConnect?: (connectorType: string | null) => void
  /**
   * Server-confirmed admin in the selected workspace (`useOrgAdmin().isWorkspaceAdmin`).
   * Core only lets admins dismiss recommendations, so the control is hidden for everyone else.
   */
  canDismiss?: boolean
}

const CONFIDENCE_TONE = (c: number) => {
  if (c >= 0.75) return "text-chart-1 bg-chart-1/10 border-chart-1/30"
  if (c >= 0.5) return "text-chart-3 bg-chart-3/10 border-chart-3/30"
  return "text-muted-foreground bg-muted/40 border-border"
}

export function ConnectorRecommendations({ onConnect, canDismiss = false }: ConnectorRecommendationsProps) {
  const { data, error, isLoading, mutate } = useSWR(
    "integration-suggestions:connect",
    () => enterpriseApi.getIntegrationSuggestions({ status: "open" }),
    { revalidateOnFocus: false },
  )

  // Only surface connector recommendations here; pack/automation suggestions live elsewhere.
  const suggestions = (data?.suggestions ?? [])
    .filter((s) => s.suggestionType === "connect_connector")
    .sort((a, b) => b.confidence - a.confidence || a.priority - b.priority)
    .slice(0, 4)

  // The dismissed card (and the button that had focus) leaves the page at once; keep keyboard and
  // screen-reader users in this section rather than dropping focus to the document.
  const headingRef = useRef<HTMLHeadingElement>(null)
  const keepFocusInSection = () => {
    const active = document.activeElement
    if (!active || active === document.body || !active.isConnected) headingRef.current?.focus()
  }

  const dismiss = async (id: string) => {
    // Optimistic removal, then persist.
    await mutate(
      (current) =>
        current
          ? { ...current, suggestions: current.suggestions.filter((s) => s.id !== id) }
          : current,
      { revalidate: false },
    )
    keepFocusInSection()
    try {
      await enterpriseApi.dismissIntegrationSuggestion(id)
    } catch (error) {
      // Not dismissed: show it again and say so rather than letting it silently return.
      if (error instanceof ApiRequestError && error.status === 403) {
        toast.error("Only workspace admins can dismiss recommendations. Your access may have changed.")
        void revalidateOrgRole()
      } else {
        toast.error("Could not dismiss the recommendation")
      }
      await mutate()
      keepFocusInSection()
    }
  }

  // Render nothing if the feature has no signal — keep the hub uncluttered.
  if (error) return null
  if (isLoading) {
    return (
      <div className="border-b border-border px-4 md:px-6 py-3">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          Looking for recommended connectors…
        </div>
      </div>
    )
  }
  if (suggestions.length === 0) return null

  return (
    <section
      aria-label="Recommended connectors"
      className="border-b border-border bg-gradient-to-b from-primary/[0.04] to-transparent px-4 md:px-6 py-4"
    >
      <div className="mb-3 flex items-center gap-2">
        <div className="flex h-6 w-6 items-center justify-center rounded-md bg-primary/15 ring-1 ring-primary/25">
          <NucleoIntelligence size={14} className="text-primary" />
        </div>
        <h2 ref={headingRef} tabIndex={-1} className="text-sm font-semibold text-foreground">Recommended for you</h2>
        <span className="text-xs text-muted-foreground">Based on how your team works</span>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {suggestions.map((s, i) => (
          <RecommendationCard
            key={s.id}
            suggestion={s}
            index={i}
            onConnect={() => onConnect?.(s.connectorType ?? null)}
            onDismiss={canDismiss ? () => dismiss(s.id) : undefined}
          />
        ))}
      </div>
    </section>
  )
}

function RecommendationCard({
  suggestion,
  index,
  onConnect,
  onDismiss,
}: {
  suggestion: IntegrationSuggestion
  index: number
  onConnect: () => void
  onDismiss?: () => void
}) {
  const confidencePct = Math.round(suggestion.confidence * 100)

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25, delay: index * 0.05 }}
      className="group relative flex flex-col rounded-xl border border-border bg-card p-3.5 transition-colors hover:border-primary/40"
    >
      {onDismiss ? (
        <button
          type="button"
          onClick={onDismiss}
          aria-label={`Dismiss ${suggestion.title}`}
          className="absolute right-2 top-2 rounded-md p-1 text-muted-foreground opacity-0 transition-opacity hover:bg-muted hover:text-foreground group-hover:opacity-100 focus-visible:opacity-100"
        >
          <NucleoClose size={14} />
        </button>
      ) : null}

      <div className="mb-2 flex items-center gap-2">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-secondary ring-1 ring-border">
          <Plug className="h-4 w-4 text-foreground" />
        </div>
        <span
          className={cn(
            "rounded-full border px-1.5 py-0.5 text-[10px] font-medium tabular-nums",
            CONFIDENCE_TONE(suggestion.confidence),
          )}
        >
          {ESTIMATED_CONFIDENCE_SHORT} {confidencePct}% match
        </span>
      </div>

      <h3 className="text-sm font-medium leading-snug text-foreground text-pretty">
        {suggestion.title}
      </h3>
      <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
        {suggestion.message}
      </p>

      <Button
        size="sm"
        variant="outline"
        className="mt-3 h-8 w-full justify-between gap-2"
        onClick={onConnect}
      >
        Connect
        <NucleoArrowRight size={14} />
      </Button>
    </motion.div>
  )
}
