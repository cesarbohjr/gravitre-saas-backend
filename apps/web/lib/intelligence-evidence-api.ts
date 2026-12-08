/** Dedicated Intelligence API additions, isolated from the shared client merge surface. */
import { ApiError, fetcher, apiFetch } from "@/lib/fetcher"
import { extractApiErrorMessage } from "@/lib/api-error-message"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"

function apiUrl(path: string): string {
  const base = (process.env.NEXT_PUBLIC_API_URL || "").trim().replace(/\/+$/, "")
  if (!base) return path
  return path.startsWith("/api/") && base.endsWith("/api") ? `${base}${path.slice(4)}` : `${base}${path}`
}

async function postJson<T>(url: string, data: unknown, workspaceScope?: RequestWorkspaceScope): Promise<T> {
  const response = await apiFetch(url, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    workspaceScope,
  })
  if (!response.ok) {
    // Keep Core's status and reason, so a refusal can be told apart from an unknown result.
    let detail: string | null = null
    try { detail = extractApiErrorMessage(await response.json()) } catch { detail = null }
    throw new ApiError(detail || `Request failed: ${response.status}`, response.status)
  }
  return (await response.json()) as T
}

export type EvidenceRecommendation = {
  id: string
  title: string
  description: string
  kind: string
  sources: Array<{ connector_id: string; object_type: string; external_id: string }>
  recommended_play_key: string
  advisory_only: boolean
  approval_required: boolean
  business_impact: number | null
  outcome_verified: boolean
  /** What was matched and how firmly: `exact_key` is a confirmed match, `candidate` is not. */
  finding?: { shared_identity_kind?: string; record_count?: number; evidence_strength?: "exact_key" | "candidate" | string }
  /** No claim that the Play will cause a change unless this is true. */
  causal_claim?: boolean
}

export const intelligenceEvidenceApi = {
  sweepUsage: () => fetcher<{
    period: string
    limit: number
    used: number
    remaining: number
    unit: string
  }>(apiUrl("/api/intelligence/overview/sweep-usage")),
  /** Pass the active workspace so the read is refused, not misattributed, after a switch. */
  evidenceRecommendations: (workspaceScope?: RequestWorkspaceScope) =>
    fetcher<{ recommendations: EvidenceRecommendation[]; count: number; advisoryOnly: boolean }>(
      apiUrl("/api/intelligence/overview/evidence-recommendations"),
      { workspaceScope },
    ),
  evidenceRecommendationHandoffs: (recommendationId: string, workspaceScope?: RequestWorkspaceScope) =>
    fetcher<{
      recommendationId: string
      handoffs: Array<{
        handoffId: string
        playKey: string
        playRunId: string | null
        status: string
        verifiedBusinessOutcome: boolean
        outcomes: Array<{ outcomeId: string; verified: boolean; verificationState: string }>
      }>
      count: number
    }>(apiUrl(`/api/intelligence/overview/evidence-recommendations/${encodeURIComponent(recommendationId)}/handoffs`), { workspaceScope }),
  /** Starts a governed Play run, so it always names the workspace it is for. */
  runEvidenceRecommendation: (recommendationId: string, installationId: string, workspaceScope: RequestWorkspaceScope) =>
    postJson<{
      recommendationId: string
      playKey: string
      playRun: Record<string, unknown>
      verifiedBusinessOutcome: boolean
      outcomesHref: string
    }>(
      apiUrl(`/api/intelligence/overview/evidence-recommendations/${encodeURIComponent(recommendationId)}/play-runs`),
      { installation_id: installationId },
      workspaceScope,
    ),
}
