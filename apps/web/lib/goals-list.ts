import { apiFetch } from "@/lib/fetcher"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"

export const GOALS_REFRESH_KEY = "goals-list"

export type GoalStatus =
  | "draft"
  | "active"
  | "paused"
  | "completed"
  | "cancelled"

export interface GoalRecord {
  id: string
  objective: string
  category?: string | null
  priority?: string | null
  frequency?: string | null
  department?: string | null
  status: GoalStatus
  connectedSystems?: string[]
  successMetrics?: Record<string, unknown>
  createdAt?: string
  updatedAt?: string
}

/** `workspaceScope` pins the read to the workspace the caller keyed it by. */
export async function fetchGoalList(workspaceScope?: RequestWorkspaceScope): Promise<GoalRecord[]> {
  const response = await apiFetch("/api/goals", { workspaceScope })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { error?: string }
    throw new Error(body.error ?? `Failed to load goals (${response.status})`)
  }
  const payload = (await response.json()) as { goals?: GoalRecord[] }
  if (!Array.isArray(payload.goals))
    throw new Error("The server did not return a goal list")
  return payload.goals
}
