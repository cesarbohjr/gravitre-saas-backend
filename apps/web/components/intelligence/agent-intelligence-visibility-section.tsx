"use client"

import Link from "next/link"
import type { ReactNode } from "react"
import useSWR from "swr"
import { LearningConfidenceBadge } from "@/components/intelligence/learning-confidence-badge"
import { intelligenceApi } from "@/lib/api"
import { formatPercent, readNumber } from "@/lib/intelligence/helpers"
import type { AgentVisibilityProfile } from "@/lib/intelligence/visibility-types"

function RailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="border-b border-[color:var(--g-border-subtle)] py-2.5 last:border-b-0">
      <dt className="text-[12px] font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-[13px] text-foreground">{children}</dd>
    </div>
  )
}

/** What an agent knows and how its work has gone. A row with nothing behind it is left out. */
export function AgentIntelligenceVisibilitySection({
  agentId,
  orgScopedKey,
  memoryCount,
}: {
  agentId: string
  orgScopedKey: string | null
  memoryCount?: number
}) {
  const { data, isLoading } = useSWR(
    orgScopedKey && agentId ? ["visibility/agent", orgScopedKey, agentId] : null,
    () => intelligenceApi.visibilityAgent(agentId),
    { revalidateOnFocus: false, shouldRetryOnError: false },
  )

  const profile = data?.status === "disabled" ? undefined : (data as AgentVisibilityProfile | undefined)
  const sources = readNumber(profile?.knowledge_health?.assignment_count, 0)
  const stale = readNumber(profile?.knowledge_health?.stale_assignment_count, 0)
  const learning = profile?.learning_confidence
  const outcome = profile?.outcome_summary
  const suggestions = readNumber(profile?.optimization_recommendations, 0)

  return (
    <section aria-labelledby="agent-intelligence-rail-heading" className="border-t border-[color:var(--g-border-default)] pt-3">
      <h3 id="agent-intelligence-rail-heading" className="text-[13px] font-semibold text-foreground">
        Knowledge and learning
      </h3>
      {!profile && typeof memoryCount !== "number" ? (
        <p className="mt-2 text-[12px] text-muted-foreground">{isLoading ? "Loading…" : "Not available right now."}</p>
      ) : (
        <dl className="mt-1">
          {profile ? (
            <RailRow label="Assigned knowledge">
              <Link href={`/agents/${agentId}/knowledge`} className="underline-offset-4 hover:underline">
                {sources === 0 ? "None yet. Add a source" : `${sources} source${sources === 1 ? "" : "s"}`}
              </Link>
              {stale > 0 ? <span className="block text-[12px] text-muted-foreground">{stale} out of date</span> : null}
            </RailRow>
          ) : null}
          {typeof memoryCount === "number" ? (
            <RailRow label="Memory">
              <Link href={`/agents/${agentId}/memory`} className="underline-offset-4 hover:underline">
                {memoryCount === 0 ? "Nothing remembered yet" : `${memoryCount} ${memoryCount === 1 ? "memory" : "memories"}`}
              </Link>
            </RailRow>
          ) : null}
          {learning && learning.level && learning.level !== "insufficient_data" ? (
            <RailRow label="Confidence in what it has learned">
              <LearningConfidenceBadge learning={learning} />
            </RailRow>
          ) : null}
          {profile ? (
            <RailRow label="Results">
              {outcome?.status === "ok" && outcome.score != null ? (
                <>
                  {formatPercent(outcome.score)} succeeded, from {readNumber(outcome.events_count, 0)} results
                </>
              ) : (
                <span className="text-muted-foreground">
                  Shows after {outcome?.min_required ?? 5} results
                  {outcome?.events_found != null ? ` (${outcome.events_found} so far)` : ""}
                </span>
              )}
            </RailRow>
          ) : null}
          {suggestions > 0 ? (
            <RailRow label="Suggestions">
              {suggestions} {suggestions === 1 ? "way" : "ways"} to improve this agent&apos;s area. Nothing changes until you act on them.
            </RailRow>
          ) : null}
        </dl>
      )}
    </section>
  )
}
