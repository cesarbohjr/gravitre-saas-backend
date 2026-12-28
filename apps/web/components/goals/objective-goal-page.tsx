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
import { objectiveMeasurement, objectiveScopeLabel, researchRequiresReview } from "@/lib/goals/objective-measurement"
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
  whenLabel,
  type AttributedValue,
  type LedgerFilter,
  type LedgerRun,
  type NextAction,
  type RunKind,
} from "@/lib/goals/outcome-ledger"
import { lastVerifiedLine, runTrace } from "@/lib/goals/outcome-trace"
import { measurementStatus } from "@/lib/goals/measurement-status"
import "@/components/goals/goal-ledger.css"

/** Core measures over a rolling window (PERIOD_RANGE), not a calendar period. */
const PERIOD_WINDOW: Record<string, string> = { week: "last 7 days", month: "last 30 days", quarter: "last 90 days", year: "last 365 days" }

/** Core plan step status (`objective_capability_composer`): ready, degraded, blocked. */
const STEP_READINESS: Record<string, string> = {
  ready: "Connections ready",
  degraded: "Can run with limits",
  blocked: "Blocked until set up",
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
  if (typeof data.remaining !== "number") {
    if (data.currentCurrency !== undefined && (!data.currentCurrency || data.currentCurrency !== data.targetCurrency)) return "Remaining is unknown until the target and verified value have the same currency."
    return "Remaining is unknown until both the target and the verified value are known."
  }
  if (data.remaining === 0) return "The verified value has reached the target."
  return "Remaining is the gap between the verified value and the target."
}

/**
 * Core's verified total. An incomplete total is shown as such, never as a bound: measurements are
 * signed, so missing ones could raise or lower it. A measured 0 is 0; no total is "Unknown".
 */
function confirmedText(value: AttributedValue, unit?: string | null, currency?: string | null): string {
  if (value.state === "unknown") return "Unknown"
  if (unit === "currency" && !currency) return "Currency unavailable"
  const text = formatBusinessValue(value.value, unit, currency)
  return value.state === "partial" ? `${text} · ${INCOMPLETE_LABEL}` : text
}

const BADGE: Record<RunKind, string> = {
  approval: "Needs you",
  declined: "Declined",
  awaiting: "Awaiting confirmation",
  verified: "Verified",
  verified_failure: "Unsuccessful",
  evidence_unavailable: "Result not verified",
  run_finished: "No verified outcome",
  failed: "Failed",
  interrupted: "Stopped partway",
  inconclusive: "Inconclusive",
  paused: "Paused",
  flagged: "Flagged",
  in_progress: "Running",
  cancelled: "Cancelled",
}

function runTitle(run: LedgerRun): string {
  if (run.repeatedReceipt) return "Same result as a newer run"
  if (run.stopReason) return STOP_TITLE[run.stopReason.reason]
  switch (run.kind) {
    case "verified": {
      // Counted by receipt: several outcomes on one receipt are one confirmed write.
      const writes = new Set(run.effects.filter((e) => e.result === "success").map((e) => e.receiptId)).size
      return writes === 1 ? "1 verified success" : `${writes} verified successes`
    }
    case "verified_failure":
      return "Verified as unsuccessful"
    case "evidence_unavailable":
      return "Run finished. Result not verified yet."
    case "approval":
      if (run.viewerCanApprove === false) return "Waiting for an approver"
      if (run.viewerCanApprove === null) return "A decision is waiting"
      return run.pendingApprovalIds.length > 1 ? `${run.pendingApprovalIds.length} decisions are waiting on you` : "A decision is waiting on you"
    case "awaiting":
      return "Done, waiting for the source system to confirm"
    case "run_finished":
      return "Run finished with no verified outcome"
    case "failed":
      return "Run failed"
    case "interrupted":
      return "Run stopped partway"
    case "inconclusive":
      return "Checked, no proof of a change"
    case "paused":
      return "Run paused"
    case "flagged":
      return "Run flagged for review"
    case "cancelled":
      return "Run cancelled"
    case "declined":
      return "A decision was declined"
    default:
      return "Run in progress"
  }
}

