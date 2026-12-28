"use client"

import useSWR from "swr"
import Link from "next/link"
import { fetcher } from "@/lib/fetcher"
import { looksLikeCode, plainLabel } from "@/lib/display-names"
import { runStatusLabel } from "@/lib/runs/run-outcome-story"
import { humanizeConnectorAction } from "@/lib/runs/step-summary"
import { INTERRUPTED_ATTEMPT_LABEL, interruptedAttemptNote, isInterruptedAttempt, supersededByOf } from "@/lib/runs/step-attempt"
import { Skeleton } from "@/components/ui/skeleton"

export type RunObservabilityDto = {
  runId: string
  intent?: string | null
  modelUsed?: string | null
  conversationId?: string | null
  contextSources: string[]
  ragQueries: Array<{ turnId?: string; knowledgeSummary?: unknown; at?: string }>
  toolsCalled: Array<{
    action?: string
    tool?: string
    connectorId?: string
    status?: string
    at?: string
  }>
  agentHandoffs: Array<{
    action?: string
    fromAgentId?: string
    toAgentId?: string
    fromDepartment?: string
    toDepartment?: string
    label?: string
    stance?: string
    disagreementVisible?: boolean
    at?: string
  }>
  actionsTaken: Array<{ action?: string; at?: string; actorId?: string }>
  approvalsRequired: boolean
  confidence?: number | null
  latencyMs?: number | null
  costUsd?: number | null
  finalResult: { status?: string; errorMessage?: string; completedAt?: string }
  replay: Array<Record<string, unknown>>
  sources: Record<string, string>
  auditEventCount: number
  cognitiveTurns: unknown[]
  outcomeEvents: unknown[]
}

const asArray = <T,>(value: unknown): T[] => (Array.isArray(value) ? (value as T[]) : [])

/**
 * The observability join is assembled from several stores, so any of them can
 * be absent. One missing array must not crash the whole run page.
 */
function normalizeObservability(raw: Partial<RunObservabilityDto> | null | undefined): RunObservabilityDto {
  const value = raw ?? {}
  return {
    ...value,
    runId: String(value.runId ?? ""),
    contextSources: asArray(value.contextSources),
    ragQueries: asArray(value.ragQueries),
    toolsCalled: asArray(value.toolsCalled),
    agentHandoffs: asArray(value.agentHandoffs),
    actionsTaken: asArray(value.actionsTaken),
    approvalsRequired: Boolean(value.approvalsRequired),
    finalResult: value.finalResult ?? {},
    replay: asArray(value.replay),
    sources: value.sources ?? {},
    auditEventCount: Number(value.auditEventCount ?? 0),
    cognitiveTurns: asArray(value.cognitiveTurns),
    outcomeEvents: asArray(value.outcomeEvents),
  }
}

const observabilityFetcher = (url: string) =>
  fetcher(url).then((raw) => normalizeObservability(raw as Partial<RunObservabilityDto>))

const EVENT_KIND: Record<string, string> = { step: "Step", tool: "App", handoff: "Handoff", approval: "Approval" }

/** Named agents or departments only: an unnamed agent is "another agent", never its id. */
function handoffLabel(h: { label?: unknown; fromDepartment?: unknown; toDepartment?: unknown }): string {
  const label = typeof h.label === "string" && !looksLikeCode(h.label) ? h.label.trim() : ""
  if (label) return label
  const name = (value: unknown) => (typeof value === "string" ? plainLabel(value) : "") || "another agent"
  return h.fromDepartment || h.toDepartment ? `${name(h.fromDepartment)} to ${name(h.toDepartment)}` : "One agent to another"
}

function eventLabel(kind: string, event: Record<string, unknown>): string {
  if (kind === "handoff") return handoffLabel(event)
  const raw = String((kind === "step" ? event.name : event.tool || event.action) ?? "")
  return kind === "tool" ? humanizeConnectorAction(raw) ?? "App action" : (looksLikeCode(raw) ? plainLabel(raw) : raw) || EVENT_KIND[kind] || plainLabel(kind, "Event")
}

/** Who worked on the run and in what order. Sits inside the run page's "Step details". */
export function RunObservabilityConsole({ runId }: { runId: string }) {
  const { data, error, isLoading } = useSWR<RunObservabilityDto>(
    runId ? `/api/runs/${runId}/observability` : null,
    observabilityFetcher,
    { revalidateOnFocus: false },
  )

  if (isLoading) return <Skeleton className="h-16 rounded-[var(--np-radius-md)]" />
  if (error || !data) {
    return <p className="text-sm text-muted-foreground">The order of events didn&rsquo;t load.</p>
  }

  const sources = data.contextSources.map((src) => plainLabel(src)).filter(Boolean)
  if (!data.replay.length && !data.agentHandoffs.length && !sources.length && !data.conversationId) return null

  return (
    <section className="space-y-4 border-t border-divide pt-4" aria-label="Order of events">
      {data.replay.length > 0 ? (
        <div>
          <h3 className="mb-2 text-sm font-semibold text-foreground">Order of events</h3>
          <ol className="space-y-1">
            {data.replay.slice(0, 24).map((event, idx) => {
              const kind = String(event.kind || "event")
              return (
                <li key={`${kind}-${idx}`} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
                  <span className="w-16 shrink-0 text-xs text-muted-foreground">{EVENT_KIND[kind] ?? plainLabel(kind, "Event")}</span>
                  <span className="min-w-0 flex-1 text-foreground [overflow-wrap:anywhere]">{eventLabel(kind, event)}</span>
                  {kind === "step" && isInterruptedAttempt(event) ? (
                    // Core keeps the stored status "running"; the optional disposition says this attempt is history.
                    <span className="text-xs text-muted-foreground" data-attempt="interrupted" title={interruptedAttemptNote(!!supersededByOf(event))}>
                      {INTERRUPTED_ATTEMPT_LABEL}
                      <span className="sr-only">. {interruptedAttemptNote(!!supersededByOf(event))}</span>
                    </span>
                  ) : event.status ? (
                    <span className="text-xs text-muted-foreground">{runStatusLabel(String(event.status))}</span>
                  ) : null}
                </li>
              )
            })}
          </ol>
          {data.replay.length > 24 ? <p className="mt-1 text-xs text-muted-foreground">Showing the first 24 of {data.replay.length}.</p> : null}
        </div>
      ) : null}

      {data.agentHandoffs.length > 0 ? (
        <div>
          <h3 className="mb-2 text-sm font-semibold text-foreground">Handoffs between agents</h3>
          <ul className="space-y-1 text-sm">
            {data.agentHandoffs.slice(0, 12).map((h, idx) => (
              <li key={`${h.action}-${idx}`} className="[overflow-wrap:anywhere]">
                {handoffLabel(h)}
                {h.stance ? <span className="text-muted-foreground"> ({plainLabel(h.stance).toLowerCase()})</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {sources.length > 0 ? (
        <p className="text-sm text-foreground">
          <span className="text-muted-foreground">Information used: </span>
          {[...new Set(sources)].join(", ")}
        </p>
      ) : null}

      {data.conversationId ? (
        <Link className="text-sm text-foreground underline underline-offset-2" href={`/ai?c=${data.conversationId}`}>
          Open the conversation
        </Link>
      ) : null}
    </section>
  )
}
