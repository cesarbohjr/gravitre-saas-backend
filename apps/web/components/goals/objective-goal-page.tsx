"use client"

import Link from "next/link"
import { useEffect, useId, useMemo, useState } from "react"
import useSWR from "swr"
import { Skeleton } from "@/components/ui/skeleton"
import { AppShell } from "@/components/gravitre/app-shell"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { WsPage } from "@/components/workspace/ws-page"
import { objectivesApi, playsApi, type ObjectiveProgress } from "@/lib/api"
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { ObjectivePlanActions } from "@/components/objectives/objective-plan-actions"
import { activityFromProgress } from "@/lib/objectives/objective-activity"
import { businessEvidenceHref, describeBusinessValue, formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import {
  buildLedger,
  countBy,
  entryBadge,
  filterLedger,
  ledgerComplete,
  nextAction,
  verifiedShare,
  whenLabel,
  type LedgerEntry,
  type LedgerFilter,
  type NextAction,
} from "@/lib/goals/outcome-ledger"
import "@/components/goals/goal-ledger.css"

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

const LEDGER_PAGE = 8
const FILTER_LABEL: Record<LedgerFilter, string> = { all: "All", verified: "Verified", waiting: "Waiting", problems: "Problems" }

type LedgerRead = { results: Record<string, unknown>[]; unread: string[] }

/**
 * Each plan Play's recorded results, pinned to the workspace the page loaded in. A Play whose
 * results can't be read is named, never treated as having none.
 */
async function readResults(keys: string[], orgId: string | null): Promise<LedgerRead> {
  const settled = await Promise.allSettled(keys.map((key) => playsApi.outcomes(key, { orgId, limit: 200 })))
  const results: Record<string, unknown>[] = []
  const unread: string[] = []
  settled.forEach((s, i) => {
    if (s.status === "fulfilled" && Array.isArray(s.value?.outcomes)) results.push(...s.value.outcomes)
    else unread.push(keys[i])
  })
  return { results, unread }
}

function NextStepBody({ action, onStart }: { action: NextAction; onStart: () => void }) {
  if ("href" in action) {
    return (
      <Link href={action.href} className="gv-btn">
        {action.cta}
      </Link>
    )
  }
  if (action.kind === "start" && action.title === "Start the plan") {
    return (
      <button type="button" className="gv-btn" onClick={onStart}>
        Go to the plan
      </button>
    )
  }
  return null
}

/**
 * The one next step. Shown in the rail on wide screens and in the page flow, right after the
 * number, on narrow ones: in flow, it never covers other content. CSS shows one placement.
 */
function NextStepCard({ action, onStart, placement }: { action: NextAction; onStart: () => void; placement: "rail" | "inline" }) {
  const id = useId()
  return (
    <section className="gv-card gl-next" data-placement={placement} aria-labelledby={id}>
      <p className="gl-kicker">Next step</p>
      <h2 id={id}>{action.title}</h2>
      <p className="gl-next-detail">{action.detail}</p>
      <NextStepBody action={action} onStart={onStart} />
    </section>
  )
}

function LedgerSection({ entries, complete, unread, readAll, activityAvailable, playNames }: {
  entries: LedgerEntry[]
  complete: boolean
  unread: string[]
  /** False when no Play's results could be read: an empty list then means "unknown", not "none". */
  readAll: boolean
  activityAvailable: boolean
  playNames: Record<string, string>
}) {
  const [filter, setFilter] = useState<LedgerFilter>("all")
  const [all, setAll] = useState(false)
  const headingId = useId()
  const counts = countBy(entries)
  const shown = filterLedger(entries, filter)
  const visible = all ? shown : shown.slice(0, LEDGER_PAGE)
  return (
    <section id="ledger" aria-labelledby={headingId}>
      <div className="gl-sec-head">
        <h2 id={headingId}>Ledger</h2>
        <p>Only verified entries count toward the goal.</p>
      </div>
      {entries.length > 0 ? (
        <div className="gl-filters" role="group" aria-label="Show ledger entries">
          {(Object.keys(FILTER_LABEL) as LedgerFilter[]).map((f) => (
            <button
              key={f}
              type="button"
              className="gl-filter"
              aria-pressed={filter === f}
              onClick={() => {
                setFilter(f)
                setAll(false)
              }}
            >
              {FILTER_LABEL[f]} <span className="n">{counts[f]}</span>
            </button>
          ))}
        </div>
      ) : null}
      <div className="gv-card">
        {entries.length === 0 && !readAll ? (
          <div className="gl-empty">
            <strong>Couldn&rsquo;t read this goal&rsquo;s results right now.</strong>
            The totals above come from Core. Try again in a moment.
          </div>
        ) : entries.length === 0 ? (
          <div className="gl-empty">
            <strong>Nothing recorded for this goal yet.</strong>
            Results appear here once a Play acts for this goal, and count only after the source system confirms them.
          </div>
        ) : shown.length === 0 ? (
          <div className="gl-empty">No {FILTER_LABEL[filter].toLowerCase()} entries.</div>
        ) : (
          <ol className="gl-list" aria-label={`${FILTER_LABEL[filter]} ledger entries`}>
            {visible.map((e) => (
              <li key={e.id} className="gl-entry" data-kind={e.kind}>
                {e.at ? <time dateTime={e.at}>{whenLabel(e.at)}</time> : <span className="gl-when">{whenLabel(null)}</span>}
                <div className="gl-body">
                  <h3>{e.href ? <Link href={e.href}>{e.title}</Link> : e.title}</h3>
                  <p>{e.detail}</p>
                  {e.sourceUrl ? (
                    <p>
                      <a href={e.sourceUrl} target="_blank" rel="noopener noreferrer">
                        Open the record<span className="sr-only"> (opens in a new tab)</span>
                      </a>
                    </p>
                  ) : null}
                </div>
                <span className="gl-badge" data-kind={e.kind}>
                  {entryBadge(e)}
                </span>
              </li>
            ))}
          </ol>
        )}
      </div>
      {shown.length > LEDGER_PAGE ? (
        <button type="button" className="gl-more" aria-expanded={all} onClick={() => setAll((v) => !v)}>
          {all ? "Show fewer" : `Show ${shown.length - LEDGER_PAGE} more`}
        </button>
      ) : null}
      {unread.length > 0 && (readAll || entries.length > 0) ? (
        <p className="gl-note" role="note">
          Couldn&rsquo;t read results for {unread.map((k) => playNames[k] ?? k).join(", ")}. They may be missing here; the totals above come from Core and are complete.
        </p>
      ) : null}
      {!complete ? (
        <p className="gl-note" role="note">
          Not every verified result is listed. The totals above are Core&rsquo;s complete count; this list shows the most recent results Core returned.
        </p>
      ) : null}
      {!activityAvailable ? (
        <p className="gl-note">
          Runs and approvals for this goal aren&rsquo;t listed here yet. See <Link href="/runs">Runs</Link> and <Link href="/approvals">Approvals</Link>.
        </p>
      ) : null}
    </section>
  )
}

/**
 * A Goal backed by Core's canonical objective: progress measured only on results re-read from the
 * source system. Customers reach it as a Goal (`/goals/[id]`); "objective" stays Core's record.
 */
export function ObjectiveGoalPage({ objectiveId }: { objectiveId: string }) {
  const id = objectiveId
  // Keyed by workspace so A→B→A switching never shows one workspace's objective in another.
  const [orgId, setOrgId] = useState<string | null | undefined>(undefined)
  useEffect(() => setOrgId(getSelectedOrgFromStorage()?.id ?? null), [])
  const { data, error, mutate } = useSWR(
    id && orgId !== undefined ? `objective-progress:${orgId ?? "default"}:${id}` : null,
    () => objectivesApi.progress(id, orgId),
    { refreshInterval: 60_000 },
  )
  const planKeys = useMemo(() => (data?.plan ?? []).map((s) => s.playKey).sort(), [data?.plan])
  const ledgerRead = useSWR(
    data && orgId !== undefined && planKeys.length ? `goal-ledger:${orgId ?? "default"}:${id}:${planKeys.join(",")}` : null,
    () => readResults(planKeys, orgId ?? null),
    { refreshInterval: 60_000 },
  )
  const primary = data?.metrics.find((row) => row.metricKey === data.metricKey) ?? null
  const display = describeBusinessValue(primary, { loading: !data && !error, failed: Boolean(error) })
  const playNames = useMemo(() => Object.fromEntries((data?.plan ?? []).map((s) => [s.playKey, s.name])), [data?.plan])
  const activity = useMemo(() => activityFromProgress(data?.activity), [data?.activity])
  const read: LedgerRead | undefined = ledgerRead.data && Array.isArray(ledgerRead.data.results) ? ledgerRead.data : undefined
  const entries = useMemo(
    () => (data ? buildLedger({ objectiveId: id, results: read?.results ?? [], activity, playNames }) : []),
    [data, id, read, activity, playNames],
  )
  const action = data ? nextAction({ progress: data, entries, activity }) : null
  const share = data ? verifiedShare(data) : null
  const verifiedByPlay = useMemo(() => {
    const out: Record<string, number> = {}
    for (const e of entries) if (e.kind === "verified" && e.playKey) out[e.playKey] = (out[e.playKey] ?? 0) + 1
    return out
  }, [entries])
  const goToPlan = () => document.getElementById("plan-actions")?.scrollIntoView({ behavior: "smooth", block: "center" })
  const unit = primary?.unit
  const currency = primary?.currency
  const windowLabel = data ? (PERIOD_WINDOW[data.period] ?? `this ${data.period}`) : ""

  return (
    <AppShell title={data?.statement ?? "Goal"}>
      <WsPage>
        <div className="gl" data-composition="understand">
          <nav aria-label="Breadcrumb" className="gl-crumb">
            <Link href="/goals">Goals</Link>
            <span aria-hidden>/</span>
            <span>{data ? humanizeMetricKey(data.metricKey) : "Goal"}</span>
          </nav>
          <h1 className="gl-title">{data?.statement ?? "Goal"}</h1>
          {data && objectiveStatusNote(data.status) ? <p className="gl-status">{objectiveStatusNote(data.status)}</p> : null}

          {error ? (
            <div className="gl-grid">
              <div className="gl-main">
                <Illustration name="moment-error" width={160} />
                <WorkSectionErrorCard title="Could not load this goal" message={error instanceof Error ? error.message : "Unknown error"} onRetry={() => void mutate()} />
              </div>
            </div>
          ) : !data ? (
            <div role="status" aria-label="Loading goal progress" className="gl-grid">
              <div className="gl-main">
                <div className="gv-card gl-hero">
                  <Skeleton className="h-14 w-40" />
                  <Skeleton className="mt-5 h-3 w-full" />
                </div>
                <Skeleton className="h-48 w-full" />
              </div>
            </div>
          ) : (
            <div className="gl-grid">
              <div className="gl-main">
                <section className="gv-card gl-hero" aria-labelledby="goal-number">
                  <h2 id="goal-number" className="sr-only">
                    Verified progress
                  </h2>
                  <div className="gl-hero-top">
                    <div>
                      <p className="gl-num">
                        <strong>{display.value}</strong>
                        {typeof data.target === "number" ? <span>of {formatBusinessValue(data.target, unit, currency)}</span> : null}
                      </p>
                      <p className="gl-measure">
                        {humanizeMetricKey(data.metricKey)}, verified in the source system, {windowLabel}
                      </p>
                    </div>
                    <dl className="gl-stats">
                      <div>
                        <dt>Remaining</dt>
                        <dd>{typeof data.remaining === "number" ? formatBusinessValue(data.remaining, unit, currency) : "Unknown"}</dd>
                      </div>
                      <div>
                        <dt>Confirmed from this goal&rsquo;s Plays</dt>
                        <dd>{attributedValue(data, primary)}</dd>
                      </div>
                      <div>
                        <dt>Done, awaiting confirmation</dt>
                        <dd>{data.actionsAwaitingVerification}</dd>
                      </div>
                    </dl>
                  </div>
                  {share !== null ? (
                    <div
                      className="gl-bar"
                      role="meter"
                      aria-label="Verified progress toward the target"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={Math.round(share * 100)}
                      aria-valuetext={`${display.value} of ${formatBusinessValue(data.target as number, unit, currency)} verified`}
                    >
                      <span style={{ width: `${share * 100}%` }} />
                    </div>
                  ) : null}
                  <p className="gl-hint">
                    {remainingHint(data)} Actions awaiting confirmation aren&rsquo;t counted as progress. A target, not a promise.
                  </p>
                </section>

                {action ? <NextStepCard action={action} onStart={goToPlan} placement="inline" /> : null}

                <ul className="gl-jump" aria-label="On this page">
                  <li>
                    <a href="#ledger">Ledger</a>
                  </li>
                  <li>
                    <a href="#plan">Plan</a>
                  </li>
                  <li>
                    <a href="#why">Details</a>
                  </li>
                </ul>

                <LedgerSection
                  entries={entries}
                  complete={ledgerComplete(entries, data)}
                  unread={read?.unread ?? []}
                  readAll={!read || read.unread.length < planKeys.length}
                  activityAvailable={activity.state === "available"}
                  playNames={playNames}
                />

                <section id="plan" aria-labelledby="goal-plan">
                  <div className="gl-sec-head">
                    <h2 id="goal-plan">Plan</h2>
                    <p>Proposed steps. Nothing here has run until it appears in the ledger.</p>
                  </div>
                  <div className="gv-card">
                    {data.plan.length === 0 ? (
                      <div className="gl-empty">No plan steps yet. Gravitre found no Play that can move this metric with your current connections.</div>
                    ) : (
                      <ul className="gl-list">
                        {data.plan.map((step) => (
                          <li key={step.playKey} className="gl-step">
                            <div>
                              <h3>
                                <Link href={`/plays/${encodeURIComponent(step.playKey)}`}>{step.name}</Link>
                              </h3>
                              <p>
                                {STEP_READINESS[step.status] ?? "Readiness not reported"}
                                {step.movesPrimary ? " · Moves the main number" : " · Supporting"}
                              </p>
                              {step.why ? <p>{step.why}</p> : null}
                            </div>
                            <span className="gl-step-n">{verifiedByPlay[step.playKey] ? `${verifiedByPlay[step.playKey]} verified` : "None verified yet"}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  {data.planHistory.length > 1 ? (
                    <details className="gl-revisions">
                      <summary>Plan revised {data.planHistory.length - 1 === 1 ? "once" : `${data.planHistory.length - 1} times`}</summary>
                      <ol>
                        {data.planHistory.map((entry, index) => (
                          <li key={`${entry.revision ?? "unknown"}-${index}`}>
                            {typeof entry.revision === "number" ? `Revision ${entry.revision}` : "Revision not numbered"}: {revisionReason(entry.reason)}
                            {index === 0 ? " (current)" : ""}
                          </li>
                        ))}
                      </ol>
                    </details>
                  ) : null}
                  <div id="plan-actions" className="mt-4">
                    <ObjectivePlanActions
                      objectiveId={data.objectiveId}
                      orgId={orgId ?? null}
                      hasReadyStep={data.plan.some((step) => step.status !== "blocked")}
                      onChanged={() => {
                        void mutate()
                        void ledgerRead.mutate()
                      }}
                    />
                  </div>
                </section>

                {data.metrics.some((row) => row.metricKey !== data.metricKey) ? (
                  <section aria-labelledby="goal-supporting">
                    <div className="gl-sec-head">
                      <h2 id="goal-supporting">Supporting results</h2>
                    </div>
                    <div className="gv-card">
                      <ul className="gl-list">
                        {data.metrics
                          .filter((row) => row.metricKey !== data.metricKey)
                          .map((row) => {
                            const value = describeBusinessValue(row)
                            const confirmed = data.attributedToObjective?.[row.metricKey]
                            return (
                              <li key={row.metricKey} className="gl-step">
                                <h3>
                                  <Link href={businessEvidenceHref(row.metricKey)}>{humanizeMetricKey(row.metricKey)}</Link>
                                </h3>
                                <span className="gl-step-n">
                                  {value.value}
                                  {typeof confirmed === "number" && Number.isFinite(confirmed) ? (
                                    <span className="block">{formatBusinessValue(confirmed, row.unit, row.currency)} confirmed from this goal</span>
                                  ) : null}
                                </span>
                              </li>
                            )
                          })}
                      </ul>
                    </div>
                  </section>
                ) : null}
              </div>

              <div className="gl-rail" id="why">
                {action ? <NextStepCard action={action} onStart={goToPlan} placement="rail" /> : null}
                <section className="gv-card gl-why" aria-labelledby="goal-counted">
                  <h2 id="goal-counted">How this is counted</h2>
                  <p>
                    {humanizeMetricKey(data.metricKey)} over the {windowLabel}, read from the source system. A run that finishes is not a result; an
                    action counts only once the source system shows the change.
                  </p>
                  {data.truthRule ? <p>{data.truthRule}</p> : null}
                </section>
                <section className="gv-card gl-why" aria-labelledby="goal-evidence">
                  <h2 id="goal-evidence">Evidence</h2>
                  <p>What Nexus found in your connected systems, and how confident it is.</p>
                  <p>
                    <Link href="/intelligence">Open the evidence in Nexus</Link>
                  </p>
                </section>
              </div>
            </div>
          )}
        </div>
      </WsPage>
    </AppShell>
  )
}
