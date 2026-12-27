"use client"

import Link from "next/link"
import { useParams } from "next/navigation"
import useSWR from "swr"
import { Target } from "lucide-react"
import { AppShell } from "@/components/gravitre/app-shell"
import { GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { TYPE } from "@/lib/design-system"
import { ObjectiveResearchAction } from "@/components/goals/objective-research-action"
import { objectivesApi } from "@/lib/api"
import { objectiveMeasurement, objectiveScopeLabel } from "@/lib/goals/objective-measurement"
import { describeGoalLoadError, goalAccessRefused } from "@/lib/goals/goal-load-error"
import { closedLine, measurementStatus, pendingLine } from "@/lib/goals/measurement-status"
import { useActiveWorkspaceScope, useApprovalWorkspace } from "@/lib/use-approval-workspace"
import { businessEvidenceHref, describeBusinessValue, formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"

/** Progress on one objective, measured only on results re-read from the source system. */
export default function ObjectiveProgressPage() {
  const params = useParams<{ objectiveId: string }>()
  const id = params.objectiveId
  // Same workspace-bound key and scoped read as the Goal page, so the two share one cache entry.
  const { identity } = useApprovalWorkspace()
  const { scope } = useActiveWorkspaceScope(identity)
  const { data: loaded, error, mutate } = useSWR(
    id && identity && scope ? (["objective-progress", identity.userId, identity.workspace, id] as const) : null,
    () => objectivesApi.progress(id, scope),
    { refreshInterval: 60_000, keepPreviousData: false },
  )
  const data = goalAccessRefused(error) ? undefined : loaded
  const primary = data?.metrics.find((row) => row.metricKey === data.metricKey) ?? null
  const display = objectiveMeasurement(data, primary, Boolean(error))

  return (
    <AppShell title="Objective">
      <div className="mx-auto max-w-5xl space-y-5 pb-8" data-composition="understand">
        <GravitrePageHeader eyebrow="Objective" title={data?.statement ?? "Objective"} icon={<Target className="h-5 w-5" />} />
        <div className="space-y-5 px-[var(--np-page-pad-sm)] sm:px-[var(--np-page-pad)]">
          {error ? (
            <div className="space-y-4">
              <Illustration name="moment-error" width={160} />
              {(() => {
                // Plain wording; Core's refusal is unchanged and its detail stays on the error for developers.
                const problem = describeGoalLoadError(error)
                return (
                  <div data-testid="goal-load-error" data-error-status={problem.status ?? undefined}>
                    <WorkSectionErrorCard title="Could not load this objective" message={problem.message} onRetry={problem.retry ? () => void mutate() : undefined} />
                  </div>
                )
              })()}
            </div>
          ) : data ? (
            <>
              <ObjectiveResearchAction progress={data} scope={scope} onChanged={() => void mutate()} />
              <section className="grid gap-4 border-y border-divide py-5 sm:grid-cols-3">
                <div>
                  <p className={TYPE.meta}>Verified progress: {objectiveScopeLabel(data, `last ${data.period}`)}</p>
                  <p className="text-3xl font-semibold tabular-nums">{display.value}</p>
                  <p className={TYPE.bodyMuted}>{display.hint}</p>
                </div>
                <div>
                  <p className={TYPE.meta}>Target</p>
                  <p className="text-3xl font-semibold tabular-nums">
                    {typeof data.target === "number" ? formatBusinessValue(data.target, primary?.unit, data.targetCurrency) : "Not set"}
                  </p>
                  <p className={TYPE.bodyMuted}>A target, not a promise.</p>
                </div>
                <div>
                  <p className={TYPE.meta}>Remaining</p>
                  <p className="text-3xl font-semibold tabular-nums">
                    {typeof data.remaining === "number" ? formatBusinessValue(data.remaining, primary?.unit, data.currentCurrency) : "Unknown"}
                  </p>
                  <p className={TYPE.bodyMuted}>
                    {[pendingLine(measurementStatus(data)), closedLine(measurementStatus(data))].filter(Boolean).join(" · ") || "Nothing is waiting on the source system."}
                  </p>
                </div>
              </section>
              <section>
                <h2 className={TYPE.sectionTitle}>{data.supportingMetricScope ? "Rolling workspace context (not target evidence)" : "Supporting results"}</h2>
                <ul className="mt-3 divide-y divide-divide">
                  {data.metrics.filter((row) => row.metricKey !== data.metricKey).map((row) => {
                    const value = describeBusinessValue(row)
                    return (
                      <li key={row.metricKey} className="flex items-center justify-between py-3">
                        <Link href={businessEvidenceHref(row.metricKey)} className="font-medium hover:underline">{humanizeMetricKey(row.metricKey)}</Link>
                        <span className="tabular-nums">{value.value}</span>
                      </li>
                    )
                  })}
                </ul>
              </section>
              <section>
                <h2 className={TYPE.sectionTitle}>Plan</h2>
                <ul className="mt-3 divide-y divide-divide">
                  {data.plan.map((step) => (
                    <li key={step.playKey} className="py-3">
                      <p className="font-medium">{step.name}</p>
                      <p className={TYPE.bodyMuted}>{step.why}</p>
                    </li>
                  ))}
                </ul>
                {data.planHistory.length > 1 ? (
                  <p className={TYPE.meta}>The plan has been revised {data.planHistory.length - 1} times as results and provider limits changed.</p>
                ) : null}
              </section>
            </>
          ) : null}
        </div>
      </div>
    </AppShell>
  )
}
