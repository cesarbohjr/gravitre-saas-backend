/**
 * The Goal ledger, built only from Core's CR-3 records on the progress response:
 *
 * - `linkedRecords.runs`: the runs Core itself linked to this goal in this workspace and
 *   environment (newest first, at most 50, `truncated` when older ones exist; no cursor).
 * - `verifiedOutcomes` on a run: receipt-attested results. They carry no value.
 * - `attributedToObjective` + `attributionStatus`: Core's per-metric totals of attested results.
 *
 * Rules kept here: a finished run is never a result; a value appears only as Core's total; a
 * metric Core didn't report is unknown, not zero; a partial or truncated record says so. Core's
 * measurements are signed, so an incomplete total is not a bound in either direction. A verified
 * failure is not a zero and not "no change": it carries no measurement. There is no per-Play
 * fallback: Play result history is org-wide and is not a goal boundary.
 */
import type {
  ObjectiveAttributionStatus,
  ObjectiveLinkedRecords,
  ObjectiveLinkedRun,
  ObjectiveProgress,
  ObjectiveVerifiedEffect,
} from "@/lib/api"
import { TICKET_STATUS_ACTION } from "@/lib/planned-change"
import { countOf, measurementStatus } from "@/lib/goals/measurement-status"

export type RunKind =
  | "approval" // a decision is waiting on a person
  | "declined" // a person rejected a decision
  | "on_app" // the change was sent; the connected app hasn't answered
  | "queued" // started, but no step has begun
  | "awaiting" // done, waiting for the source system to confirm
  | "verified" // at least one receipt-attested success
  | "verified_failure" // receipt-attested, and every attested outcome failed: no measurement
  | "evidence_unavailable" // finished, but Core couldn't read a durable proof record
  | "run_finished" // finished, proof read, no attested outcome: not a result
  | "failed"
  | "interrupted" // some steps ran, then it stopped (Core's partial_success): not a result, not retried
  | "inconclusive" // checked against the source system, which couldn't confirm it (verification_inconclusive): concluded, no proof
  | "paused" // stopped for now; not running, not finished
  | "flagged" // held for review (flagged_for_review); not a decision waiting on this person
  | "in_progress"
  | "cancelled"

export type LedgerRun = {
  runId: string
  playRunId: string
  playKey: string | null
  /** The saved plan it was started from, when Core reports it. */
  planRevisionId: string | null
  /** The goal's plan changed after it was made, so an approval can't start it any more. */
  planChanged: boolean
  kind: RunKind
  status: string | null
  pendingApprovalIds: string[]
  /** Core's answer on whether this person may approve the waiting run. Null when it isn't known. */
  viewerCanApprove: boolean | null
  /** Core's decision status for the run (e.g. pending_approval, approved, rejected, not_required). */
  approvalStatus: string | null
  /** Listed decisions Core recorded as approved. */
  approvedCount: number
  approvalsTruncated: boolean
  /** Receipt-attested results, newest first. Empty when Core has none for this run. */
  effects: ObjectiveVerifiedEffect[]
  /** Core couldn't read a durable proof record for this run (unknown, not a failure). */
  proofUnknown: boolean
  /** Every receipt on this run is already on a newer run listed here (a replay): one result, not two. */
  repeatedReceipt: boolean
  /** Core's reason for a run that stopped short, in the words Chat and Voice also use. */
  stopReason: ObjectiveLinkedRun["stopReason"] | null
  href: string
}

/** Short titles for Core's stop reasons. The sentence itself comes from Core. */
export const STOP_TITLE = {
  connector_unavailable: "Stopped, a connected app wasn't available",
  connector_not_connected: "Stopped, an app needs to be reconnected",
  change_unconfirmed: "Change not confirmed",
  partly_done: "A run stopped partway",
  change_made: "Cancelled after its change was made",
} as const

export const RUN_LABEL: Record<RunKind, string> = {
  approval: "Waiting for approval",
  declined: "Declined",
  awaiting: "Checking the result",
  on_app: "Waiting on the connected app",
  queued: "Queued",
  verified: "Verified success",
  verified_failure: "Verified · unsuccessful",
  evidence_unavailable: "Evidence unavailable",
  run_finished: "Run finished · no verified outcome",
  failed: "Failed · not retried",
  interrupted: "Stopped partway · not retried",
  inconclusive: "Checked · no proof of a change",
  paused: "Paused",
  flagged: "Flagged for review",
  in_progress: "Running",
  cancelled: "Cancelled",
}

