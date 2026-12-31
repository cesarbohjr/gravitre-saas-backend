"use client"

import Link from "next/link"
import { useEffect, useId, useMemo, useRef, useState } from "react"
import { TICKET_STATUS_ACTION, ticketStatusChange } from "@/lib/planned-change"
import useSWR from "swr"
import { Skeleton } from "@/components/ui/skeleton"
import { AppShell } from "@/components/gravitre/app-shell"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { describeGoalLoadError, goalAccessRefused } from "@/lib/goals/goal-load-error"
import { Illustration } from "@/components/gravitre/illustration"
import { WsPage } from "@/components/workspace/ws-page"
import { ObjectivePlanActions } from "@/components/goals/objective-plan-actions"
import { ObjectiveTicketInput } from "@/components/goals/objective-ticket-input"
import { ObjectiveResearchAction } from "@/components/goals/objective-research-action"
import { objectivesApi, type ObjectiveProgress } from "@/lib/api"
import { NOT_VERIFIED, objectiveMeasurement, objectiveScopeLabel, researchRequiresReview } from "@/lib/goals/objective-measurement"
import { useActiveWorkspaceScope, useApprovalWorkspace } from "@/lib/use-approval-workspace"
import { businessEvidenceHref, describeBusinessValue, formatBusinessValue, humanizeMetricKey } from "@/lib/dashboard/business-kpis"
import {
  attributedValue,
  buildLedger,
  countBy,
  currentShare,
  filterLedger,
  INCOMPLETE_LABEL,
  LEDGER_FILTERS,
  decisionHref,
  ledgerNotes,
  nextAction,
  STOP_TITLE,
  someoneElseDecides,
  whenLabel,
  type AttributedValue,
  type LedgerFilter,
  type LedgerRun,
  type NextAction,
} from "@/lib/goals/outcome-ledger"
import { lastVerifiedLine, runTrace } from "@/lib/goals/outcome-trace"
import { measurementStatus } from "@/lib/goals/measurement-status"
import { WsArt } from "@/components/workspace/ws-art"
import { SupportReference } from "@/components/gravitre/support-reference"
import { plainLabel } from "@/lib/display-names"
import "@/components/goals/goal-ledger.css"

/** Core measures over a rolling window (PERIOD_RANGE), not a calendar period. */
const PERIOD_WINDOW: Record<string, string> = { week: "last 7 days", month: "last 30 days", quarter: "last 90 days", year: "last 365 days" }

/** Core plan step status (`objective_capability_composer`): ready, degraded, blocked. */
const STEP_READINESS: Record<string, string> = {
  ready: "Ready",
  degraded: "Can run with limits",
  blocked: "Needs a connection",
}

/** How a step relates to the goal's number. An action that can't prove the result says so. */
function stepRole(step: ObjectiveProgress["plan"][number]): string {
  if (step.measurementEligibility === "advisory") return "Advice only. It can’t change this goal’s number."
  if (step.measurementEligibility === "receipt_required") return "Counts only after its result is verified"
  if (step.measurementEligibility === "supporting") return "Supports this goal. Its results aren’t counted here."
  return step.movesPrimary ? "Works on this goal directly" : "Supports this goal"
}

/** Core `_save_plan` reasons. Anything else reads "not recorded", never guessed. */
const REVISION_REASON: Record<string, string> = {
  initial: "First plan",
  confirmed_capability_input: "The ticket to change was confirmed",
  scheduled: "Scheduled review",
  confirmed_in_run_research_target: "A reviewer confirmed the proposed target",
  behind_target: "Verified progress fell behind the target pace",
  target_missed: "Verified results fell short at the end of the measurement window",
  behind_proposed_target: "Verified progress fell behind the proposed target",
  proposed_target_missed: "Verified results fell short of the proposed target",
  verified_evidence_order: "Verified outcomes changed the order of the recommended Plays",
  provider_unavailable: "A connected provider became unavailable",
  legacy_promotion: "Made measurable from an earlier goal",
  // Core's scheduled review (objective_capability_composer). None of these says the plan caused the
  // result or that the target was met: a dated verdict is saved whether the window closed short or met.
  below_target: "Verified progress was below the target",
  verified_strategy_change: "Verified outcomes from comparable Plays changed the recommended order",
  dated_outcome_verdict: "The measurement window closed and its verified result was recorded",
}

