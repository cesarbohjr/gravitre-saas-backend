/**
 * What happened with one run, in the order a customer decides on it: what was
 * decided, what the provider independently confirmed, and what was measured for the goal.
 *
 * Built only from Core's linked run (CR-3). Core measures the goal's metric as a total, not per run,
 * so the last step never claims that a run moved the number: a confirmed ticket update is not an
 * SLA result until Core measures it. Unknown stays unknown; it is never shown as zero or failure.
 */
import type { LedgerRun } from "@/lib/goals/outcome-ledger"
import { whenLabel } from "@/lib/goals/outcome-ledger"

/** done: happened. action: needs the person. waiting: not yet. stopped: ended here. unknown: no record. skipped: doesn't apply. */
export type TraceState = "done" | "action" | "waiting" | "stopped" | "unknown" | "skipped"

export type TraceStep = {
  /** The receipt behind a confirmed result. Kept for checks, never shown. */
  receiptId?: string
  key: "decision" | "confirmed" | "measured"
  label: string
  state: TraceState
  text: string
  at?: string
}

const NOT_REQUIRED = new Set(["not_required", "auto_approved", "none"])

function decision(run: LedgerRun): TraceStep {
  const base = { key: "decision" as const, label: "Decision" }
  const status = String(run.approvalStatus ?? "").toLowerCase()
  if (run.kind === "approval" && run.viewerCanApprove !== true)
    return { ...base, state: "waiting", text: run.viewerCanApprove === false ? "Waiting for an approver" : "Waiting for a decision" }
  if (run.kind === "approval")
    return { ...base, state: "action", text: run.pendingApprovalIds.length > 1 ? `${run.pendingApprovalIds.length} waiting on you` : "Waiting on you" }
  if (run.kind === "declined") return { ...base, state: "stopped", text: "Declined. Nothing more runs" }
  if (run.approvedCount > 0 || status === "approved") return { ...base, state: "done", text: "Approved" }
  if (NOT_REQUIRED.has(status)) return { ...base, state: "skipped", text: "No approval needed" }
  return { ...base, state: "unknown", text: "Not recorded" }
}

function confirmed(run: LedgerRun): TraceStep {
  const base = { key: "confirmed" as const, label: "Change" }
  const success = run.effects.find((e) => e.result === "success")
  if (run.repeatedReceipt) {
    const first = run.effects[0]
    return { ...base, state: "skipped", text: "Same result as a newer run here. It's one change, not two", receiptId: first.receiptId, at: first.verifiedAt }
  }
  if (success) {
    // One receipt is one confirmed write, however many outcomes (metrics) it carries.
    const ok = run.effects.filter((e) => e.result === "success")
    const receipts = new Set(ok.map((e) => e.receiptId)).size
    const text = receipts > 1 ? `${receipts} changes confirmed in the connected app` : "Confirmed in the connected app"
    return {
      ...base,
      state: "done",
      text,
      receiptId: success.receiptId,
      at: success.verifiedAt,
    }
  }
  if (run.effects.length) {
    const failed = run.effects[0]
    return { ...base, state: "stopped", text: "The connected app shows it didn't succeed", receiptId: failed.receiptId, at: failed.verifiedAt }
  }
  if (run.stopReason?.reason === "change_unconfirmed") return { ...base, state: "unknown", text: "Not confirmed. The change may or may not have been made" }
  if (run.stopReason?.reason === "change_made") return { ...base, state: "unknown", text: "Made before the run was cancelled. Not checked" }
  switch (run.kind) {
    case "awaiting":
      return { ...base, state: "waiting", text: "Checking the connected app" }
    case "evidence_unavailable":
      return { ...base, state: "unknown", text: "Not confirmed yet. That doesn't mean it failed" }
    case "run_finished":
      return { ...base, state: "unknown", text: "No confirmed change" }
    case "interrupted":
      // Some steps finished, and Core's linked run doesn't say whether one of them made a change.
      return { ...base, state: "unknown", text: "Stopped partway. A change may have been made" }
    case "inconclusive":
      return { ...base, state: "stopped", text: "Checked, but not confirmed" }
    case "paused":
      return { ...base, state: "waiting", text: "Paused before any confirmed change" }
    case "flagged":
      return { ...base, state: "waiting", text: "Held for review" }
    case "approval":
    case "queued":
    case "on_app":
    case "in_progress":
      return { ...base, state: "waiting", text: "Not yet" }
    default:
      return { ...base, state: "skipped", text: "Nothing to confirm" }
  }
}

function measured(run: LedgerRun, confirmation: TraceStep): TraceStep {
  const base = { key: "measured" as const, label: "This goal" }
  if (run.repeatedReceipt) return { ...base, state: "skipped", text: "Not counted again" }
  if (confirmation.state === "done")
    return { ...base, state: "waiting", text: "Counts only when the goal's number is next measured" }
  if (run.kind === "awaiting" || run.kind === "approval" || run.kind === "queued" || run.kind === "on_app" || run.kind === "in_progress")
    return { ...base, state: "waiting", text: "Counts only once the change is confirmed" }
  return { ...base, state: "skipped", text: "Not counted" }
}

export function runTrace(run: LedgerRun): TraceStep[] {
  const confirmation = confirmed(run)
  return [
    decision(run),
    confirmation,
    measured(run, confirmation),
  ]
}

/** One line a screen reader can read for the step, e.g. "Decision: Approved". */
export function traceLine(step: TraceStep, now?: Date): string {
  const when = step.at ? ` · ${whenLabel(step.at, now)}` : ""
  return `${step.label}: ${step.text}${when}`
}

/** When Core last verified the goal's main metric. Never a freshness score: Core gives only the time. */
export function lastVerifiedLine(latestVerifiedAt: string | null | undefined, verified: boolean, now?: Date): string {
  if (latestVerifiedAt) return `Last verified ${whenLabel(latestVerifiedAt, now).replace(/^Today /, "today at ")}`
  return verified ? "Verification time not reported" : "Not verified yet"
}
