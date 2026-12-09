import { getSelectedEnvironmentFromStorage } from "@/lib/environment-context"
import { getSelectedOrgFromStorage } from "@/lib/org-context"

/**
 * Last-known /api/billing/status per user and workspace, so the app shell can
 * render on repeat visits instead of holding a full-screen loader for the
 * billing round trip (production p75 ~1.4s) before any page content mounts.
 *
 * Core answers billing status per organization and environment, so the cached
 * value is kept under the same scope: after a switch, one workspace's trial or
 * plan state is never shown in another. With no workspace selected nothing is
 * cached and the shell waits for the network.
 *
 * The cached value is only a starting point: the shell still revalidates on
 * every load and redirects or shows the expired-trial banner as soon as the
 * fresh status says so. The backend enforces access on its own regardless.
 */
const KEY_PREFIX = "gravitre-billing-status:"
const MAX_AGE_MS = 24 * 60 * 60 * 1000

function cacheKey(userId: string | undefined | null): string | null {
  if (!userId || typeof window === "undefined") return null
  try {
    const orgId = getSelectedOrgFromStorage()?.id
    if (!orgId) return null
    return `${KEY_PREFIX}${JSON.stringify([userId, orgId, getSelectedEnvironmentFromStorage()])}`
  } catch {
    return null
  }
}

export function readCachedBillingStatus<T>(userId: string | undefined | null): T | undefined {
  const key = cacheKey(userId)
  if (!key) return undefined
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) return undefined
    const parsed = JSON.parse(raw) as { savedAt?: number; value?: T }
    if (!parsed?.savedAt || Date.now() - parsed.savedAt > MAX_AGE_MS) return undefined
    return parsed.value
  } catch {
    return undefined
  }
}

export function writeCachedBillingStatus(userId: string | undefined | null, value: unknown): void {
  const key = cacheKey(userId)
  if (!key || value === undefined) return
  try {
    // The entry from before this cache was scoped belongs to no known workspace.
    window.localStorage.removeItem(KEY_PREFIX + userId)
    window.localStorage.setItem(key, JSON.stringify({ savedAt: Date.now(), value }))
  } catch {
    // Storage full or blocked: the shell just waits for the network as before.
  }
}

export function clearCachedBillingStatus(userId: string | undefined | null): void {
  if (!userId || typeof window === "undefined") return
  try {
    window.localStorage.removeItem(KEY_PREFIX + userId)
    const key = cacheKey(userId)
    if (key) window.localStorage.removeItem(key)
  } catch {
    // ignore
  }
}
