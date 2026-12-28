import { WORKSPACE_SCOPE_CHANGED } from "@/lib/request-workspace-scope"

export const DEFAULT_DEMO_ORG_ID = "00000000-0000-0000-0000-000000000001"
export const SECONDARY_DEMO_ORG_ID = "11111111-1111-4111-8111-111111111111"

export const ORG_STORAGE_KEY = "gravitre:selectedOrg"
/** The selected workspace was renamed. Same workspace, so nothing else has to reload. */
export const WORKSPACE_RENAMED = "gravitre:workspace-renamed"
export const PLATFORM_ORG_VIEW_KEY = "gravitre:platformOrgView"

export interface SelectedOrg {
  id: string
  name: string
}

export interface PlatformOrgViewState {
  active: boolean
  returnOrg?: SelectedOrg | null
  returnPath?: string
}

let cachedOrgId: string | null | undefined
/** The selected workspace, once the person's own memberships were seen to include it. */
let confirmedOrgId: string | null = null

/** Legacy demo org ids — only purge when they are not in the user's membership list. */
export function purgeStaleDemoOrgFromStorage(validMembershipIds?: Set<string>): boolean {
  if (typeof window === "undefined") return false
  const stored = getSelectedOrgFromStorage()
  if (!stored?.id) return false

  const isLegacyDemo =
    stored.id === DEFAULT_DEMO_ORG_ID || stored.id === SECONDARY_DEMO_ORG_ID
  if (!isLegacyDemo) return false

  if (validMembershipIds?.has(stored.id)) {
    return false
  }

  window.localStorage.removeItem(ORG_STORAGE_KEY)
  cachedOrgId = undefined
  return true
}

export function invalidateOrgCache() {
  cachedOrgId = undefined
}

/** Drop local org selection — used when the API rejects x-org-id as non-member. */
export function clearSelectedOrgFromStorage(): void {
  if (typeof window === "undefined") return
  const hadSelection = window.localStorage.getItem(ORG_STORAGE_KEY) !== null
  window.localStorage.removeItem(ORG_STORAGE_KEY)
  cachedOrgId = undefined
  if (hadSelection) window.dispatchEvent(new Event(WORKSPACE_SCOPE_CHANGED))
}

/**
 * Recover from a 403 "Not a member of the requested organization".
 * Clears the stale selection and re-resolves from authoritative memberships.
 * Returns the replacement org id, or null if none.
 *
 * `refusedOrgId` is the workspace the refused request was sent to. If another one is selected by now, the answer is
 * late: it says nothing about the current workspace, so nothing changes.
 */
export async function recoverSelectedOrgAfterMembershipDenied(refusedOrgId?: string | null): Promise<string | null> {
  const lost = getSelectedOrgFromStorage()?.id
  if (refusedOrgId && lost && refusedOrgId !== lost) return null
  // Only a workspace this person was seen to belong to can have been taken away. A leftover from another account can't.
  const wasMember = Boolean(lost) && lost === confirmedOrgId
  confirmedOrgId = null
  clearSelectedOrgFromStorage()
  invalidateOrgCache()
  const next = await ensureSelectedOrg(true)
  // Every open tab now leaves the page that was refused, for another workspace or none, so the reason is kept beside them.
  if (wasMember && next !== lost) noteAccessRemoved(true)
  return next
}

const ACCESS_REMOVED_KEY = "gravitre:accessRemoved"
export const ACCESS_REMOVED_CHANGED = "gravitre:access-removed-changed"

/** The workspace someone was using refused them as a non-member. Shared by every tab; ends once they choose a workspace. */
export function noteAccessRemoved(removed: boolean): void {
  if (typeof window === "undefined" || removed === wasAccessRemoved()) return
  if (removed) window.localStorage.setItem(ACCESS_REMOVED_KEY, "1")
  else window.localStorage.removeItem(ACCESS_REMOVED_KEY)
  window.dispatchEvent(new Event(ACCESS_REMOVED_CHANGED))
}

export function wasAccessRemoved(): boolean {
  return typeof window !== "undefined" && window.localStorage.getItem(ACCESS_REMOVED_KEY) !== null
}

/** Synchronous org id from cache or localStorage — avoids blocking first API fetch. */
export function getQuickOrgId(): string | null {
  if (typeof window === "undefined") return null
  if (cachedOrgId) return cachedOrgId
  const stored = getSelectedOrgFromStorage()?.id ?? null
  if (stored) cachedOrgId = stored
  return stored
}

export function getSelectedOrgFromStorage(): SelectedOrg | null {
  if (typeof window === "undefined") return null
  const raw = window.localStorage.getItem(ORG_STORAGE_KEY)
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw) as Partial<SelectedOrg>
    if (!parsed.id || !parsed.name) return null
    return { id: parsed.id, name: parsed.name }
  } catch {
    return null
  }
}

export function setSelectedOrgInStorage(org: SelectedOrg) {
  if (typeof window === "undefined") return
  window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify(org))
  cachedOrgId = org.id
  noteAccessRemoved(false)
  window.dispatchEvent(new Event(WORKSPACE_SCOPE_CHANGED))
}

export function getPlatformOrgViewState(): PlatformOrgViewState | null {
  if (typeof window === "undefined") return null
  const raw = window.localStorage.getItem(PLATFORM_ORG_VIEW_KEY)
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw) as Partial<PlatformOrgViewState>
    if (!parsed.active) return null
    return {
      active: true,
      returnOrg: parsed.returnOrg ?? null,
      returnPath: parsed.returnPath ?? "/platform/cs-workspace",
    }
  } catch {
    return null
  }
}

