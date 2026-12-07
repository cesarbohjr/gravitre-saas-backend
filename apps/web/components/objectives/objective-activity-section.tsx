"use client"

import Link from "next/link"
import useSWR from "swr"
import { TYPE } from "@/lib/design-system"
import { formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import { loadObjectiveActivity, outcomeClaim, runStatusLabel } from "@/lib/objectives/objective-activity"

type Props = {
  objectiveId: string
  orgId: string | null
  unit?: string | null
  currency?: string | null
  /** Plan step names by playKey, so a run reads like the step the person approved. */
  stepNames?: Record<string, string>
}

function when(iso: string | null): string | null {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

/**
 * Approvals, runs and verified outcomes for this objective (CR-3). Until Core serves those reads,
 * this points to Activity and Approvals instead of inventing anything.
 */
export function ObjectiveActivitySection({ objectiveId, orgId, unit, currency, stepNames }: Props) {
  // Keyed by workspace so a switch never shows another workspace's runs.
  const { data, error, mutate } = useSWR(`objective-activity:${orgId ?? "default"}:${objectiveId}`, () => loadObjectiveActivity(objectiveId, orgId), {
    refreshInterval: 30_000,
  })

  return (
    <section aria-labelledby="objective-activity" className="space-y-4">
      <h2 id="objective-activity" className={TYPE.sectionTitle}>Approvals, runs and results</h2>
      {error ? (
        <p className={TYPE.bodyMuted} role="status">
          Could not load this objective&rsquo;s runs.{" "}
          <button type="button" className="font-medium underline underline-offset-2" onClick={() => void mutate()}>
            Try again
          </button>
        </p>
      ) : !data ? (
        <p className={TYPE.bodyMuted} role="status">Loading runs…</p>
      ) : data.state === "unavailable" ? (
        <p className={TYPE.bodyMuted}>
          Runs started for this objective appear in <Link href="/activity" className="font-medium underline underline-offset-2">Activity</Link>, and decisions waiting on you in{" "}
          <Link href="/approvals" className="font-medium underline underline-offset-2">Approvals</Link>.
        </p>
      ) : (
        <>
          {data.approvals.length > 0 ? (
            <p className="font-medium">
              <Link href="/approvals" className="underline underline-offset-2">
                {data.approvals.length === 1 ? "1 decision is" : `${data.approvals.length} decisions are`} waiting for approval
              </Link>
              <span className={`block ${TYPE.bodyMuted} font-normal`}>Those steps do not run until someone with permission approves them.</span>
            </p>
          ) : null}

          <div>
            <h3 className={TYPE.meta}>Runs</h3>
            {data.runs.length === 0 ? (
              <p className={TYPE.bodyMuted}>No runs yet. Nothing has started for this objective.</p>
            ) : (
              <>
                <ul className="mt-2 divide-y divide-divide">
                  {data.runs.map((run) => (
                    <li key={run.playRunId} className="flex flex-wrap items-baseline justify-between gap-2 py-2">
                      <span className="font-medium">{stepNames?.[run.playKey] ?? humanizeMetricKey(run.playKey)}</span>
                      <span className={TYPE.meta}>
                        {runStatusLabel(run.status)}
                        {when(run.finishedAt ?? run.startedAt) ? ` · ${when(run.finishedAt ?? run.startedAt)}` : ""}
                      </span>
                    </li>
                  ))}
                </ul>
                <p className={TYPE.bodyMuted}>A finished run means the steps ran. It does not mean the objective moved: only verified results count.</p>
              </>
            )}
          </div>

          <div>
            <h3 className={TYPE.meta}>Results</h3>
            {data.outcomes.length === 0 ? (
              <p className={TYPE.bodyMuted}>No results recorded yet.</p>
            ) : (
              <ul className="mt-2 divide-y divide-divide">
                {data.outcomes.map((o) => {
                  const claim = outcomeClaim(o.verificationStatus)
                  return (
                    <li key={o.outcomeId} className="flex flex-wrap items-baseline justify-between gap-2 py-2">
                      <span>
                        <span className="font-medium">{claim.label}</span>
                        {claim.showsValue && when(o.verifiedAt) ? <span className={`block ${TYPE.meta}`}>Checked {when(o.verifiedAt)}</span> : null}
                      </span>
                      <span className="flex items-baseline gap-3">
                        {claim.showsValue && o.value !== null ? <span className="tabular-nums">{formatBusinessValue(o.value, unit, currency)}</span> : null}
                        {o.sourceUrl ? (
                          <a href={o.sourceUrl} target="_blank" rel="noopener noreferrer" className="text-sm font-medium underline underline-offset-2">
                            View in source<span className="sr-only"> (opens in a new tab)</span>
                          </a>
                        ) : null}
                      </span>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  )
}
