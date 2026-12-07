"use client"

import Link from "next/link"
import { useEffect, useState } from "react"
import { useParams } from "next/navigation"
import useSWR from "swr"
import { Target } from "lucide-react"
import { Skeleton } from "@/components/ui/skeleton"
import { AppShell } from "@/components/gravitre/app-shell"
import { GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { TYPE } from "@/lib/design-system"
import { objectivesApi, type ObjectiveProgress } from "@/lib/api"
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { ObjectivePlanActions } from "@/components/objectives/objective-plan-actions"
import { ObjectiveActivitySection } from "@/components/objectives/objective-activity-section"
import { businessEvidenceHref, describeBusinessValue, formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"

/** The backend measures objectives over a rolling window (PERIOD_RANGE), not a calendar period. */
const PERIOD_WINDOW: Record<string, string> = { week: "last 7 days", month: "last 30 days", quarter: "last 90 days", year: "last 365 days" }

const STEP_READINESS: Record<string, string> = {
  ready: "Connections ready",
  degraded: "Can run with limits",
  blocked: "Blocked until set up",
}

/** Core `_save_plan` reasons. Anything else is shown as "not recorded", never guessed. */
const REVISION_REASON: Record<string, string> = {
  initial: "First plan",
  scheduled: "Scheduled review",
  provider_unavailable: "A connected provider became unavailable",
}

function revisionReason(reason: string | null): string {
  return (reason && REVISION_REASON[reason]) || "Reason not recorded"
}

/**
 * Core `goals_status_check`: draft, active, paused, completed, cancelled. "completed" is a status
 * someone set, not proof the target was met: only the verified numbers below say that.
 */
const OBJECTIVE_STATUS: Record<string, string> = {
  draft: "Status: Draft. No steps start until you start them.",
  paused: "Status: Paused",
  completed: "Status: Marked complete. The verified numbers below show what was actually reached.",
  cancelled: "Status: Cancelled",
}

function objectiveStatusNote(status: string | null | undefined): string | null {
  if (!status || status === "active") return null
  return OBJECTIVE_STATUS[status] ?? `Status: ${status.replace(/_/g, " ")}`
}

function remainingHint(data: ObjectiveProgress): string {
  if (typeof data.remaining !== "number") return "Unknown until both the target and the verified value are known."
  if (data.remaining === 0) return "The verified value has reached the target."
  return "The gap between the verified value and the target."
}

function attributedValue(data: ObjectiveProgress, primary: ObjectiveProgress["metrics"][number] | null): string {
  const value = data.attributedToObjective?.[data.metricKey]
  return typeof value === "number" && Number.isFinite(value) ? formatBusinessValue(value, primary?.unit, primary?.currency) : "None yet"
}

/** Progress on one objective, measured only on results re-read from the source system. */
export default function ObjectiveProgressPage() {
  const params = useParams<{ objectiveId: string }>()
  const id = params.objectiveId
  // Keyed by workspace so A→B→A switching never shows one workspace's objective in another.
  const [orgId, setOrgId] = useState<string | null | undefined>(undefined)
  useEffect(() => setOrgId(getSelectedOrgFromStorage()?.id ?? null), [])
  const { data, error, mutate } = useSWR(
    id && orgId !== undefined ? `objective-progress:${orgId ?? "default"}:${id}` : null,
    () => objectivesApi.progress(id, orgId),
    { refreshInterval: 60_000 },
  )
  const primary = data?.metrics.find((row) => row.metricKey === data.metricKey) ?? null
  const display = describeBusinessValue(primary, { loading: !data && !error, failed: Boolean(error) })

  return (
    <AppShell title="Objective">
      <div className="mx-auto max-w-5xl space-y-5 pb-8" data-composition="understand">
        <GravitrePageHeader eyebrow="Objective" title={data?.statement ?? "Objective"} icon={<Target className="h-5 w-5" />} />
        <div className="space-y-5 px-[var(--np-page-pad-sm)] sm:px-[var(--np-page-pad)]">
          {data && objectiveStatusNote(data.status) ? <p className={TYPE.meta}>{objectiveStatusNote(data.status)}</p> : null}
          {error ? (
            <div className="space-y-4">
              <Illustration name="moment-error" width={160} />
              <WorkSectionErrorCard title="Could not load this objective" message={error instanceof Error ? error.message : "Unknown error"} onRetry={() => void mutate()} />
            </div>
          ) : !data ? (
            <div role="status" aria-label="Loading objective progress" className="space-y-4">
              <div className="grid gap-4 border-y border-divide py-5 sm:grid-cols-3">
                {[0, 1, 2].map((i) => (
                  <div key={i} className="space-y-2">
                    <Skeleton className="h-3 w-24" />
                    <Skeleton className="h-8 w-32" />
                    <Skeleton className="h-3 w-40" />
                  </div>
                ))}
              </div>
              <Skeleton className="h-24 w-full" />
            </div>
          ) : (
            <>
              <section className="grid gap-4 border-y border-divide py-5 sm:grid-cols-3">
                <div>
                  <p className={TYPE.meta}>Verified in the source system, {PERIOD_WINDOW[data.period] ?? `this ${data.period}`}</p>
                  <p className="text-3xl font-semibold tabular-nums">{display.value}</p>
                  <p className={TYPE.bodyMuted}>{display.hint}</p>
                </div>
                <div>
                  <p className={TYPE.meta}>Target</p>
                  <p className="text-3xl font-semibold tabular-nums">
                    {typeof data.target === "number" ? formatBusinessValue(data.target, primary?.unit, primary?.currency) : "Not set"}
                  </p>
                  <p className={TYPE.bodyMuted}>A target, not a promise.</p>
                </div>
                <div>
                  <p className={TYPE.meta}>Remaining</p>
                  <p className="text-3xl font-semibold tabular-nums">
                    {typeof data.remaining === "number" ? formatBusinessValue(data.remaining, primary?.unit, primary?.currency) : "Unknown"}
                  </p>
                  <p className={TYPE.bodyMuted}>{remainingHint(data)}</p>
                </div>
              </section>
              <section aria-labelledby="objective-evidence" className="grid gap-4 sm:grid-cols-2">
                <h2 id="objective-evidence" className="sr-only">What this objective&rsquo;s work has proven</h2>
                <div>
                  <p className={TYPE.meta}>Confirmed from this objective&rsquo;s Plays</p>
                  <p className="text-2xl font-semibold tabular-nums">{attributedValue(data, primary)}</p>
                  <p className={TYPE.bodyMuted}>Only results the source system re-read count here. The number above is the whole metric, not just this work.</p>
                </div>
                <div>
                  <p className={TYPE.meta}>Done, awaiting confirmation</p>
                  <p className="text-2xl font-semibold tabular-nums">{data.actionsAwaitingVerification}</p>
                  <p className={TYPE.bodyMuted}>
                    {data.actionsAwaitingVerification === 1 ? "Action" : "Actions"} taken that the source system has not confirmed yet. Not counted as progress.
                  </p>
                </div>
              </section>
              <section>
                <h2 className={TYPE.sectionTitle}>Supporting results</h2>
                <ul className="mt-3 divide-y divide-divide">
                  {data.metrics.filter((row) => row.metricKey !== data.metricKey).map((row) => {
                    const value = describeBusinessValue(row)
                    const confirmed = data.attributedToObjective?.[row.metricKey]
                    return (
                      <li key={row.metricKey} className="flex items-center justify-between gap-3 py-3">
                        <Link href={businessEvidenceHref(row.metricKey)} className="font-medium hover:underline">{humanizeMetricKey(row.metricKey)}</Link>
                        <span className="text-right">
                          <span className="tabular-nums">{value.value}</span>
                          {typeof confirmed === "number" && Number.isFinite(confirmed) ? (
                            <span className={`block ${TYPE.meta}`}>{formatBusinessValue(confirmed, row.unit, row.currency)} confirmed from this objective</span>
                          ) : null}
                        </span>
                      </li>
                    )
                  })}
                </ul>
              </section>
              <section>
                <h2 className={TYPE.sectionTitle}>Plan</h2>
                <p className={TYPE.bodyMuted}>Proposed steps. Nothing here has run until it appears in Activity.</p>
                {data.plan.length === 0 ? (
                  <p className={`mt-3 ${TYPE.bodyMuted}`}>No plan steps yet. Gravitre found no Play that can move this metric with your current connections.</p>
                ) : null}
                <ul className="mt-3 divide-y divide-divide">
                  {data.plan.map((step) => (
                    <li key={step.playKey} className="py-3">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <p className="font-medium">{step.name}</p>
                        <p className={TYPE.meta}>
                          {STEP_READINESS[step.status] ?? "Readiness not reported"}
                          {step.movesPrimary ? " · Moves the main number" : " · Supporting"}
                        </p>
                      </div>
                      <p className={TYPE.bodyMuted}>{step.why}</p>
                    </li>
                  ))}
                </ul>
                {data.planHistory.length > 1 ? (
                  <details className="mt-3">
                    <summary className={`cursor-pointer ${TYPE.meta}`}>
                      Plan revised {data.planHistory.length - 1 === 1 ? "once" : `${data.planHistory.length - 1} times`}
                    </summary>
                    <ol className="mt-2 space-y-1">
                      {data.planHistory.map((entry, index) => (
                        <li key={`${entry.revision ?? "unknown"}-${index}`} className={TYPE.bodyMuted}>
                          {typeof entry.revision === "number" ? `Revision ${entry.revision}` : "Revision not numbered"}: {revisionReason(entry.reason)}
                          {index === 0 ? " (current)" : ""}
                        </li>
                      ))}
                    </ol>
                  </details>
                ) : null}
              </section>
              <ObjectivePlanActions
                objectiveId={data.objectiveId}
                orgId={orgId ?? null}
                hasReadyStep={data.plan.some((step) => step.status !== "blocked")}
                onChanged={() => void mutate()}
              />
              <ObjectiveActivitySection
                objectiveId={data.objectiveId}
                orgId={orgId ?? null}
                unit={primary?.unit}
                currency={primary?.currency}
                stepNames={Object.fromEntries(data.plan.map((step) => [step.playKey, step.name]))}
              />
              {data.truthRule ? <p className={`border-t border-divide pt-4 ${TYPE.meta}`}>{data.truthRule}</p> : null}
            </>
          )}
        </div>
      </div>
    </AppShell>
  )
}
