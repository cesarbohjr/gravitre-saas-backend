import type { LucideIcon } from "lucide-react"
import {
  Megaphone,
  TrendingUp,
  PieChart,
  Database,
  Headphones,
  Brain,
} from "lucide-react"
import { ApiError, apiFetch } from "@/lib/fetcher"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import type { AgentJob, JobStatus } from "@/hooks/use-async-job"

export interface DemoAssignment {
  id: string
  title: string
  brief: string
  agent: { name: string; role: string; gradient: string; icon: LucideIcon }
  status: "running" | "completed" | "pending" | "failed" | "needs_approval"
  progress: number
  steps: { name: string; status: "done" | "running" | "pending" }[]
  createdAt: string
  completedAt?: string
  outputTypes: string[]
  destination: string
  confidence?: number
  currentStepDetail?: string
  reportContent?: string
  qualityChecks?: Array<{ label: string; status: "pass" | "warn" }>
  /** ISO timestamp from the job record, when known. */
  createdAtIso?: string
  /** Execution evidence reported by the job result; null fields were not reported. */
  evidence?: {
    toolCalls: number | null
    sources: number | null
    mode: "tools_executed" | "advisory_only" | "degraded" | null
    verified: boolean | null
  }
  /** Why the assignment cannot proceed (job error), when reported. */
  blocker?: string
  /** What the agent asked the operator, when it paused for a decision. */
  approvalPrompt?: string
  /** The job's own summary of what it delivered, when reported. */
  resultSummary?: string
  /** Agent id from the job result, when reported. */
  agentId?: string
  /** Status flag derived from the job's error / tool results (e.g. "Blocked by plan limit"). */
  flag?: { label: string; tone: "amber" | "red" | "brand" | "neutral"; needsLook: boolean } | null
  /** Reported tool-call outcomes; null when the job reported none. */
  actions?: { total: number; failed: number; succeeded: number } | null
  /** Raw job status, so cancelled and paused stay distinguishable. */
  jobStatus?: JobStatus
}

/** Production assignment shape (legacy name retained for compatibility). */
export type AssignmentRecord = DemoAssignment

const runtimeDemoAssignments = new Map<string, DemoAssignment>()

export function registerDemoAssignment(assignment: DemoAssignment): void {
  runtimeDemoAssignments.set(assignment.id, assignment)
}

export function listRuntimeDemoAssignments(): DemoAssignment[] {
  return Array.from(runtimeDemoAssignments.values())
}

export function inferAgentIconForRole(role: string): LucideIcon {
  const normalized = role.toLowerCase()
  if (normalized.includes("marketing")) return Megaphone
  if (normalized.includes("sales")) return TrendingUp
  if (normalized.includes("data")) return Database
  if (normalized.includes("finance")) return PieChart
  if (normalized.includes("support")) return Headphones
  return Brain
}

/** Optimistic assignments created locally before the API responds. */
export function getLocalAssignment(id: string): DemoAssignment | undefined {
  return runtimeDemoAssignments.get(id)
}

export type DemoApprovalState = {
  status: "approved" | "rejected"
  reason?: string
  at: string
}

const demoApprovalOverrides = new Map<string, DemoApprovalState>()

export function getDemoApprovalState(id: string): DemoApprovalState | undefined {
  return demoApprovalOverrides.get(id)
}

async function parseApiError(response: Response): Promise<string> {
  const payload = await response.json().catch(() => ({}))
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail?: unknown }).detail
    if (typeof detail === "string") return detail
    if (Array.isArray(detail) && detail.length > 0) {
      return String(detail[0])
    }
  }
  return `Request failed (${response.status})`
}

/**
 * Decisions keep Core's HTTP status on failure (`ApiError`), so a refusal Core answered is told
 * apart from no answer at all (a 5xx, a timeout, a lost connection), which may have gone through.
 * Pass the workspace scope the decision was made in so it is never sent to another workspace.
 */
export async function approveAssignment(id: string, notes?: string, workspaceScope?: RequestWorkspaceScope): Promise<AgentJob> {
  const response = await apiFetch(`/api/assignments/${id}/approve`, {
    workspaceScope,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ notes: notes ?? "" }),
  })
  if (response.ok) {
    return response.json() as Promise<AgentJob>
  }
  throw new ApiError(await parseApiError(response), response.status)
}

