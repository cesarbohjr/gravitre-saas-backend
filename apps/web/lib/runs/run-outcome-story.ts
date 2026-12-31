/**
 * Plain-language copy for the run outcome page. Two questions are always
 * answered separately: did the workflow's steps run (execution), and was the
 * business result independently checked (outcome verification). Nothing here
 * promotes one into the other.
 */

import { plainLabel } from "@/lib/display-names"

export type StoryTone = "green" | "amber" | "red" | "neutral"

export type StoryStep = { name: string; status: string; /** The run carries on without it. */ optional?: boolean }

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** What a run's state is called, on every page. */
export const RUN_STATUS_LABELS: Readonly<Record<string, string>> = {
  completed: "Completed",
  partial_success: "Partly done",
  verification_inconclusive: "Couldn’t confirm",
  failed: "Failed",
  running: "Running",
  verifying: "Checking the result",
  waiting_on_app: "Waiting on the connected app",
  queued: "Queued",
  pending: "Pending",
  paused: "Paused",
  cancelled: "Cancelled",
  rejected: "Rejected",
  approved: "Approved",
  needs_approval: "Waiting for approval",
  pending_approval: "Waiting for approval",
  awaiting_approval: "Waiting for approval",
  flagged_for_review: "Flagged for review",
}

export function runStatusLabel(status: string): string {
  const key = status.trim().toLowerCase()
  return RUN_STATUS_LABELS[key] ?? plainLabel(key, "Not reported")
}

export function runStatusTone(status: string): StoryTone {
  switch (status.trim().toLowerCase()) {
    case "completed":
      return "green"
    case "failed":
    case "rejected":
    case "cancelled":
      return "red"
    case "running":
    case "verifying":
    case "waiting_on_app":
    case "queued":
    case "approved":
      return "neutral"
    default:
      return "amber"
  }
}

export function isApprovalWait(status: string): boolean {
  return ["awaiting_approval", "pending_approval", "needs_approval"].includes(status.trim().toLowerCase())
}

/** Which hero scene fits the run without claiming more than the page shows. */
export function runArtKind(status: string): "timeline" | "timeline-open" | "timeline-failed" | "decision-waiting" | "decision-done" {
  const key = status.trim().toLowerCase()
  if (key === "failed") return "timeline-failed"
  if (isApprovalWait(key)) return "decision-waiting"
  if (key === "rejected") return "decision-done"
  // Ticks on every step belong to a run whose steps finished, never to one that stopped or is still going.
  return isDone(key) ? "timeline" : "timeline-open"
}

const isDone = (s: string) => ["completed", "success"].includes(s.toLowerCase())

/** One or two sentences about execution only. */
export function runExecutionLead(status: string, rows: StoryStep[]): string {
  const key = status.trim().toLowerCase()
  // An interrupted attempt is history, replaced by a later attempt of the same step: it isn't a step of its own.
  const steps = rows.filter((s) => s.status.toLowerCase() !== "interrupted")
  const total = steps.length
  const finished = steps.filter((s) => isDone(s.status)).length
  const skipped = steps.filter((s) => s.status.toLowerCase() === "skipped").length
  const waitingOn = steps.find((s) => ["awaiting_approval", "pending_approval"].includes(s.status.toLowerCase()))
  // A run carries on past an analysis it can do without, so that isn't what stopped it.
  const failed = steps.filter((s) => ["failed", "error"].includes(s.status.toLowerCase()))
  const stoppedAt = failed.find((s) => !s.optional)
  const failedStep = stoppedAt ?? failed[0]

  /** Only says the steps finished when every one of them did. */
  const stepsDone = !total ? "" : finished === total ? `All ${plural(total, "step")} finished. ` : `${finished} of ${plural(total, "step")} finished. `

  switch (key) {
    case "completed":
      // A run can complete although an optional step failed or was skipped: say which.
      return !total ? "The run finished." : [
        stepsDone.trim(),
        failedStep ? `“${failedStep.name}” failed, and the run carried on without it.` : "",
        skipped ? `${plural(skipped, "step")} ${skipped === 1 ? "was" : "were"} skipped.` : "",
      ].filter(Boolean).join(" ")
    case "partial_success":
      return `${finished} of ${plural(total, "step")} finished.${failedStep ? ` “${failedStep.name}” didn’t.` : ""} Check which ones before you run anything again, so a change isn’t made twice.`
    case "awaiting_approval":
    case "needs_approval":
      return waitingOn
        ? `Paused at “${waitingOn.name}” until someone approves it. Nothing after that step has run yet.`
        : "Paused until someone approves it. Nothing after the approval has run yet."
    case "pending_approval":
      return "Waiting for approval. Nothing has run yet."
    case "rejected":
      return skipped
        ? `The approval was rejected, so the run stopped. ${plural(skipped, "later step")} ${skipped === 1 ? "was" : "were"} skipped.`
        : "The approval was rejected, so the run stopped."
    case "failed":
      return stoppedAt
        ? `Stopped when “${stoppedAt.name}” failed. ${finished} of ${plural(total, "step")} finished before that.`
        : `The run failed. ${finished} of ${plural(total, "step")} finished.`
    case "cancelled":
      return `The run was cancelled. ${finished} of ${plural(total, "step")} finished before that.`
    case "paused":
      return "Paused. Resume it to continue from where it stopped."
    case "running":
      return total ? `Running now. ${finished} of ${plural(total, "step")} finished so far.` : "Running now."
    case "verifying":
      return `${stepsDone}Gravitre is checking the result in the connected app.`
    case "waiting_on_app":
      return `${stepsDone}The change was sent. Gravitre is waiting for the connected app to answer.`
    case "queued":
    case "pending":
      return "Waiting to start."
    case "verification_inconclusive":
      return stoppedAt
        ? `“${stoppedAt.name}” couldn't be confirmed. ${finished} of ${plural(total, "step")} finished before that.`
        : `${stepsDone}Gravitre couldn’t confirm the result.`
    case "flagged_for_review":
      return `${stepsDone}The run was flagged for a person to review.`
    default:
      return total ? `${finished} of ${plural(total, "step")} finished.` : "No steps recorded yet."
  }
}