const FAILED = new Set(["failed", "error", "errored", "timed_out", "timeout"])
const DONE = new Set(["completed", "succeeded", "success", "done"])
const CANCELLED = new Set(["cancelled", "canceled", "revoked"])
// Core's workflow_runs statuses: some steps succeeded, then the run stopped. Not finished, not running.
const INTERRUPTED = new Set(["partial_success"])
const AWAITING_DECISION = new Set(["pending_approval", "awaiting_approval"])

function runKind(run: ObjectiveLinkedRun, effects: ObjectiveVerifiedEffect[]): RunKind {
  const status = String(run.stage ?? run.status ?? "").toLowerCase()
  const approvalStatus = String(run.approvalStatus ?? "").toLowerCase()
  if (run.approvals.some((a) => a.status === "pending")) return "approval"
  if (effects.some((e) => e.result === "success")) return "verified"
  if (effects.length) return "verified_failure"
  if (status === "verifying") return "awaiting"
  if (status === "waiting_on_app") return "on_app"
  // Core cancels the run when a person rejects its decision (status "cancelled", approval_status
  // "rejected"): that is a decline, not a cancellation. The run's own approval status counts even
  // when the rejected decision is beyond the listed ones.
  if (approvalStatus === "rejected" || run.approvals.some((a) => a.status === "rejected")) return "declined"
  if (FAILED.has(status)) return "failed"
  if (INTERRUPTED.has(status)) return "interrupted"
  // Terminal non-success: the check ran and found no proof. Not running, not failed, not counted.
  if (status === "verification_inconclusive") return "inconclusive"
  if (status === "flagged_for_review") return "flagged"
  if (status === "paused") return "paused"
  if (CANCELLED.has(status)) return "cancelled"
  // Still waiting on a decision Core didn't list (more than 50 on the run).
  if ((AWAITING_DECISION.has(approvalStatus) || AWAITING_DECISION.has(status)) && !DONE.has(status)) return "approval"
  if (DONE.has(status)) return run.verifiedOutcomes === null ? "evidence_unavailable" : "run_finished"
  return status === "queued" ? "queued" : "in_progress"
}

/** Core's linked runs as ledger rows, in Core's order (newest first). */
export function buildLedger(records: ObjectiveLinkedRecords | undefined): LedgerRun[] {
  if (!records || records.status !== "available") return []
  const seen = new Set<string>()
  // Receipts already shown on a newer run. A replayed response can repeat them; one receipt is one result.
  const shownReceipts = new Set<string>()
  const out: LedgerRun[] = []
  for (const run of records.runs ?? []) {
    if (!run?.runId || seen.has(run.runId)) continue
    seen.add(run.runId)
    const distinct = new Map<string, ObjectiveVerifiedEffect>()
    for (const e of Array.isArray(run.verifiedOutcomes) ? run.verifiedOutcomes : []) {
      const key = `${e.outcomeId}|${e.receiptId}`
      if (!distinct.has(key)) distinct.set(key, e)
    }
    const effects = [...distinct.values()].sort((a, b) => (b.verifiedAt ?? "").localeCompare(a.verifiedAt ?? ""))
    const repeatedReceipt = effects.length > 0 && effects.every((e) => shownReceipts.has(e.receiptId))
    for (const e of effects) shownReceipts.add(e.receiptId)
    out.push({
      runId: run.runId,
      playRunId: run.playRunId,
      playKey: run.playKey ?? null,
      planRevisionId: run.planRevisionId ?? null,
      planChanged: run.planChanged === true,
      kind: runKind(run, effects),
      status: run.status,
      pendingApprovalIds: run.approvals.filter((a) => a.status === "pending").map((a) => a.approvalId),
      viewerCanApprove: run.viewerCanApprove ?? null,
      approvalStatus: run.approvalStatus ?? null,
      approvedCount: run.approvals.filter((a) => a.status === "approved").length,
      approvalsTruncated: Boolean(run.approvalsTruncated),
      effects,
      proofUnknown: run.verifiedOutcomes === null,
      repeatedReceipt,
      stopReason: run.stopReason ?? null,
      href: `/runs/${encodeURIComponent(run.runId)}`,
    })
  }
  return out
}

export const LEDGER_FILTERS = {
  all: "All",
  verified: "Verified",
  waiting: "Waiting",
  problems: "Problems",
} as const
export type LedgerFilter = keyof typeof LEDGER_FILTERS

const WAITING: RunKind[] = ["approval", "queued", "awaiting", "on_app", "in_progress", "paused", "flagged"]
const PROBLEMS: RunKind[] = ["failed", "interrupted", "inconclusive", "declined"]