export async function rejectAssignment(id: string, reason: string, workspaceScope?: RequestWorkspaceScope): Promise<AgentJob> {
  const trimmed = reason.trim()
  if (!trimmed) {
    throw new Error("A rejection reason is required")
  }
  const response = await apiFetch(`/api/assignments/${id}/reject`, {
    workspaceScope,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason: trimmed }),
  })
  if (response.ok) {
    return response.json() as Promise<AgentJob>
  }
  throw new ApiError(await parseApiError(response), response.status)
}

export async function updateAssignmentDeliverable(id: string, content: string, workspaceScope?: RequestWorkspaceScope): Promise<AgentJob> {
  const response = await apiFetch(`/api/assignments/${id}/deliverable`, {
    workspaceScope,
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  })
  if (response.ok) {
    return response.json() as Promise<AgentJob>
  }
  throw new ApiError(await parseApiError(response), response.status)
}

/** Sends the deliverable to its destination: a write outside Gravitre. Never retried automatically. */
export async function pushAssignmentDeliverable(id: string, workspaceScope?: RequestWorkspaceScope): Promise<{ ok: boolean; destination?: string }> {
  const response = await apiFetch(`/api/assignments/${id}/push`, { workspaceScope, method: "POST" })
  if (response.ok) {
    return response.json() as Promise<{ ok: boolean; destination?: string }>
  }
  throw new ApiError(await parseApiError(response), response.status)
}

function mapDemoStatus(status: DemoAssignment["status"]): JobStatus {
  if (status === "running") return "running"
  if (status === "completed") return "completed"
  if (status === "failed") return "failed"
  if (status === "needs_approval") return "completed"
  return "queued"
}

export function demoAssignmentToAgentJob(demo: DemoAssignment): AgentJob {
  const mappedStatus = mapDemoStatus(demo.status)
  const override = demoApprovalOverrides.get(demo.id)
  const requiresApproval = demo.status === "needs_approval" && override?.status !== "approved"
  const resultBase = {
    task: { description: demo.brief, status: override?.status === "approved" ? "completed" : demo.status },
    analysis_summary: demo.brief,
    finding_description: demo.brief,
    action_title: demo.title,
    action_description: `Deliverables: ${demo.outputTypes.join(", ")} → ${demo.destination}`,
    progress_percent: demo.progress,
    confidence: demo.confidence != null ? demo.confidence / 100 : undefined,
    requires_approval: requiresApproval,
    agent_name: demo.agent.name,
    summary: demo.brief,
    answer: demo.reportContent ?? demo.brief,
    recommended_actions: demo.steps.map((step) => step.name),
    react_trace: demo.steps.map((step, index) => ({
      iteration: index + 1,
      thought: step.name,
      action:
        step.status === "done"
          ? "Completed"
          : step.status === "running"
            ? "Running"
            : "Pending",
      observation:
        step.status === "running" && demo.currentStepDetail
          ? demo.currentStepDetail
          : step.status === "done"
            ? `${step.name} completed`
            : undefined,
    })),
  }
  if (override?.status === "approved") {
    Object.assign(resultBase, {
      approval_status: "approved",
      requires_approval: false,
      approved_at: override.at,
    })
  }
  if (override?.status === "rejected") {
    Object.assign(resultBase, {
      approval_status: "rejected",
      requires_approval: false,
      rejection_reason: override.reason,
      rejected_at: override.at,
    })
  }
  return {
    jobId: demo.id,
    kind: "operator_task",
    status:
      override?.status === "rejected"
        ? "cancelled"
        : override?.status === "approved" || mappedStatus === "completed"
          ? "completed"
          : mappedStatus,
    sessionId: null,
    result: resultBase,
    error:
      override?.status === "rejected"
        ? override.reason ?? "Rejected by reviewer"
        : demo.status === "failed"
          ? "Task failed during report generation."
          : null,
    attempts: 1,
    createdAt: new Date().toISOString(),
    finishedAt:
      mappedStatus === "completed" || mappedStatus === "failed" || override
        ? new Date().toISOString()
        : null,
  }
}

/**
 * Reads one assignment in the workspace it was opened in. Core's answer is kept: a 403 stays a
 * refusal and a 404 stays "not found", and a lost connection is neither. Nothing local stands in
 * for Core's record.
 */
export async function fetchAssignmentJob(id: string, workspaceScope?: RequestWorkspaceScope): Promise<AgentJob> {
  const response = await apiFetch(`/api/agent-jobs/${encodeURIComponent(id)}`, { workspaceScope })
  if (response.ok) {
    return response.json() as Promise<AgentJob>
  }
  throw new ApiError(await parseApiError(response), response.status)
}
