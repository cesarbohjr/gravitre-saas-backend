import { apiFetch } from "@/lib/fetcher"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"

/** Plays whose values come from the business briefing that suggested them, so they start only from there. */
const FROM_BRIEFING: Record<string, string> = {
  marketing_to_sales_move_budget: "The amount and campaigns are those of your latest briefing.",
  deliveries_plan_earlier: "The order, its delivery and the date are those of your latest briefing.",
  renewals_follow_up: "The customer, the date and the text of the task are those of your latest briefing.",
}
export const startsFromBriefing = (playKey: string): boolean => playKey in FROM_BRIEFING
/** What the briefing decides for such a Play, in words. */
export const takenFromBriefing = (playKey: string): string => FROM_BRIEFING[playKey] ?? ""

export type PlayOperatingMode = "OBSERVE" | "RECOMMEND" | "ACT WITH APPROVAL" | "ACT WITHIN POLICY"
export type PlayInstallation = { id: string; goalId?: string | null; operatingMode: PlayOperatingMode; status: string }
export type PlayInstallationResponse = { installation: PlayInstallation | null }

export function playDetailEndpoint(key: string, segment: "readiness" | "installation" | "outcomes" | "runs") {
  return `/api/plays/${encodeURIComponent(key)}/${segment}`
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null
}

function canonicalUUID(value: unknown): value is string {
  return typeof value === "string" && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value)
}

export function readScopedPlayInstallation(
  value: unknown, playKey: string, scope: RequestWorkspaceScope,
): PlayInstallationResponse {
  const body = asRecord(value)
  if (body?.installation === null) return { installation: null }
  const row = asRecord(body?.installation)
  if (!row || !canonicalUUID(row.id) || row.orgId !== scope.orgId || row.environmentName !== scope.environment ||
      row.playKey !== playKey || (row.goalId != null && !canonicalUUID(row.goalId)) ||
      (row.operatingMode !== "OBSERVE" && row.operatingMode !== "RECOMMEND" &&
       row.operatingMode !== "ACT WITH APPROVAL" && row.operatingMode !== "ACT WITHIN POLICY") ||
      typeof row.status !== "string") {
    throw new Error("Play setup does not match this workspace.")
  }
  return { installation: { id: row.id, operatingMode: row.operatingMode, goalId: row.goalId as string | null, status: row.status } }
}

export function parsePlayRunHandoff(value: unknown) {
  const row = asRecord(value)
  if (!row || row.executionAuthority !== "canonical_workflow_runtime" ||
      row.operatingMode !== "ACT WITH APPROVAL" || !canonicalUUID(row.playRunId) ||
      (row.status !== "awaiting_approval" && row.status !== "running") ||
      !Array.isArray(row.workflowRuns) || row.workflowRuns.length === 0) return null
  const approvals = new Set<string>()
  for (const value of row.workflowRuns) {
    const workflow = asRecord(value)
    if (!workflow || !canonicalUUID(workflow.runId) || typeof workflow.approvalRequired !== "boolean" ||
        typeof workflow.status !== "string" || !workflow.status.trim() ||
        (workflow.status === "pending_approval") !== workflow.approvalRequired) return null
    if (workflow.approvalRequired) approvals.add(workflow.runId.toLowerCase())
  }
  if ((row.status === "awaiting_approval") !== (approvals.size > 0)) return null
  return {
    id: row.playRunId,
    status: row.status,
    approvals: [...approvals].map((id) => ({ id, href: `/runs/${id}` })),
  }
}

export class PlayRequestRejected extends Error {}

async function playMutation(
  url: string, method: "PUT" | "POST", body: Record<string, unknown>, scope: RequestWorkspaceScope,
) {
  const response = await apiFetch(url, {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), workspaceScope: scope,
  })
  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = asRecord(payload)?.detail ?? asRecord(payload)?.error
    const message = typeof detail === "string" ? detail : "Could not complete the Play request"
    // A timeout, a conflicting run, or a service failure does not establish
    // that no workflow in this multi-workflow request was already created.
    if (response.status >= 500 || response.status === 408 || (method === "POST" && response.status === 409)) {
      throw new Error(message)
    }
    throw new PlayRequestRejected(message)
  }
  return payload
}

export async function savePlaySetup(
  playKey: string, body: { playVersion: string; operatingMode: PlayOperatingMode; goalId: string | null },
  scope: RequestWorkspaceScope,
): Promise<PlayInstallationResponse> {
  const payload = await playMutation(playDetailEndpoint(playKey, "installation"), "PUT", { ...body, status: "ready" }, scope)
  const saved = readScopedPlayInstallation(payload, playKey, scope)
  const row = saved.installation
  if (!row || row.operatingMode !== body.operatingMode || (row.goalId ?? null) !== body.goalId || row.status !== "ready") {
    throw new Error("Setup save could not be confirmed. Refresh this Play before running it.")
  }
  return saved
}

export async function startPlayWithApproval(playKey: string, installationId: string, scope: RequestWorkspaceScope, briefingId: string | null = null, briefingItem: string | null = null) {
  return parsePlayRunHandoff(await playMutation(playDetailEndpoint(playKey, "runs"), "POST", { installationId, ...(briefingId ? { briefingId, ...(briefingItem ? { briefingItem } : {}) } : {}) }, scope))
}