export function filterLedger(runs: LedgerRun[], filter: LedgerFilter): LedgerRun[] {
  // A run that only repeats a newer run's receipt is the same result: listed under All, not counted again.
  if (filter === "verified") return runs.filter((r) => (r.kind === "verified" || r.kind === "verified_failure") && !r.repeatedReceipt)
  if (filter === "waiting") return runs.filter((r) => WAITING.includes(r.kind))
  if (filter === "problems") return runs.filter((r) => PROBLEMS.includes(r.kind))
  return runs
}

export function countBy(runs: LedgerRun[]): Record<LedgerFilter, number> {
  return {
    all: runs.length,
    verified: filterLedger(runs, "verified").length,
    waiting: filterLedger(runs, "waiting").length,
    problems: filterLedger(runs, "problems").length,
  }
}

/**
 * One attested outcome. It carries no value of its own: a failure is "unsuccessful", never "no
 * change" or zero, because Core supplies no measurement for it.
 */
export function effectLabel(effect: ObjectiveVerifiedEffect): string {
  return effect.result === "success" ? "Verified success" : "Verified · unsuccessful"
}

export type AttributedValue =
  /** Core reported a total for this metric and every linked result was matched. */
  | { state: "measured"; value: number }
  /**
   * Core reported a total, but it is incomplete: some proof or measurements are missing, or older
   * runs aren't listed. Measurements are signed, so the rest can raise or lower it: not a bound.
   */
  | { state: "partial"; value: number }
  /** No total for this metric: unknown. Never shown as zero. */
  | { state: "unknown" }

/** Core's verified total for one metric, with how far it can be trusted. */
export function attributedValue(
  progress: Pick<ObjectiveProgress, "attributedToObjective" | "attributionStatus"> & Partial<Pick<ObjectiveProgress, "linkedRecords">>,
  metricKey: string,
): AttributedValue {
  const status: ObjectiveAttributionStatus = progress.attributionStatus ?? "unavailable"
  const raw = progress.attributedToObjective?.[metricKey]
  if (status === "unavailable" || typeof raw !== "number" || !Number.isFinite(raw)) return { state: "unknown" }
  // Core marks truncated records partial itself; a complete total over a truncated list can't exist.
  const complete = status === "available" && progress.linkedRecords?.truncated !== true
  return complete ? { state: "measured", value: raw } : { state: "partial", value: raw }
}

/** The incomplete marker shown next to a partial total, e.g. "3 · Incomplete". */
export const INCOMPLETE_LABEL = "Incomplete"

/** Plain notes on what the ledger can't show. Empty when the record is complete. */
export function ledgerNotes(progress: Pick<ObjectiveProgress, "linkedRecords" | "attributionStatus">, runs: LedgerRun[]): string[] {
  const notes: string[] = []
  const records = progress.linkedRecords
  if (!records || records.status !== "available") {
    notes.push("Gravitre can't read this goal's runs right now. Nothing here means nothing happened.")
    return notes
  }
  if (records.truncated) notes.push("Showing the newest 50 runs. Older runs may hold more results.")
  if (runs.some((r) => r.approvalsTruncated)) notes.push("Some runs have more decisions than are listed. Open the run to see them all.")
  if (runs.some((r) => r.repeatedReceipt)) notes.push("Two runs share one result. It's counted once.")
  if (progress.attributionStatus === "partial" || (records.truncated && progress.attributionStatus === "available"))
    notes.push("The total from this goal's runs is incomplete. Results still to come may raise or lower it.")
  return notes
}

/**
 * Which way the metric should move, read from Core's own numbers. Core computes `remaining` as
 * `target - current` for increase and `current - target` for decrease; anything else is unknown.
 */
export function directionOf(p: Pick<ObjectiveProgress, "target" | "current" | "remaining">): "increase" | "decrease" | null {
  const { target, current, remaining } = p
  if (typeof target !== "number" || typeof current !== "number" || typeof remaining !== "number") return null
  if (remaining === 0) return current > target ? "increase" : current < target ? "decrease" : null
  if (Math.abs(remaining - (target - current)) < 1e-6) return "increase"
  if (Math.abs(remaining - (current - target)) < 1e-6) return "decrease"
  return null
}

/** How far toward the target the current value is, 0–1, or null when it can't be drawn honestly. */
export function currentShare(p: Pick<ObjectiveProgress, "target" | "current" | "remaining">): number | null {
  if (typeof p.target !== "number" || typeof p.current !== "number" || p.target <= 0) return null
  if (p.remaining === 0) return 1
  if (directionOf(p) !== "increase") return null
  return Math.min(1, Math.max(0, p.current / p.target))
}

