import { getSelectedEnvironmentFromStorage } from "@/lib/environment-context"
import { getSelectedOrgFromStorage } from "@/lib/org-context"

export const PLAN_REQUIRED_EVENT = "gravitre:plan-required"

export type PlanRequiredDetail = {
  error?: string
  subscription_status?: string
  message?: string
  upgrade_url?: string
}

const STORAGE_KEY = "gravitre-plan-required"

/** The org and environment a request was sent for (its `x-org-id` and `x-environment`). */
export type PlanRequiredOrigin = { orgId: string | null; environment: string | null }

/**
 * Whether an answer about `origin` still describes the selected workspace. A 402 that
 * arrives after a switch (in this tab or another) is about the old workspace only.
 */
export function isCurrentPlanOrigin(origin: PlanRequiredOrigin): boolean {
  try {
    const orgId = getSelectedOrgFromStorage()?.id ?? null
    if (origin.orgId !== orgId) return false
    return origin.environment === null || origin.environment === getSelectedEnvironmentFromStorage()
  } catch {
    return false
  }
}

/** Core answers billing per org and environment: a plan-required answer belongs to the workspace it came from. */
function currentWorkspace(): string | null {
  try {
    const orgId = getSelectedOrgFromStorage()?.id
    return orgId ? JSON.stringify([orgId, getSelectedEnvironmentFromStorage()]) : null
  } catch {
    return null
  }
}

export function persistPlanRequired(detail: PlanRequiredDetail) {
  if (typeof window === "undefined") return
  const workspace = currentWorkspace()
  if (!workspace) return
  window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ workspace, detail }))
}

export function emitPlanRequired(
  detail: PlanRequiredDetail,
  options?: { dispatchEvent?: boolean; origin?: PlanRequiredOrigin },
) {
  if (typeof window === "undefined") return
  // Neither stored nor shown: it would block or upsell the workspace now selected.
  if (options?.origin && !isCurrentPlanOrigin(options.origin)) return
  persistPlanRequired(detail)
  if (options?.dispatchEvent !== false) {
    window.dispatchEvent(new CustomEvent(PLAN_REQUIRED_EVENT, { detail }))
  }
}

export function readStoredPlanRequired(): PlanRequiredDetail | null {
  if (typeof window === "undefined") return null
  const raw = window.sessionStorage.getItem(STORAGE_KEY)
  if (!raw) return null
  try {
    const stored = JSON.parse(raw) as { workspace?: unknown; detail?: PlanRequiredDetail } | null
    // Another workspace's answer, or one saved before answers were scoped, says nothing about this one.
    const workspace = currentWorkspace()
    if (!stored || !workspace || stored.workspace !== workspace || !stored.detail) return null
    return stored.detail
  } catch {
    return null
  }
}

export function clearStoredPlanRequired() {
  if (typeof window === "undefined") return
  window.sessionStorage.removeItem(STORAGE_KEY)
}