/** Platform admin: switch org context to inspect a tenant CS dashboard. */
export function enterPlatformOrgView(tenant: SelectedOrg, returnPath = "/platform/cs-workspace") {
  if (typeof window === "undefined") return
  const existing = getPlatformOrgViewState()
  if (existing?.active) {
    setSelectedOrgInStorage(tenant)
    invalidateOrgCache()
    return
  }
  const current = getSelectedOrgFromStorage()
  const payload: PlatformOrgViewState = {
    active: true,
    returnOrg: current,
    returnPath,
  }
  window.localStorage.setItem(PLATFORM_ORG_VIEW_KEY, JSON.stringify(payload))
  setSelectedOrgInStorage(tenant)
  invalidateOrgCache()
}

/** Exit platform tenant view and restore the prior org selection. */
export function exitPlatformOrgView(): SelectedOrg | null {
  if (typeof window === "undefined") return null
  const state = getPlatformOrgViewState()
  window.localStorage.removeItem(PLATFORM_ORG_VIEW_KEY)
  const restore = state?.returnOrg ?? null
  if (restore?.id) {
    setSelectedOrgInStorage(restore)
  } else {
    window.localStorage.removeItem(ORG_STORAGE_KEY)
  }
  invalidateOrgCache()
  return restore
}

export function navigateToPlatformOrgView(
  tenant: SelectedOrg,
  targetPath = "/settings/enterprise?tab=cs",
  returnPath = "/platform/cs-workspace",
) {
  enterPlatformOrgView(tenant, returnPath)
  window.location.assign(targetPath)
}

export function navigateFromPlatformOrgView(fallbackPath = "/platform/cs-workspace") {
  const state = getPlatformOrgViewState()
  exitPlatformOrgView()
  window.location.assign(state?.returnPath || fallbackPath)
}

function pickPreferredOrg(
  rows: Array<{ id: string; name?: string | null }>,
  preferredOrgId?: string | null,
): SelectedOrg | null {
  if (rows.length === 0) return null

  if (preferredOrgId) {
    const match = rows.find((org) => org.id === preferredOrgId)
    if (match?.id) {
      return { id: match.id, name: match.name || "Organization" }
    }
  }

  const nonDemo = rows.find(
    (org) => org.id !== DEFAULT_DEMO_ORG_ID && org.id !== SECONDARY_DEMO_ORG_ID,
  )
  const chosen = nonDemo ?? rows[0]
  if (!chosen?.id) return null
  return { id: chosen.id, name: chosen.name || "Organization" }
}

async function resolveOrgFromAuthMe(): Promise<string | null> {
  try {
    const { authApi } = await import("@/lib/api")
    const me = await authApi.me()
    const orgRows =
      (me as { organizations?: Array<{ id: string; name?: string | null }> }).organizations ?? []
    const preferredOrgId = (me as { org_id?: string | null }).org_id ?? null
    const selected = pickPreferredOrg(orgRows, preferredOrgId)
    if (!selected) return null
    setSelectedOrgInStorage(selected)
    cachedOrgId = selected.id
    confirmedOrgId = selected.id
    return selected.id
  } catch {
    return null
  }
}

let syncInFlight: Promise<string | null> | null = null

/**
 * Resolve org id from the user's memberships (authoritative).
 * Falls back to /api/auth/me when the backend organizations list is unavailable.
 */
export async function ensureSelectedOrg(force = false): Promise<string | null> {
  if (typeof window === "undefined") return null
  // Always coalesce concurrent callers — force must not spawn parallel list() storms.
  if (syncInFlight) return syncInFlight
  if (!force && cachedOrgId !== undefined) return cachedOrgId

  syncInFlight = (async () => {
    try {
      const platformView = getPlatformOrgViewState()
      if (platformView?.active) {
        const stored = getSelectedOrgFromStorage()
        if (stored?.id) {
          cachedOrgId = stored.id
          return stored.id
        }
      }

      const { organizationsApi } = await import("@/lib/api")
      const { organizations } = await organizationsApi.list()
      const rows = organizations ?? []
      const membershipIds = new Set(rows.map((org) => org.id))

      purgeStaleDemoOrgFromStorage(membershipIds)

      if (membershipIds.size === 0) {
        const fromMe = await resolveOrgFromAuthMe()
        cachedOrgId = fromMe
        return fromMe
      }

      const stored = getSelectedOrgFromStorage()
      if (stored?.id && membershipIds.has(stored.id)) {
        cachedOrgId = stored.id
        confirmedOrgId = stored.id
        const name = rows.find((org) => org.id === stored.id)?.name
        if (name && name !== stored.name) {
          window.localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: stored.id, name }))
          window.dispatchEvent(new Event(WORKSPACE_RENAMED))
        }
        return stored.id
      }

      const first = pickPreferredOrg(rows)
      if (first) {
        setSelectedOrgInStorage(first)
        cachedOrgId = first.id
        confirmedOrgId = first.id
        return first.id
      }

      cachedOrgId = null
      return null
    } catch {
      const fromMe = await resolveOrgFromAuthMe()
      if (fromMe) {
        cachedOrgId = fromMe
        return fromMe
      }
      purgeStaleDemoOrgFromStorage()
      cachedOrgId = null
      return null
    } finally {
      syncInFlight = null
    }
  })()

  return syncInFlight
}

/** Chat requests must not send a stale body org_id — backend resolves org from JWT. */
export function buildChatOrgPayload(): Record<string, never> {
  return {}
}
