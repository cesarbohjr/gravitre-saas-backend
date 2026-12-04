/**
 * UX Reset 2.0 Runs — outcome/evidence copy from recorded run fields only.
 * Never invent a business result, system, or duration bar.
 */

import type { RunStatus } from "@/types/api"

// Keep this exhaustive: a newly introduced Core state must make its lifecycle
// decision explicit rather than silently stopping pending evidence updates.
const POLL_RUN_STATUS = {
  pending: true,
  pending_approval: true,
  awaiting_approval: true,
  approved: true,
  running: true,
  verifying: true,
  paused: true,
  completed: false,
  partial_success: false,
  flagged_for_review: false,
  needs_approval: true,
  queued: true,
  verification_inconclusive: false,
  failed: false,
  cancelled: false,
  rejected: false,
} satisfies Record<RunStatus, boolean>

export function runDetailRefreshInterval(status?: string | null): number {
  const key = status?.trim().toLowerCase()
  if (!key || !Object.hasOwn(POLL_RUN_STATUS, key)) return 0
  return POLL_RUN_STATUS[key as RunStatus] ? 2000 : 0
}

export type RunOutcomeStepLike = {
  name?: string
  status?: string
  errorMessage?: string | null
  outputSnapshot?: Record<string, unknown> | null
}

/**
 * Core run state invalidates Front's independent outcome projection. Do not
 * infer the outcome's verification state from the run status itself.
 */
export function runOutcomeProjectionKey(runId: string, observedStatus?: string | null) {
  return runId && observedStatus
    ? [`/api/business-outcomes/${runId}`, observedStatus.toLowerCase()] as const
    : null
}

/** Refresh recorded execution state and its independent outcome, even if status did not change. */
export function refreshRunEvidence(
  refreshRun: () => Promise<unknown>,
  refreshOutcome: () => Promise<unknown>,
) {
  return Promise.allSettled([refreshRun(), refreshOutcome()])
}

/** Only navigate to a distinct, canonical workflow run, never an absolute or malformed target. */
export function recoveryRunHref(originalRunId: string, value: unknown): string | null {
  const candidate = typeof value === "string" ? value.trim().toLowerCase() : ""
  const isRunId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(candidate)
  return isRunId && candidate !== originalRunId.toLowerCase() ? `/runs/${candidate}` : null
}

/** A successful HTTP response acknowledges the request, not a verified reversal. */
export function rollbackRunReceipt(originalRunId: string, response: { run_id?: unknown } | null | undefined) {
  return { originalRunId, href: recoveryRunHref(originalRunId, response?.run_id) }
}

/** A recorded decision is not necessarily final approval or a completed execution. */
export function runApprovalReceipt(decision: "approved" | "rejected" | "batch", reportedStatus?: string | null) {
  const status = reportedStatus?.trim().toLowerCase()
  if (decision === "rejected") {
    return status === "cancelled" || status === "rejected" ? "Run rejected" : "Rejection submitted"
  }
  const prefix = decision === "batch" ? "Batch decisions submitted" : "Approval submitted"
  switch (status) {
    case "pending_approval":
    case "awaiting_approval":
    case "needs_approval":
      return `${prefix}. This run still needs approval.`
    case "queued":
      return `${prefix}. This run is queued.`
    case "running":
      return `${prefix}. This run is executing.`
    case "verifying":
      return `${prefix}. Outcome verification is in progress.`
    case "cancelled":
    case "rejected":
    case "failed":
      return `${prefix}. Run status: ${status}.`
    default:
      return prefix
  }
}

/** An in-memory compensation receipt never substitutes for another run or environment. */
export function compensationForContext<T>(
  receipt: { runId: string; environment: string; summary: T } | null,
  runId: string,
  environment: string,
): T | null {
  return receipt?.runId === runId && receipt.environment === environment ? receipt.summary : null
}

/** A missing or stale batch lookup must not fall through to single-item approval. */
export function graphApprovalMode(
  runId: string,
  data: { batch: { runId: string } | null } | undefined,
  hasError: boolean,
) {
  if (hasError) return "unavailable"
  if (data?.batch === null) return "single"
  if (data?.batch) {
    const batchRunId = data.batch.runId
    return typeof batchRunId === "string" && batchRunId.toLowerCase() === runId.toLowerCase()
      ? "batch"
      : "unavailable"
  }
  return "checking"
}