/** Core `goals_status_check`. "completed" is a status someone set, not proof the target was met. */
const OBJECTIVE_STATUS: Record<string, string> = {
  draft: "Nothing starts until you start it.",
  completed: "The verified numbers below show what was reached.",
}

function objectiveStatusNote(status: string | null | undefined): string | null {
  if (!status || status === "active") return null
  return OBJECTIVE_STATUS[status] ?? null
}

/**
 * Core's verified total. An incomplete total is shown as such, never as a bound: measurements are
 * signed, so missing ones could raise or lower it. A measured 0 is 0; no total is not verified yet.
 */
function confirmedText(value: AttributedValue, unit?: string | null, currency?: string | null): string {
  if (value.state === "unknown") return NOT_VERIFIED
  if (unit === "currency" && !currency) return "Currency not known"
  const text = formatBusinessValue(value.value, unit, currency)
  return value.state === "partial" ? `${text} · ${INCOMPLETE_LABEL}` : text
}

/** What happened with a run, in a few words. It is the row's only status. */
function runStatus(run: LedgerRun): string {
  if (run.repeatedReceipt) return "Same result as a newer run"
  if (run.stopReason) return STOP_TITLE[run.stopReason.reason]
  switch (run.kind) {
    case "verified": {
      // Counted by receipt: several outcomes on one receipt are one confirmed write.
      const writes = new Set(run.effects.filter((e) => e.result === "success").map((e) => e.receiptId)).size
      return writes === 1 ? "Verified" : `${writes} results verified`
    }
    case "verified_failure":
      return "Didn’t succeed"
    case "evidence_unavailable":
      return "Run finished. Not verified yet"
    case "approval":
      if (run.viewerCanApprove === false) return "Waiting for an approver"
      if (run.viewerCanApprove === null) return "Waiting for a decision"
      return run.pendingApprovalIds.length > 1 ? `${run.pendingApprovalIds.length} decisions waiting on you` : "Waiting on you"
    case "on_app":
      return "Waiting on the connected app"
    case "queued":
      return "Queued"
    case "awaiting":
      return "Checking the result"
    case "run_finished":
      return "Run finished. No confirmed change"
    case "failed":
      return "Failed"
    case "interrupted":
      return "Stopped partway"
    case "inconclusive":
      return "Change not confirmed"
    case "paused":
      return "Paused"
    case "flagged":
      return "Held for review"
    case "cancelled":
      return "Cancelled"
    case "declined":
      return "Declined"
    default:
      return "Running"
  }
}

/** What the person needs to know beyond the status and the steps below it. Null when those say it all. */
function runDetail(run: LedgerRun): string | null {
  if (run.stopReason) return run.stopReason.message
  switch (run.kind) {
    case "verified": {
      const failed = run.effects.filter((e) => e.result === "failure").length
      return failed > 0 ? `${failed} more didn’t succeed and ${failed === 1 ? "isn’t" : "aren’t"} counted.` : null
    }
    case "failed":
    case "inconclusive":
      return "Gravitre doesn't retry it on its own."
    case "interrupted":
      return "Some steps ran before it stopped. Gravitre doesn't retry it on its own."
    case "paused":
      return "Nothing more happens while it's paused."
    case "flagged":
      return "Nothing more happens until someone reviews it."
    case "approval":
      if (run.viewerCanApprove === true)
        return run.pendingApprovalIds.length > 0 ? "Nothing changes until you approve." : "Nothing changes until it's approved. Open the run to see the decision."
      return run.viewerCanApprove === false ? someoneElseDecides([run]) : "Nothing changes until it's approved."
    default:
      return null
  }
}

/** Newest verification time on a run, the only time Core gives for a linked run. */
function runTime(run: LedgerRun): string | null {
  return run.effects[0]?.verifiedAt ?? null
}

function NextStepBody({ action, onStart }: { action: NextAction; onStart: () => void }) {
  if ("href" in action) {
    return (
      <Link href={action.href} className="gv-btn">
        {action.cta}
      </Link>
    )
  }
  if (action.kind === "start" && action.cta) {
    return (
      <button type="button" className="gv-btn" onClick={onStart}>
        {action.cta}
      </button>
    )
  }
  return null
}