export type NextAction =
  | { kind: "approve"; title: string; detail: string; href: string; cta: string }
  | { kind: "approver"; title: string; detail: string; href: string; cta: string }
  | { kind: "problem"; title: string; detail: string; href: string; cta: string }
  | { kind: "connect"; title: string; detail: string; href: string; cta: string }
  | { kind: "start"; title: string; detail: string; cta?: string }
  | { kind: "check"; title: string; detail: string; href: string; cta: string }
  | { kind: "wait"; title: string; detail: string }
  | { kind: "reached"; title: string; detail: string }
  | { kind: "define"; title: string; detail: string }

/**
 * Where to decide on a waiting run. The Approvals queue lists a run that needs approval to start, under
 * its run id (never the decision record's own id); one paused partway is decided on its own page.
 */
export function decisionHref(run: Pick<LedgerRun, "runId" | "status" | "href">): string {
  return String(run.status ?? "").toLowerCase() === "pending_approval" ? `/approvals?id=${encodeURIComponent(run.runId)}` : run.href
}

/**
 * Where the other person decides. Only a run that hasn't started is on the Approvals page: one that paused
 * partway is decided on its own page.
 */
export function someoneElseDecides(waiting: Array<Pick<LedgerRun, "status">>): string {
  const queued = waiting.every((r) => String(r.status).toLowerCase() === "pending_approval")
  return `Someone else with approval access has to decide, on the ${queued ? "Approvals" : "run's own"} page. Nothing changes until it's approved.`
}

