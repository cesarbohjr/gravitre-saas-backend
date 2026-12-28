"use client"

import { looksLikeCode, plainLabel } from "@/lib/display-names"
import { runStatusLabel } from "@/components/workflows/workflow-fleet-model"
import useSWR from "swr"
import { businessOutcomesApi, runsApi } from "@/lib/api"
import {
  BusinessOutcomeView,
  type BusinessOutcomeDto,
} from "@/components/gravitre/business-outcome/business-outcome-view"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Skeleton } from "@/components/ui/skeleton"

/** The readable values a step returned. Ids, stored keys and nested data stay in the full run. */
export function outputFacts(output: Record<string, unknown>): Array<[string, string]> {
  return Object.entries(output).flatMap(([key, value]): Array<[string, string]> => {
    if (/(^|_)ids?$|Ids?$|confidence|reasoning/.test(key)) return []
    const label = plainLabel(key.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase())
    if (!label) return []
    if (typeof value === "boolean") return [[label, value ? "Yes" : "No"]]
    if (typeof value === "number") return [[label, value.toLocaleString()]]
    if (typeof value !== "string" || !value.trim()) return []
    const words = looksLikeCode(value) ? plainLabel(value) : value
    return words ? [[label, words]] : []
  })
}

export function NodeRunDebugPanel({
  runId,
  nodeId,
  nodeName,
}: {
  runId: string
  nodeId: string
  nodeName: string
}) {
  const { data: runPayload, error: runError, isLoading: runLoading } = useSWR(
    runId ? ["canvas-node-run", runId] : null,
    () => runsApi.getWithSteps(runId),
    { revalidateOnFocus: false },
  )
  const { data: outcomePayload, error: outcomeError, isLoading: outcomeLoading } = useSWR(
    runId ? ["canvas-node-outcome", runId] : null,
    () => businessOutcomesApi.get(runId),
    { revalidateOnFocus: false, shouldRetryOnError: false },
  )

  const step = (runPayload?.steps ?? []).find((raw) => {
    const record = raw as Record<string, unknown>
    const id = String(record.nodeId ?? record.node_id ?? record.stepId ?? record.step_id ?? "")
    const name = String(record.name ?? record.step_name ?? "")
    return id === nodeId || name === nodeName
  }) as Record<string, unknown> | undefined

  const stepStatus = step ? String(step.status ?? "unknown") : null
  const stepError =
    (step?.errorMessage as string | undefined) ??
    (step?.error_message as string | undefined) ??
    (step?.error as string | undefined) ??
    null
  const stepOutput = step?.output as Record<string, unknown> | undefined

  const businessOutcome = (outcomePayload?.businessOutcome ?? null) as BusinessOutcomeDto | null

  if (runLoading) {
    return (
      <div className="space-y-2" aria-busy="true">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="h-24 w-full rounded-lg" />
      </div>
    )
  }

  if (runError) {
    return (
      <WorkSectionErrorCard
        title="Could not load this step"
        message="Refresh, or open the full run."
      />
    )
  }

  return (
    <div className="space-y-4 rounded-lg border border-border bg-secondary/30 p-3">
      <div>
        <p className="text-xs font-semibold text-muted-foreground">
          Last run
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">{nodeName}</span>
          {stepStatus ? ` · ${runStatusLabel(stepStatus)}` : " · hasn't run yet"}
        </p>
        {stepError ? (
          <p className="mt-2 rounded-md border border-destructive/30 bg-destructive/5 px-2 py-1.5 text-xs text-destructive">
            {stepError}
          </p>
        ) : null}
      </div>

      {stepOutput && Object.keys(stepOutput).length > 0 ? (
        <div>
          <p className="text-xs font-semibold text-muted-foreground">
            Result
          </p>
          {(() => {
            const reasoning =
              (stepOutput.reasoning_summary as string | undefined) ||
              (stepOutput.reasoningSummary as string | undefined) ||
              ((stepOutput.ai_reasoning as Record<string, unknown> | undefined)
                ?.reasoning_summary as string | undefined)
            const confidence =
              typeof stepOutput.confidence === "number"
                ? stepOutput.confidence
                : typeof (stepOutput.ai_reasoning as Record<string, unknown> | undefined)?.confidence ===
                    "number"
                  ? ((stepOutput.ai_reasoning as Record<string, unknown>).confidence as number)
                  : null
            const isEstimate =
              stepOutput.confidence_is_estimate ??
              stepOutput.confidenceIsEstimate ??
              (stepOutput.ai_reasoning as Record<string, unknown> | undefined)?.confidence_is_estimate ??
              (stepOutput.ai_reasoning as Record<string, unknown> | undefined)?.confidenceIsEstimate
            const source =
              (stepOutput.confidence_source as string | undefined) ||
              (stepOutput.confidenceSource as string | undefined) ||
              ((stepOutput.ai_reasoning as Record<string, unknown> | undefined)
                ?.confidence_source as string | undefined) ||
              ((stepOutput.ai_reasoning as Record<string, unknown> | undefined)
                ?.confidenceSource as string | undefined)
            if (!reasoning && confidence == null) return null
            return (
              <div className="mt-2 rounded-md border border-[color:var(--g-signal)]/25 bg-[color:var(--g-signal-surface)] px-2 py-1.5">
                <p className="text-xs font-semibold text-[color:var(--g-signal)]">
                  Why this path
                </p>
                {reasoning ? (
                  <p className="mt-1 text-xs text-foreground">{reasoning}</p>
                ) : null}
                {confidence != null ? (
                  <p className="mt-1 text-[10px] text-muted-foreground">
                    {isEstimate !== false ? "Estimated confidence" : "Confidence"}{" "}
                    {Math.round(confidence * 100)}%
                  </p>
                ) : null}
              </div>
            )
          })()}
          <dl className="mt-1 max-h-40 space-y-1 overflow-auto rounded-md bg-muted/40 p-2 text-xs">
            {outputFacts(stepOutput).map(([label, value]) => (
              <div key={label} className="flex flex-wrap gap-x-2">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="min-w-0 break-words text-foreground">{value}</dd>
              </div>
            ))}
            {outputFacts(stepOutput).length === 0 ? <div className="text-muted-foreground">Open the full run to see what this step returned.</div> : null}
          </dl>
        </div>
      ) : null}

      {outcomeLoading ? (
        <Skeleton className="h-32 w-full rounded-lg" />
      ) : businessOutcome && !outcomeError ? (
        <div>
          <p className="mb-2 text-xs font-semibold text-muted-foreground">
            Result of the whole run
          </p>
          <BusinessOutcomeView outcome={businessOutcome} density="timeline" />
        </div>
      ) : null}
    </div>
  )
}