export type OutcomeCheckInput = {
  loading: boolean
  error: boolean
  /** Independently measured effects (durable evidence), never the run's own projection. */
  effects: Array<{ result: "success" | "failure" }>
  hasProjection: boolean
  /** The app never confirmed the change, so the run can't say whether it was made. */
  unconfirmed?: boolean
  /** The run belongs to a Goal, whose ledger holds the independent check. */
  onGoal?: boolean
  /** The run stopped before any step finished. */
  nothingFinished?: boolean
}

export type OutcomeCheck = {
  /** Short value for the hero tile. */
  value: string
  tone: StoryTone
  /** One sentence for the hero lead. */
  sentence: string
}

export function outcomeCheck({ loading, error, effects, hasProjection, unconfirmed, onGoal, nothingFinished }: OutcomeCheckInput): OutcomeCheck {
  if (error) {
    return { value: "Unavailable", tone: "amber", sentence: "The result check didn’t load." }
  }
  if (effects.length > 0) {
    const missed = effects.filter((e) => e.result === "failure").length
    return missed
      ? {
          value: "Target missed",
          tone: "red",
          sentence: `An independent measurement shows ${missed === effects.length ? "the target was" : `${missed} of ${effects.length} targets were`} not met.`,
        }
      : { value: "Verified", tone: "green", sentence: "Its business effect was independently measured and met the target." }
  }
  if (loading) return { value: "Checking", tone: "neutral", sentence: "Checking the result." }
  if (unconfirmed) {
    return { value: "Not confirmed", tone: "amber", sentence: "The change may or may not have been made. Check the connected app before you run it again." }
  }
  // What a run says about itself isn't a result when no step finished.
  if (nothingFinished) {
    return { value: "None", tone: "neutral", sentence: "Nothing was verified." }
  }
  if (hasProjection && onGoal) {
    return { value: "See the Goal", tone: "amber", sentence: "The Goal shows whether the connected app confirmed the result." }
  }
  if (hasProjection) {
    return {
      value: "Not checked",
      tone: "amber",
      sentence: "It reported a result, but nothing has independently checked it yet.",
    }
  }
  return { value: "None reported", tone: "neutral", sentence: "No business result was reported to check." }
}

/**
 * Whether any of the run's work can have happened. Before that there is no result, no proof and
 * nothing to undo, so the page offers none of them.
 */
export function runDidWork(status: string, rows: StoryStep[]): boolean {
  if (rows.some((s) => !["pending", "skipped", "awaiting_approval", "pending_approval"].includes(s.status.toLowerCase()))) return true
  return !["pending_approval", "needs_approval", "awaiting_approval", "queued", "pending", "rejected", "cancelled"].includes(status.trim().toLowerCase())
}

/** Finished states where the hero lead also states the outcome check. */
export function runReachedOutcome(status: string): boolean {
  return ["completed", "partial_success", "verification_inconclusive", "flagged_for_review"].includes(status.trim().toLowerCase())
}

/** Why there is nothing to check, in the run's own terms. */
export function noOutcomeDetail(status: string): string {
  const key = status.trim().toLowerCase()
  if (isApprovalWait(key)) return "A result appears once the remaining steps run."
  if (["rejected", "cancelled", "failed"].includes(key)) {
    return "The run stopped before finishing, so there is no business result to check."
  }
  if (["running", "verifying", "waiting_on_app", "queued", "pending", "paused"].includes(key)) {
    return "A result appears once the run finishes."
  }
  return "The run finished, but it did not report a business result."
}

/** Whether anything the run says about itself is a result yet. Under way with no step finished, it isn't. */
export function runMayReport(status: string, rows: StoryStep[]): boolean {
  if (!runDidWork(status, rows)) return false
  return !["running", "approved", "paused"].includes(status.trim().toLowerCase()) || rows.some((s) => s.status.toLowerCase() === "completed")
}