function runDetail(run: LedgerRun): string {
  if (run.stopReason) return run.stopReason.message
  if (run.kind === "verified") {
    const failed = run.effects.filter((e) => e.result === "failure").length
    // A confirmed action is not progress: the number above moves only when Core measures the outcome.
    const measuredNote = "The goal's number moves only when Core measures the outcome."
    const ok = run.effects.filter((e) => e.result === "success")
    const writes = new Set(ok.map((e) => e.receiptId)).size
    if (ok.length > writes && failed === 0)
      return `Action confirmed in the source system. ${writes === 1 ? "Its receipt carries" : "Their receipts carry"} ${ok.length} outcomes; that is ${writes === 1 ? "one write" : `${writes} writes`}, not ${ok.length}. ${measuredNote}`
    return failed > 0
      ? `Action confirmed in the source system. ${failed} more verified as unsuccessful; those carry no measurement. ${measuredNote}`
      : `Action confirmed in the source system. ${measuredNote}`
  }
  if (run.kind === "verified_failure")
    return "The source system confirmed the action didn't succeed. It carries no measurement and isn't counted."
  if (run.kind === "evidence_unavailable")
    return "Gravitre couldn't verify what changed, so this run doesn't count toward the goal. A finished run doesn't tell you whether the action worked."
  if (run.kind === "run_finished") return "A finished run isn't a result. It counts only once the source system confirms a change."
  if (run.kind === "failed") return "Gravitre doesn't retry a failed run on its own."
  if (run.kind === "inconclusive")
    return "The source system was checked and couldn't confirm the change. It isn't counted, and Gravitre doesn't retry it on its own."
  if (run.kind === "paused") return "It isn't running now. Nothing more happens and nothing is counted while it's paused."
  if (run.kind === "flagged") return "Held for review before anything more happens. Nothing is counted until then."
  if (run.kind === "interrupted")
    return "Some steps ran before it stopped. Nothing is counted, and Gravitre doesn't retry it on its own."
  if (run.kind === "approval")
    return run.viewerCanApprove === true
      ? run.pendingApprovalIds.length > 0 ? "Nothing changes until you approve." : "Nothing changes until it's approved. Open the run to see the decision."
      : run.viewerCanApprove === false ? "Someone else has to decide this one. Nothing changes until it's approved." : "Nothing changes until it's approved."
  if (run.kind === "declined") return "Nothing more runs. A declined decision is never retried."
  if (run.proofUnknown) return "No proof could be read for this run yet."
  return "Not counted until the source system confirms a change."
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

/** One next step: in the rail on wide screens, right after the number on narrow ones. */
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

function LedgerSection({ runs, available, notes }: { runs: LedgerRun[]; available: boolean; notes: string[] }) {
  const [filter, setFilter] = useState<LedgerFilter>("all")
  const [all, setAll] = useState(false)
  const headingId = useId()
  const counts = countBy(runs)
  const shown = filterLedger(runs, filter)
  const visible = all ? shown : shown.slice(0, LEDGER_PAGE)
  return (
    <section id="ledger" aria-labelledby={headingId}>
      <div className="gl-sec-head">
        <h2 id={headingId}>Ledger</h2>
        <p>Runs Core linked to this goal in this workspace. Only verified results count toward it.</p>
      </div>
      {runs.length > 0 ? (
        <div className="gl-filters" role="group" aria-label="Show ledger entries">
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
      <div className="gv-card">
        {!available ? (
          <div className="gl-empty">
            <strong>Couldn&rsquo;t read this goal&rsquo;s runs right now.</strong>
            The numbers above come from Core. Try again in a moment.
          </div>
        ) : runs.length === 0 ? (
          <div className="gl-empty">
            <strong>No runs for this goal yet.</strong>
            Runs appear here once a Play acts for this goal. Results count only after the source system confirms them.
          </div>
        ) : shown.length === 0 ? (
          <div className="gl-empty">No {LEDGER_FILTERS[filter].toLowerCase()} entries.</div>
        ) : (
          <ol className="gl-list" aria-label={`${LEDGER_FILTERS[filter]} ledger entries`}>
            {visible.map((run) => {
              const at = runTime(run)
              const href = run.kind === "approval" && run.viewerCanApprove === true && run.pendingApprovalIds.length > 0 ? decisionHref(run) : run.href
              return (
                <li key={run.runId} className="gl-entry" data-kind={run.kind}>
                  {at ? <time dateTime={at}>{whenLabel(at)}</time> : <span className="gl-when" aria-hidden="true" />}
                  <div className="gl-body">
                    <h3>
                      <Link href={href}>{runTitle(run)}</Link>
                    </h3>
                    <p>{runDetail(run)}</p>
                    <ol className="gl-trace" aria-label="What happened with this run">
                      {runTrace(run).map((step) => (
                        <li key={step.key} data-state={step.state}>
                          <span className="gl-trace-k">{step.label}</span>{" "}
                          <span className="gl-trace-v">
                            {step.text}
                            {step.receiptId ? (
                              <>
                                {" · "}receipt <code>{step.receiptId}</code>
                              </>
                            ) : null}
                            {step.at ? (
                              <>
                                {" · "}
                                <time dateTime={step.at}>{whenLabel(step.at)}</time>
                              </>
                            ) : null}
                          </span>
                        </li>
                      ))}
                    </ol>
                    {run.kind === "approval" ? (
                      <p>
                        <Link href={run.href}>Open the run</Link>
                      </p>
                    ) : null}
                  </div>
                  <span className="gl-badge" data-kind={run.kind}>
                    {run.kind === "approval" && run.viewerCanApprove !== true ? "Waiting" : BADGE[run.kind]}
                  </span>
                </li>
              )
            })}
          </ol>
        )}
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
  const action = data ? researchReview ? { kind: "define" as const, title: "Review the objective", detail: "The confirmed research target or lifecycle requires review. No new execution is authorized here." } : nextAction({ progress: data, runs }) : null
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
  const openRun = runs.find((r) => ["approval", "in_progress", "awaiting", "paused"].includes(r.kind)) ?? null
  const needsTicket = data && !data.confirmedInput && data.planHistory?.[0]?.reason !== "confirmed_capability_input"
    ? data.plan.find((s) => s.status === "ready" && Object.values(s.capabilityActions ?? {}).includes(TICKET_STATUS_ACTION))?.name ?? null : null
  const change = data?.confirmedInput ? ticketStatusChange(data.confirmedInput.action, data.confirmedInput.ticketId, data.confirmedInput.status) : null
  const unit = primary?.unit
  const currency = data?.currentCurrency ?? (data?.targetWindow ? null : primary?.currency)
  const targetCurrency = unit === "currency" ? data?.targetCurrency : currency
  const creditedCurrency = unit === "currency" ? data?.attributedCurrencies?.[data?.metricKey ?? ""] : currency
  const targetText = typeof data?.target === "number" ? (unit === "currency" && !targetCurrency ? `${formatBusinessValue(data.target, unit)} (currency unspecified)` : formatBusinessValue(data.target, unit, targetCurrency)) : ""
  const targetLabel = unit === "currency" && (!targetCurrency || targetCurrency !== currency) ? "target" : "of"
  const windowLabel = data ? objectiveScopeLabel(data, PERIOD_WINDOW[data.period] ?? `this ${data.period}`) : ""
  const statusNote = data ? objectiveStatusNote(data.status) : null
  const problem = error ? describeGoalLoadError(error) : null
  // One persistent polite region: it stays mounted from loading to the outcome, so the change is announced
  // (a region that is removed announces nothing). Text only; focus never moves.
  const announcement = error && !data
    ? "Could not load this goal."
    : !data
      ? "Loading goal progress"
      : [
          `Goal progress loaded: ${display.value}${typeof data.target === "number" ? ` ${targetLabel} ${targetText}` : ""}.`,
          action ? `Next step: ${action.title}.` : "",
        ].filter(Boolean).join(" ")

  return (
    <AppShell title={data?.statement ?? "Goal"}>
      <WsPage>
        <div className="gl" data-composition="understand">
          <nav aria-label="Breadcrumb" className="gl-crumb">
            <Link href="/goals">Goals</Link>
            <span aria-hidden>/</span>
            <span>{data ? humanizeMetricKey(data.metricKey) : "Goal"}</span>
          </nav>
          <h1 className="gl-title" ref={titleRef} tabIndex={-1}>{data?.statement ?? "Goal"}</h1>
          {justSaved ? <p className="gl-status">Goal saved. Nothing has started yet.</p> : null}
          {statusNote ? <p className="gl-status">{statusNote}</p> : null}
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
                {error ? (
                  <WorkSectionErrorCard title="Could not refresh this goal" message="Showing the last numbers Core returned. Retry for the current state." onRetry={() => void mutate()} />
                ) : null}
                <section className="gv-card gl-hero" aria-labelledby="goal-number">
                  <h2 id="goal-number" className="sr-only">
                    Verified progress
                  </h2>
                  <div className="gl-hero-top">
                    <div>
                      <p className="gl-num">
                        <strong>{display.value}</strong>
                        {typeof data.target === "number" ? <span>{targetLabel} {targetText}</span> : null}
                      </p>
                      <p className="gl-measure">
                        {humanizeMetricKey(data.metricKey)}, verified in the source system, {windowLabel}
                      </p>
                      <p className="gl-measure gl-fresh">
                        {!data.targetWindow && primary?.latestVerifiedAt ? (
                          <time dateTime={primary.latestVerifiedAt}>{lastVerifiedLine(primary.latestVerifiedAt, true)}</time>
                        ) : (
                          data.targetWindow ? display.hint : lastVerifiedLine(null, primary?.status === "verified")
                        )}
                      </p>
                    </div>
                    <dl className="gl-stats">
                      <div>
                        <dt>Remaining</dt>
                        <dd>{typeof data.remaining === "number" ? formatBusinessValue(data.remaining, unit, currency) : "Unknown"}</dd>
                      </div>
                      <div>
                        <dt>Confirmed from this goal&rsquo;s Plays</dt>
                        <dd>{confirmed ? confirmedText(confirmed, unit, creditedCurrency) : "Unknown"}</dd>
                      </div>
                      {/* Separate states (Core 907b6b3c1): never added together. */}
                      <div>
                        <dt>{measures?.pendingUnit === "measurement" ? "Measurements still being confirmed" : "Done, awaiting confirmation"}</dt>
                        <dd>{measures?.pending ?? 0}</dd>
                      </div>
                      {measures?.closedWithoutCredit != null ? (
                        <div>
                          <dt>Closed without credit</dt>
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

                <LedgerSection runs={runs} available={available} notes={notes} />

                <section id="plan" aria-labelledby="goal-plan">
                  <div className="gl-sec-head">
                    <h2 id="goal-plan">Plan</h2>
                    <p>Proposed steps. Each one is a Play: a ready-made job Gravitre can run for you. Nothing here has run until it appears in the ledger.</p>
                  </div>
                  <div className="gv-card">
                    {data.plan.length === 0 ? (
                      <div className="gl-empty">No plan steps yet. Gravitre found no Play that can move this metric with your current connections.</div>
                    ) : (
                      <ul className="gl-list">
                        {data.plan.map((step, index) => (
                          <li key={`${index}-${step.playKey}`} className="gl-step">
                            <div>
                              <h3>
                                <Link href={`/plays/${encodeURIComponent(step.playKey)}`}>{step.name}</Link>
                              </h3>
                              <p>
                                {STEP_READINESS[step.status] ?? "Readiness not reported"}
                                {step.measurementEligibility === "advisory"
                                  ? " · Advice only. This action cannot verify the goal metric."
                                  : step.measurementEligibility === "receipt_required"
                                    ? " · Counts only after independent verification"
                                    : step.measurementEligibility === "supporting"
                                      ? " · Supporting action only. The goal uses a different source."
                                      : step.movesPrimary ? " · Targets the main number" : " · Supporting"}
                              </p>
                              {step.why ? <p>{step.why}</p> : null}
                            </div>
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
                    {researchReview ? <><ObjectiveResearchAction progress={data} scope={scope} onChanged={() => void mutate()} /><p>Research review required before starting another plan.</p></> : <ObjectivePlanActions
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
                    <div className="gl-sec-head">
                      <h2 id="goal-supporting">{data.supportingMetricScope ? "Rolling workspace context (not target evidence)" : "Supporting results"}</h2>
                    </div>
                    <div className="gv-card">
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
                                  {value.value}
                                  {fromGoal.state !== "unknown" ? (
                                    <span className="block">Confirmed from this goal: {confirmedText(fromGoal, row.unit, row.unit === "currency" ? data.attributedCurrencies?.[row.metricKey] : row.currency)}</span>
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
                  {/* Core's rule for a dated goal is written for the assistant and names its fields, so it's said in plain words here. */}
                  {data.targetWindow
                    ? <p>Other workspace numbers on this page are context only, not evidence for this goal. A value nobody has measured is shown as unknown, never as zero.</p>
                    : data.truthRule ? <p>{data.truthRule}</p> : null}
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