/** One next step: in the rail on wide screens, before the numbers on narrow ones. */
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

const LEDGER_PAGE = 8

function LedgerSection({ runs, available, notes, nameOf }: { runs: LedgerRun[]; available: boolean; notes: string[]; nameOf: (run: LedgerRun) => { name: string; play: string | null } }) {
  const [filter, setFilter] = useState<LedgerFilter>("all")
  const [all, setAll] = useState(false)
  const headingId = useId()
  const counts = countBy(runs)
  const shown = filterLedger(runs, filter)
  const visible = all ? shown : shown.slice(0, LEDGER_PAGE)
  return (
    <section id="ledger" aria-labelledby={headingId}>
     <div className="gv-card gl-card">
      <div className="gl-sec-head gl-band">
        <h2 id={headingId}>Runs</h2>
      </div>
      {runs.length > 0 ? (
        <div className="gl-filters" role="group" aria-label="Show runs">
          {(Object.keys(LEDGER_FILTERS) as LedgerFilter[]).map((f) => (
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
              {LEDGER_FILTERS[f]} <span className="n">{counts[f]}</span>
            </button>
          ))}
        </div>
      ) : null}
      <div>
        {!available ? (
          <div className="gl-empty">
            <strong>Couldn&rsquo;t read this goal&rsquo;s runs right now.</strong>
            Try again in a moment.
          </div>
        ) : runs.length === 0 ? (
          <div className="gl-empty">
            <strong>No runs for this goal yet.</strong>
            Start the plan below and its runs appear here.
          </div>
        ) : shown.length === 0 ? (
          <div className="gl-empty">No runs here.</div>
        ) : (
          <ol className="gl-list" aria-label="Runs for this goal">
            {visible.map((run) => {
              const at = runTime(run)
              const href = run.kind === "approval" && run.viewerCanApprove === true && run.pendingApprovalIds.length > 0 ? decisionHref(run) : run.href
              const detail = runDetail(run)
              const { name, play } = nameOf(run)
              const statusId = `${headingId}-${run.runId}`
              return (
                <li key={run.runId} className="gl-entry" data-kind={run.kind}>
                  <div className="gl-body">
                    <h3>
                      <Link href={href} aria-describedby={statusId}>{name}</Link>
                    </h3>
                    {play || at ? (
                      <p className="gl-meta">
                        {play}
                        {play && at ? " · " : null}
                        {at ? <time dateTime={at}>{whenLabel(at)}</time> : null}
                      </p>
                    ) : null}
                    {detail ? <p>{detail}</p> : null}
                    <ol className="gl-trace" aria-label="What happened with this run">
                      {runTrace(run).map((step) => (
                        <li key={step.key} data-state={step.state}>
                          <span className="gl-trace-k">{step.label}</span> <span className="gl-trace-v">{step.text}</span>
                        </li>
                      ))}
                    </ol>
                    {run.kind === "approval" && href !== run.href ? (
                      <p>
                        <Link href={run.href}>Open the run</Link>
                      </p>
                    ) : null}
                  </div>
                  <span id={statusId} className="gl-badge" data-kind={run.kind}>
                    {runStatus(run)}
                  </span>
                </li>
              )
            })}
          </ol>
        )}
      </div>
     </div>
      {shown.length > LEDGER_PAGE ? (
        <button type="button" className="gl-more" aria-expanded={all} onClick={() => setAll((v) => !v)}>
          {all ? "Show fewer" : `Show ${shown.length - LEDGER_PAGE} more`}
        </button>
      ) : null}
      {available
        ? notes.map((note) => (
            <p key={note} className="gl-note" role="note">
              {note}
            </p>
          ))
        : null}
    </section>
  )
}

/**
 * A Goal backed by Core's canonical objective. Customers reach it as a Goal (`/goals/[id]`); the
 * objective stays Core's record. Every read and write is pinned to the signed-in user's active
 * workspace and environment, so switching never shows one workspace's goal in another.
 */
