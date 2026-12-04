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

/** A successful HTTP response acknowledges the request, not a verified reversal. */
export function rollbackRunReceipt(originalRunId: string, response: { run_id?: unknown } | null | undefined) {
  const candidate = typeof response?.run_id === "string" ? response.run_id.trim() : ""
  const distinctRun = candidate.toLowerCase() !== originalRunId.toLowerCase()
  const isRunId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(candidate)
  return {
    originalRunId,
    href: distinctRun && isRunId ? `/runs/${candidate}` : null,
  }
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