/** The single most useful next step, from what Core reports. Never invents work. */
export function nextAction(input: {
  progress: Pick<ObjectiveProgress, "target" | "current" | "remaining" | "plan" | "actionsAwaitingVerification"> &
    Partial<Pick<ObjectiveProgress, "measurementsAwaitingVerification" | "measurementsClosedWithoutCredit" | "confirmedInput" | "linkedRecords">>
  runs: LedgerRun[]
}): NextAction {
  const { progress, runs } = input
  const waiting = runs.filter((r) => r.kind === "approval" || r.pendingApprovalIds.length > 0)
  const outdated = waiting.find((r) => r.planChanged)
  if (outdated)
    return {
      kind: "problem",
      title: "Close the older request first",
      detail: "The plan changed after this request, so approving it won't start it. The same Play can't start again until it's closed. Open the run and reject it.",
      href: outdated.href,
      cta: "Open the older run",
    }
  const mine = waiting.filter((r) => r.viewerCanApprove === true && r.pendingApprovalIds.length > 0)
  const pending = mine.flatMap((r) => r.pendingApprovalIds)
  if (pending.length > 0)
    return {
      kind: "approve",
      title: pending.length === 1 ? "1 decision is waiting on you" : `${pending.length} decisions are waiting on you`,
      detail: "Each change is shown before it's made. Nothing changes until you approve.",
      href: mine.length > 1 && mine.every((r) => String(r.status).toLowerCase() === "pending_approval") ? "/approvals" : decisionHref(mine[0]),
      cta: pending.length === 1 ? "Review decision" : "Review decisions",
    }
  if (waiting.length > 0) {
    const theirs = waiting.every((r) => r.viewerCanApprove === false)
    return {
      kind: "approver",
      title: theirs ? "Waiting for an approver" : "A decision is waiting",
      detail: theirs ? someoneElseDecides(waiting) : "Nothing changes until it's approved.",
      href: waiting[0].href,
      cta: "View the run",
    }
  }
  // A plain failure matters while it's the newest run. One that may have changed something stays the next step
  // until a newer run of the same Play is verified, because starting again could repeat it.
  const settled = (r: LedgerRun, i: number) => runs.slice(0, i).some((n) => n.kind === "verified" && n.playKey !== null && n.playKey === r.playKey)
  const open = runs.filter((r, i) => i === 0 || !settled(r, i) &&
    (["interrupted", "inconclusive", "flagged"].includes(r.kind) || ["change_unconfirmed", "partly_done", "change_made"].includes(r.stopReason?.reason ?? "")))
  const stopped = open.find((r) => (PROBLEMS.includes(r.kind) && r.kind !== "declined") || r.kind === "flagged" || r.stopReason)
  if (stopped?.stopReason)
    return { kind: "problem", title: STOP_TITLE[stopped.stopReason.reason], detail: stopped.stopReason.message, href: stopped.href, cta: "See what happened" }
  const failed = open.find((r) => r.kind === "failed" || r.kind === "interrupted")
  if (failed)
    return {
      kind: "problem",
      title: failed.kind === "interrupted" ? "A run stopped partway" : "A run failed",
      detail: "Gravitre doesn't retry it on its own. Check what went wrong, then run it again if it's safe.",
      href: failed.href,
      cta: "See what happened",
    }
  const inconclusive = open.find((r) => r.kind === "inconclusive")
  if (inconclusive)
    return {
      kind: "problem",
      title: "A check couldn't confirm a change",
      detail: "We couldn't confirm the change in the connected app, so nothing is counted. Gravitre doesn't retry it on its own.",
      href: inconclusive.href,
      cta: "See what happened",
    }
  const flagged = open.find((r) => r.kind === "flagged")
  if (flagged)
    return {
      kind: "problem",
      title: "A run is held for review",
      detail: "Nothing more runs until someone with access reviews it.",
      href: flagged.href,
      cta: "See the run",
    }
  const latest = runs[0]
  if (latest?.kind === "declined")
    return {
      kind: "check",
      title: "The change was rejected",
      detail: "That run made no change after the rejection. See why it was rejected before you start again.",
      href: latest.href,
      cta: "See what happened",
    }
  if (latest?.kind === "paused")
    return { kind: "check", title: "A run is paused", detail: "Nothing more happens until someone resumes it.", href: latest.href, cta: "View the run" }
  if (latest?.kind === "queued" || latest?.kind === "in_progress" || latest?.kind === "awaiting" || latest?.kind === "on_app")
    return {
      kind: "check",
      title: latest.kind === "awaiting" ? "Gravitre is checking the result" : latest.kind === "on_app" ? "Waiting on the connected app" : latest.kind === "queued" ? "A run is waiting to start" : "A run is working now",
      detail: "Nothing to do yet. The result shows here once it's confirmed.",
      href: latest.href,
      cta: "View the run",
    }
  if (typeof progress.target === "number" && progress.remaining === 0 && typeof progress.current === "number")
    return { kind: "reached", title: "The current value has reached the target", detail: "Keep the plan running to hold it, or set a new target." }
  const plan = progress.plan ?? []
  const blocked = plan.filter((s) => s.status === "blocked")
  const runnable = plan.filter((s) => s.status !== "blocked")
  if (runnable.length === 0 && blocked.length > 0)
    return {
      kind: "connect",
      title: blocked.length === 1 ? `${blocked[0].name} needs a connection` : `${blocked.length} steps need a connection`,
      detail: "Connect what the plan needs, then re-check the plan.",
      href: "/connectors",
      cta: "Open connectors",
    }
  // Pending is per measurement (Core 3974b89fe). Closed-without-credit is final, so it never makes this a wait.
  const measures = measurementStatus(progress)
  if (measures.pending > 0)
    return {
      kind: "wait",
      title: `${countOf(measures.pending, measures.pendingUnit)} ${measures.pending === 1 ? "is" : "are"} still being confirmed`,
      detail: measures.pending > 1 && measures.pendingUnit === "measurement"
        ? "Nothing to do yet. One change can have several results. Each counts once it's confirmed."
        : "Nothing to do yet. Each result counts once it's confirmed.",
    }
  if (latest?.kind === "evidence_unavailable" || latest?.kind === "run_finished")
    return {
      kind: "check",
      title: "The last run finished, but its result isn't verified",
      detail: "Check the record in the connected app before you start again, so a change isn't made twice.",
      href: latest.href,
      cta: "See what happened",
    }
  if (runnable.some((s) => s.status === "ready" && Object.values(s.capabilityActions ?? {}).includes(TICKET_STATUS_ACTION)) && !progress.confirmedInput && runs.length === 0 && progress.linkedRecords?.status !== "unavailable")
    return { kind: "start", title: "Choose the ticket to change", detail: "Pick the ticket and its new status. Nothing changes yet.", cta: "Choose the ticket" }
  return {
    kind: "start",
    title: runnable.length ? "Start the plan" : "No plan steps yet",
    detail: runnable.length ? "Any change to your systems waits for approval first." : "Gravitre found no Play for this goal with your current connections.",
    ...(runnable.length ? { cta: "Go to the plan" } : {}),
  }
}

/** "Today 09:12", "Yesterday", "Nov 3" or "Nov 3, 2025". Null time reads "Time not recorded". */
export function whenLabel(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "Time not recorded"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return "Time not recorded"
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const diff = Math.round((day(now) - day(d)) / 86_400_000)
  if (diff === 0) return `Today ${d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false })}`
  if (diff === 1) return "Yesterday"
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(d.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}) })
}