export function ObjectiveGoalPage({ goalId }: { goalId: string }) {
  const { identity } = useApprovalWorkspace()
  const { scope } = useActiveWorkspaceScope(identity)
  const { data: loaded, error, mutate } = useSWR(
    identity && scope ? (["objective-progress", identity.userId, identity.workspace, goalId] as const) : null,
    () => objectivesApi.progress(goalId, scope),
    { refreshInterval: 60_000, keepPreviousData: false },
  )
  const data = goalAccessRefused(error) ? undefined : loaded
  // Arriving from "Save this goal": say so once, and put focus on the title so the keyboard starts here.
  const titleRef = useRef<HTMLHeadingElement | null>(null)
  const [justSaved, setJustSaved] = useState(false)
  const isLoaded = Boolean(data)
  useEffect(() => {
    if (!isLoaded || new URLSearchParams(window.location.search).get("saved") !== "1") return
    window.history.replaceState(window.history.state, "", window.location.pathname)
    setJustSaved(true)
    titleRef.current?.focus()
  }, [isLoaded])
  const primary = data?.metrics.find((row) => row.metricKey === data.metricKey) ?? null
  const display = objectiveMeasurement(data, primary, Boolean(error))
  const runs = useMemo(() => buildLedger(data?.linkedRecords), [data?.linkedRecords])
  const available = data?.linkedRecords?.status === "available"
  const notes = data ? ledgerNotes(data, runs) : []
  const researchReview = data ? researchRequiresReview(data) : false
  const action = data ? researchReview ? { kind: "define" as const, title: "Review this goal", detail: "Its target needs your review. Nothing new can start until then." } : nextAction({ progress: data, runs }) : null
  const share = data ? currentShare(data) : null
  const confirmed = data ? attributedValue(data, data.metricKey) : null
  const measures = data ? measurementStatus(data) : null
  // Focus moves with the scroll, so the next Tab lands on the plan's own controls.
  const goToPlan = () => {
    const plan = document.getElementById("plan-actions")
    plan?.scrollIntoView({ behavior: "smooth", block: "start" })
    plan?.focus({ preventScroll: true })
  }
  // Core starts a saved plan once. After that, another change needs a new plan.
  const alreadyStarted = Boolean(data?.revisionId && runs.some((r) => r.planRevisionId === data.revisionId))
  // The Play this plan would start next, when that's certain. Core runs one at a time per Play.
  const readySteps = data?.plan.filter((step) => step.status === "ready" && step.measurementEligibility !== "advisory") ?? []
  const nextPlay = data?.confirmedInput?.playKey ?? (readySteps.length === 1 ? readySteps[0].playKey : null)
  const openRun = runs.find((r) => ["approval", "queued", "in_progress", "on_app", "awaiting", "paused"].includes(r.kind)) ?? null
  const needsTicket = data && !data.confirmedInput && data.planHistory?.[0]?.reason !== "confirmed_capability_input"
    ? data.plan.find((s) => s.status === "ready" && Object.values(s.capabilityActions ?? {}).includes(TICKET_STATUS_ACTION))?.name ?? null : null
  const change = data?.confirmedInput ? ticketStatusChange(data.confirmedInput.action, data.confirmedInput.ticketId, data.confirmedInput.status) : null
  const unit = primary?.unit
  const currency = data?.currentCurrency ?? (data?.targetWindow ? null : primary?.currency)
  const targetCurrency = unit === "currency" ? data?.targetCurrency : currency
  const creditedCurrency = unit === "currency" ? data?.attributedCurrencies?.[data?.metricKey ?? ""] : currency
  const targetText = typeof data?.target === "number" ? (unit === "currency" && !targetCurrency ? `${formatBusinessValue(data.target, unit)} (currency not known)` : formatBusinessValue(data.target, unit, targetCurrency)) : ""
  const measured = display.state === "verified"
  const targetLabel = !measured || unit === "currency" && (!targetCurrency || targetCurrency !== currency) ? "target" : "of"
  const windowLabel = data ? objectiveScopeLabel(data, PERIOD_WINDOW[data.period] ?? `this ${data.period}`) : ""
  const fresh = !data ? null
    : data.targetWindow ? display.hint || null
    : primary?.latestVerifiedAt || measured ? lastVerifiedLine(primary?.latestVerifiedAt, measured) : null
  const currencyMismatch = Boolean(data && measured && typeof data.target === "number" && typeof data.remaining !== "number"
    && data.currentCurrency !== undefined && (!data.currentCurrency || data.currentCurrency !== data.targetCurrency))
  /** The change a run asks for when it's known, else its Play. Never an id. */
  const nameOf = (run: LedgerRun) => {
    const play = data?.plan.find((step) => step.playKey === run.playKey)?.name ?? plainLabel(run.playKey, "")
    const asked = change && run.planRevisionId === data?.revisionId && run.playKey === data?.confirmedInput?.playKey ? change : null
    return asked ? { name: asked, play: play || null } : { name: play || "Run", play: null }
  }
  const statusNote = data ? objectiveStatusNote(data.status) : null
  const problem = error ? describeGoalLoadError(error) : null
  // One persistent polite region: it stays mounted from loading to the outcome, so the change is announced
  // (a region that is removed announces nothing). Text only; focus never moves.
  const announcement = error && !data
    ? "Could not load this goal."
    : !data
      ? "Loading goal progress"
      : [
          `Goal progress loaded: ${display.value}${typeof data.target === "number" ? `${measured ? "" : ","} ${targetLabel} ${targetText}` : ""}.`,
          action ? `Next step: ${action.title}.` : "",
        ].filter(Boolean).join(" ")

  return (
    <AppShell title={data?.statement ?? "Goal"}>
      <WsPage>
        <div className="gl" data-composition="understand">
          <div className="gv-card gl-hero">
            <WsArt src="/illustrations/moment-milestone.svg" className="gl-hero-art" />
            <div className="gl-hero-body">
              <div className="gl-hero-top">
                <nav aria-label="Breadcrumb" className="gl-crumb">
                  <Link href="/goals">Goals</Link>
                </nav>
                <span className="gv-eyebrow">Goal</span>
              </div>
              <h1 className="gl-title" ref={titleRef} tabIndex={-1}>{data?.statement ?? "Goal"}</h1>
              {data ? (
                <p className="gl-pills">
                  {data.status ? (
                    <span className="gv-pill" data-status={data.status}>
                      <span className="gl-pill-dot" aria-hidden />
                      {data.status === "completed" ? "Marked complete" : plainLabel(data.status)}
                    </span>
                  ) : null}
                  <span className="gv-pill">{windowLabel.charAt(0).toUpperCase() + windowLabel.slice(1)}</span>
                </p>
              ) : null}
              {justSaved ? <p className="gl-status">Goal saved. Nothing has started yet.</p> : null}
              {statusNote ? <p className="gl-status">{statusNote}</p> : null}
              {/* Phones: the decision comes before the numbers and the picture. */}
              {action ? <NextStepCard action={action} onStart={goToPlan} placement="inline" /> : null}
              {data ? (
<section className="gl-progress" aria-labelledby="goal-number">
                  <h2 id="goal-number" className="sr-only">
                    Progress
                  </h2>
                  <div className="gl-measured">
                    <div>
                      <p className="gl-num" data-measured={measured}>
                        <strong>{display.value}</strong>
                        {typeof data.target === "number" ? <span>{targetLabel} {targetText}</span> : null}
                      </p>
                      <p className="gl-measure">
                        {humanizeMetricKey(data.metricKey)}
                      </p>
                      {fresh ? <p className="gl-measure gl-fresh">{fresh}</p> : null}
                    </div>
                    <dl className="gl-stats">
                      {typeof data.remaining === "number" ? (
                        <div>
                          <dt>Remaining</dt>
                          <dd>{formatBusinessValue(data.remaining, unit, currency)}</dd>
                        </div>
                      ) : null}
                      {/* Said once: with no verified number above, a second "not verified" adds nothing. */}
                      {confirmed && (confirmed.state !== "unknown" || measured) ? (
                        <div>
                          <dt>From this goal&rsquo;s runs</dt>
                          <dd>{confirmedText(confirmed, unit, creditedCurrency)}</dd>
                        </div>
                      ) : null}
                      {/* Separate states (Core 907b6b3c1): never added together. */}
                      <div>
                        <dt>{measures?.pendingUnit === "measurement" ? "Results still being confirmed" : "Actions still being confirmed"}</dt>
                        <dd>{measures?.pending ?? 0}</dd>
                      </div>
                      {measures?.closedWithoutCredit != null ? (
                        <div>
                          <dt>Closed, not counted</dt>
                          <dd>{measures.closedWithoutCredit}</dd>
                        </div>
                      ) : null}
                    </dl>
                  </div>
                  {share !== null && typeof data.target === "number" ? (
                    <div
                      className="gl-bar"
                      role="meter"
                      aria-label="Verified progress toward the target"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={Math.round(share * 100)}
                      aria-valuetext={`${display.value} ${targetLabel} ${targetText}`}
                    >
                      <span style={{ width: `${share * 100}%` }} />
                    </div>
                  ) : null}
                  {currencyMismatch ? <p className="gl-hint">The target and the verified value use different currencies, so Gravitre can’t work out what’s left.</p> : null}
                </section>
              ) : null}
            </div>
          </div>
          <p role="status" aria-live="polite" aria-atomic="true" className="sr-only" data-testid="goal-announcer">
            {announcement}
          </p>

          {error && !data ? (
            <div className="gl-grid">
              <div className="gl-main">
                <Illustration name="moment-error" width={160} />
                <div data-testid="goal-load-error" data-error-status={problem?.status ?? undefined}>
                  <WorkSectionErrorCard title={problem?.title} message={problem?.message} onRetry={problem?.retry ? () => void mutate() : undefined} />
                </div>
              </div>
            </div>
          ) : !data ? (
            <div aria-busy="true" role="img" aria-label="Loading goal progress" className="gl-grid">
              <div className="gl-main">
                <Skeleton className="h-14 w-40" />
                <Skeleton className="h-48 w-full" />
              </div>
            </div>
          ) : (
            <div className="gl-grid">
              <div className="gl-main">
                {error ? (
                  <WorkSectionErrorCard title="Could not refresh this goal" message="These are the last numbers Gravitre read. Try again for the latest." onRetry={() => void mutate()} />
                ) : null}
                <ul className="gl-jump" aria-label="On this page">
                  <li>
                    <a href="#ledger">Runs</a>
                  </li>
                  <li>
                    <a href="#plan">Plan</a>
                  </li>
                  <li>
                    <a href="#why">Details</a>
                  </li>
                </ul>

                <LedgerSection runs={runs} available={available} notes={notes} nameOf={nameOf} />

                <section id="plan" aria-labelledby="goal-plan">
                  <div className="gv-card gl-card">
                  <div className="gl-sec-head gl-band">
                    <h2 id="goal-plan">Plan</h2>
                    <p>Each step is a Play: a ready-made job Gravitre can run.</p>
                  </div>
                  <div>
                    {data.plan.length === 0 ? (
                      <div className="gl-empty">No plan steps yet. Gravitre found no Play for this goal with your current connections.</div>
                    ) : (
                      <ul className="gl-list">
                        {data.plan.map((step, index) => (
                          <li key={`${index}-${step.playKey}`} className="gl-step">
                            <div>
                              <h3>
                                <Link href={`/plays/${encodeURIComponent(step.playKey)}`}>{step.name}</Link>
                              </h3>
                              {step.why ? <p>{step.why}</p> : null}
                              <p className="gl-step-role">
                                {[STEP_READINESS[step.status], stepRole(step)].filter(Boolean).join(" · ")}
                              </p>
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  </div>
                  {data.planHistory.length > 1 ? (
                    <details className="gl-revisions">
                      <summary>Plan revised {data.planHistory.length - 1 === 1 ? "once" : `${data.planHistory.length - 1} times`}</summary>
                      <ol>
                        {data.planHistory.map((entry, index) => (
                          <li key={`${entry.revision ?? "unknown"}-${index}`}>
                            {typeof entry.revision === "number" ? `Revision ${entry.revision}` : "Revision not numbered"}:{" "}
                            {(index === 0 && entry.explanation) ||
                              (entry.reason && REVISION_REASON[entry.reason]) || "Reason not recorded"}
                            {index === 0 ? " (current)" : ""}
                          </li>
                        ))}
                      </ol>
                    </details>
                  ) : null}
                  <div id="plan-actions" className="mt-4 outline-none" tabIndex={-1}>
                    {!researchReview ? <ObjectiveTicketInput key={`ticket-${data.objectiveId}`} waitingRunHref={runs.find((r) => r.kind === "approval" && !r.planChanged)?.href} progress={data} scope={scope} onChanged={() => void mutate()} /> : null}
                    {researchReview ? <ObjectiveResearchAction progress={data} scope={scope} onChanged={() => void mutate()} /> : <ObjectivePlanActions
                      key={JSON.stringify([identity?.userId, identity?.workspace, data.objectiveId, data.revisionId])}
                      choices={data.plan.flatMap(step => {
                        const decisionId = data.singlePlayDecisions?.[step.playKey]
                        return typeof decisionId === "string" && decisionId && data.revisionId && step.status === "ready"
                          ? [{ name: step.name, playKey: step.playKey, revisionId: data.revisionId, decisionId }] : []
                      })}
                      objectiveId={data.objectiveId}
                      revisionId={data.revisionId}
                      prepared={data.planHistory?.[0]?.reason === "confirmed_capability_input"}
                      strategyReviewRequired={data.strategyReviewRequired}
                      scope={scope}
                      hasReadyStep={readySteps.length > 0}
                      change={change}
                      needsTicket={needsTicket}
                      needsTicketBlocks={readySteps.length === 1 && readySteps[0].name === needsTicket}
                      alreadyStarted={alreadyStarted}
                      priorRun={openRun ? { href: openRun.href, open: true, outdated: openRun.planChanged, blocks: Boolean(nextPlay) && openRun.playKey === nextPlay } : runs[0] ? { href: runs[0].href, open: false } : null}
                      onChanged={() => void mutate()}
                    />}
                  </div>
                </section>

                {data.metrics.some((row) => row.metricKey !== data.metricKey) ? (
                  <section aria-labelledby="goal-supporting">
                    <div className="gv-card gl-card">
                    <div className="gl-sec-head gl-band">
                      <h2 id="goal-supporting">Other numbers in this workspace</h2>
                      {data.supportingMetricScope ? <p>These don’t count toward this goal.</p> : null}
                    </div>
                    <div>
                      <ul className="gl-list">
                        {data.metrics
                          .filter((row) => row.metricKey !== data.metricKey)
                          .map((row) => {
                            const value = describeBusinessValue(row)
                            const fromGoal = attributedValue(data, row.metricKey)
                            return (
                              <li key={row.metricKey} className="gl-step">
                                <h3>
                                  <Link href={businessEvidenceHref(row.metricKey)}>{humanizeMetricKey(row.metricKey)}</Link>
                                </h3>
                                <span className="gl-step-n">
                                  {value.state === "unknown" ? NOT_VERIFIED : value.value}
                                  {fromGoal.state !== "unknown" ? (
                                    <span className="block">From this goal&rsquo;s runs: {confirmedText(fromGoal, row.unit, row.unit === "currency" ? data.attributedCurrencies?.[row.metricKey] : row.currency)}</span>
                                  ) : null}
                                </span>
                              </li>
                            )
                          })}
                      </ul>
                    </div>
                    </div>
                  </section>
                ) : null}
              </div>

              <div className="gl-rail" id="why">
                {action ? <NextStepCard action={action} onStart={goToPlan} placement="rail" /> : null}
                <details className="gv-card gl-why">
                  <summary>How progress is counted</summary>
                  <p>
                    Gravitre reads {humanizeMetricKey(data.metricKey)} from your connected app{data.targetWindow ? ` for ${windowLabel}, in UTC days` : `, over the ${windowLabel}`}. A
                    finished run counts only once the app shows the change.
                  </p>
                  {/* Core's rule for a dated goal is written for the assistant and names its fields, so it isn't shown. */}
                  {!data.targetWindow && data.truthRule ? <p>{data.truthRule}</p> : null}
                  <p>
                    <Link href="/intelligence">See what Gravitre found in your apps</Link>
                  </p>
                  <p>
                    <SupportReference ids={{ Goal: data.objectiveId, Plan: data.revisionId, Receipts: [...new Set(runs.flatMap((run) => run.effects.map((e) => e.receiptId)))].join(", ") }} />
                  </p>
                </details>
              </div>
            </div>
          )}
        </div>
      </WsPage>
    </AppShell>
  )
}