/** Core requests a cancel before retrying an active run in these states. */
export function runRetryPresentation(status: string): string {
  return ["running", "paused", "pending", "pending_approval", "approved"].includes(status)
    ? "Request cancel and retry"
    : "Retry"
}

export function runRecoveryReceipt(action: string, response?: { success?: boolean; status?: string }) {
  const status = response?.status?.trim().toLowerCase()
  if (response?.success === false) return { failed: true, message: `${action} was not accepted.` }
  switch (status) {
    case "failed":
    case "cancelled":
    case "rejected":
      return { failed: true, message: `${action} returned run status: ${status}.` }
    case "verification_inconclusive":
      return { failed: false, message: `${action} returned an inconclusive verification.` }
    case "paused":
      return { failed: false, message: `${action} returned a paused run.` }
    case "running":
      return { failed: false, message: `${action} requested. The run is executing.` }
    case "verifying":
      return { failed: false, message: `${action} requested. Outcome verification is in progress.` }
    default:
      return { failed: false, message: `${action} requested. Check the run outcome.` }
  }
}

export function runProgressPresentation(status: string): {
  label: string
  tone: "failed" | "warning" | "active" | "neutral"
} {
  switch (status) {
    case "failed": return { label: "Stopped after failure", tone: "failed" }
    case "cancelled": return { label: "Cancelled", tone: "neutral" }
    case "rejected": return { label: "Rejected", tone: "neutral" }
    case "running": return { label: "Step progress", tone: "active" }
    case "verifying": return { label: "Verifying source-of-record proof", tone: "active" }
    case "completed": return { label: "Execution steps finished", tone: "neutral" }
    case "partial_success": return { label: "Partial success", tone: "warning" }
    case "flagged_for_review": return { label: "Flagged for review", tone: "warning" }
    case "verification_inconclusive": return { label: "Verification inconclusive", tone: "warning" }
    case "paused": return { label: "Paused", tone: "warning" }
    case "awaiting_approval":
    case "pending_approval":
    case "needs_approval": return { label: "Waiting for approval", tone: "warning" }
    case "queued": return { label: "Queued", tone: "neutral" }
    default: return { label: "Step progress", tone: "neutral" }
  }
}

function trimText(value: unknown): string | null {
  if (typeof value !== "string") return null
  const next = value.trim()
  return next.length > 0 ? next : null
}

export function runOutcomeHeadline(input: {
  businessTitle?: string | null
  goal?: string | null
  lastCompletedSummary?: string | null
}): string | null {
  return (
    trimText(input.businessTitle) ||
    trimText(input.goal) ||
    trimText(input.lastCompletedSummary) ||
    null
  )
}

export function stepOutputSummary(step: RunOutcomeStepLike | null | undefined): string | null {
  if (!step) return null
  const snap = step.outputSnapshot ?? {}
  return (
    trimText(snap.summary) ||
    trimText(snap.message) ||
    trimText(step.errorMessage) ||
    null
  )
}

export function lastCompletedStepSummary(steps: RunOutcomeStepLike[]): string | null {
  const completed = [...steps]
    .reverse()
    .find((step) => {
      const status = String(step.status ?? "").toLowerCase()
      return status === "completed" || status === "success"
    })
  return stepOutputSummary(completed)
}

export function collectRunSystems(steps: RunOutcomeStepLike[]): string[] {
  const systems = new Set<string>()
  for (const step of steps) {
    const snap = step.outputSnapshot ?? {}
    for (const key of ["vendor", "connector", "system", "systemName"]) {
      const value = trimText(snap[key])
      if (value) systems.add(value)
    }
    const action =
      trimText(snap.invoke_action) || trimText(snap.action) || trimText(snap.tool)
    if (action && action.includes(".")) {
      const vendor = action.split(".")[0]
      if (vendor) systems.add(vendor)
    }
  }
  return [...systems]
}

export function collectRunActions(steps: RunOutcomeStepLike[]): string[] {
  const actions: string[] = []
  for (const step of steps) {
    const snap = step.outputSnapshot ?? {}
    const action =
      trimText(snap.invoke_action) ||
      trimText(snap.action) ||
      trimText(step.name)
    if (action && !actions.includes(action)) actions.push(action)
  }
  return actions
}
