/**
 * CR-3 (Front side): runs, pending approvals and verified outcomes scoped to one objective.
 *
 * One authoritative read: the `activity` block of GET /api/goals/objectives/{id}/progress
 * (docs/delivery/contracts/CR3_OBJECTIVE_ACTIVITY.md):
 *   activity.runs      → [{playRunId, playKey, status, startedAt, finishedAt}]
 *   activity.approvals → [{id, title}] pending decisions for this objective's runs
 *   activity.outcomes  → [{outcomeId, playRunId, verificationStatus, confidence, value, verifiedAt, sourceUrl}]
 *
 * Fails closed: no block, or a block missing any of the three lists, reads as "unavailable" (never
 * as "nothing happened"), and a row missing its identifying fields is dropped, never filled in.
 * A finished run is never shown as a result.
 */

export type ObjectiveRun = {
  playRunId: string
  playKey: string
  status: string
  startedAt: string | null
  finishedAt: string | null
}

export type ObjectiveApproval = { id: string; title: string | null }

export type ObjectiveOutcome = {
  outcomeId: string
  playRunId: string | null
  verificationStatus: string
  confidence: number | null
  value: number | null
  verifiedAt: string | null
  sourceUrl: string | null
}

export type ObjectiveActivity =
  | { state: "available"; runs: ObjectiveRun[]; approvals: ObjectiveApproval[]; outcomes: ObjectiveOutcome[] }
  | { state: "unavailable" }

const str = (v: unknown) => (typeof v === "string" && v.trim() ? v : null)
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null)
const rows = (v: unknown): Record<string, unknown>[] => {
  const list = Array.isArray(v) ? v : v && typeof v === "object" && Array.isArray((v as { items?: unknown }).items) ? (v as { items: unknown[] }).items : []
  return list.filter((r): r is Record<string, unknown> => Boolean(r) && typeof r === "object")
}

export function normalizeRuns(v: unknown): ObjectiveRun[] {
  return rows(v).flatMap((r) => {
    const playRunId = str(r.playRunId)
    const playKey = str(r.playKey)
    if (!playRunId || !playKey) return []
    return [{ playRunId, playKey, status: str(r.status)?.toLowerCase() ?? "", startedAt: str(r.startedAt), finishedAt: str(r.finishedAt) }]
  })
}

export function normalizeApprovals(v: unknown): ObjectiveApproval[] {
  return rows(v).flatMap((r) => {
    const id = str(r.id) ?? str(r.approvalId)
    return id ? [{ id, title: str(r.title) }] : []
  })
}

export function normalizeOutcomes(v: unknown): ObjectiveOutcome[] {
  return rows(v).flatMap((r) => {
    const outcomeId = str(r.outcomeId)
    const verificationStatus = str(r.verificationStatus)?.toLowerCase()
    if (!outcomeId || !verificationStatus) return []
    const url = str(r.sourceUrl)
    return [{
      outcomeId,
      playRunId: str(r.playRunId),
      verificationStatus,
      confidence: num(r.confidence),
      value: num(r.value),
      verifiedAt: str(r.verifiedAt),
      // Only links the person can safely open.
      sourceUrl: url && /^https:\/\//i.test(url) ? url : null,
    }]
  })
}

/** Reads the `activity` block of Core's progress response. */
export function activityFromProgress(activity: unknown): ObjectiveActivity {
  if (!activity || typeof activity !== "object") return { state: "unavailable" }
  const a = activity as Record<string, unknown>
  if (!Array.isArray(a.runs) || !Array.isArray(a.approvals) || !Array.isArray(a.outcomes)) return { state: "unavailable" }
  return { state: "available", runs: normalizeRuns(a.runs), approvals: normalizeApprovals(a.approvals), outcomes: normalizeOutcomes(a.outcomes) }
}

/** Run status in words. "Finished" says the steps ran: it never says the objective moved. */
export function runStatusLabel(status: string): string {
  switch (status) {
    case "queued":
    case "pending":
      return "Queued"
    case "running":
    case "in_progress":
      return "Running"
    case "pending_approval":
    case "awaiting_approval":
    case "awaiting_admin_approval":
      return "Waiting for approval"
    case "verifying":
      return "Steps finished, checking the result"
    case "completed":
    case "succeeded":
    case "success":
      return "Steps finished"
    case "failed":
    case "error":
      return "Failed"
    case "cancelled":
    case "canceled":
    case "rejected":
      return "Stopped"
    default:
      return "Status not reported"
  }
}

export type OutcomeClaim = { label: string; showsValue: boolean }

/** Only a verified outcome shows a value. Everything else says what is still unknown. */
export function outcomeClaim(status: string): OutcomeClaim {
  if (status === "verified" || status === "verified_success" || status === "verified success") return { label: "Verified in the source system", showsValue: true }
  if (status === "awaiting_verification" || status === "pending" || status === "actioned" || status === "provider_acknowledged") return { label: "Done, awaiting verification", showsValue: false }
  if (status === "failed" || status === "unverified" || status === "verification_failed" || status === "not_verified") return { label: "Could not be verified", showsValue: false }
  return { label: "Verification not reported", showsValue: false }
}
