"use client"

import { useEffect, useMemo, useSyncExternalStore } from "react"
import useSWR, { mutate as mutateGlobal } from "swr"
import { fetcher as apiFetcher } from "@/lib/fetcher"
import { useAuth } from "@/lib/auth-context"
import { getSelectedOrgFromStorage, invalidateOrgCache, ORG_STORAGE_KEY } from "@/lib/org-context"
import { WORKSPACE_SCOPE_CHANGED } from "@/lib/request-workspace-scope"
import { readCachedOrgAdmin, writeCachedOrgAdmin } from "@/lib/org-gate-cache"

type AuthMeResponse = {
  /** The org Core resolved this answer for (the selected org, from the request's org context). */
  org_id?: string | null
  /** Membership role in `org_id`. */
  role?: string
  platformAdmin?: boolean
  organizations?: Array<{ id?: string; role?: string }>
}

const LITE_MEMBERSHIP_KEY = "/api/settings/lite-membership"
const AUTH_ME_KEY = "/api/auth/me"

/**
 * Ask Core again for the role in the selected workspace, e.g. after Core refused an
 * admin-only write with 403. Controls follow the fresh answer; nothing is retried.
 */
export function revalidateOrgRole(): Promise<unknown> {
  return Promise.all([mutateGlobal(LITE_MEMBERSHIP_KEY), mutateGlobal(AUTH_ME_KEY)])
}

type LiteMembershipResponse = {
  is_admin?: boolean
}

function isAdminRole(role: string | undefined | null): boolean {
  const normalized = String(role ?? "").trim().toLowerCase()
  return normalized === "admin" || normalized === "owner"
}

export interface OrgAdminState {
  /**
   * Server-confirmed admin in this session (never from cache). Gate admin-only
   * *actions* (mutations, admin-only controls) on this. The backend enforces
   * the role regardless.
   */
  isAdmin: boolean
  /**
   * Server-confirmed owner/admin of the selected org, or platform admin: the rule Core's
   * `require_admin` applies. Unlike `isAdmin`, a department manager does not qualify.
   * Gate controls whose routes use `require_admin` on this; Core still enforces it.
   */
  isWorkspaceAdmin: boolean
  /**
   * Best current answer, for deciding what to *show* (e.g. admin nav entries
   * and admin sections): the server's answer once it arrives, otherwise the
   * last confirmed answer cached for this user + org. Corrects itself when the
   * fresh answer differs.
   */
  showAdmin: boolean
  /** The server's answer has arrived (a positive from either endpoint, or both settled). */
  confirmed: boolean
  /** Either role request is still in flight (pre-cache semantics). */
  loading: boolean
  /** Nothing is known yet: no server answer and nothing cached for this user + org. */
  pending: boolean
}

/**
 * The selected org, re-read whenever it changes (in this tab, or in another one through
 * storage), so the fail-closed check below never keeps a stale or briefly empty selection.
 */
function subscribeToSelectedOrg(onChange: () => void): () => void {
  const fromOtherTab = (event: StorageEvent) => {
    if (event.key !== null && event.key !== ORG_STORAGE_KEY) return
    // The in-memory copy belongs to this tab's old selection; read storage again.
    invalidateOrgCache()
    onChange()
  }
  window.addEventListener(WORKSPACE_SCOPE_CHANGED, onChange)
  window.addEventListener("storage", fromOtherTab)
  return () => {
    window.removeEventListener(WORKSPACE_SCOPE_CHANGED, onChange)
    window.removeEventListener("storage", fromOtherTab)
  }
}
// The same source the fetcher uses for x-org-id, so the role is judged for the org requests go to.
const readSelectedOrg = (): string | null => getSelectedOrgFromStorage()?.id || null
const noSelectedOrgOnServer = (): string | null => null

/**
 * Org-scoped admin (owner/admin in organization_members) — not Supabase session metadata.
 *
 * Pages render optimistically from `showAdmin` / `pending`: with a cached
 * answer for this user + org they show their layout and admin sections from
 * the first render, and only admin-only controls wait for `isAdmin`.
 */
export function useOrgAdmin(): OrgAdminState {
  const { user, loading: authLoading } = useAuth()
  const userId = user?.id ?? null
  const orgId = useSyncExternalStore(subscribeToSelectedOrg, readSelectedOrg, noSelectedOrgOnServer)

  const { data: membership, error: membershipError, isLoading: membershipLoading } = useSWR<LiteMembershipResponse>(
    user ? LITE_MEMBERSHIP_KEY : null,
    apiFetcher,
    { revalidateOnFocus: false },
  )
  const { data: meData, error: meError, isLoading: meLoading } = useSWR<AuthMeResponse>(
    user ? AUTH_ME_KEY : null,
    apiFetcher,
    { revalidateOnFocus: false },
  )

  // The cache lives in this browser's storage, which the server can't see. Read it only after hydration, so
  // the first client render matches the server's HTML (otherwise every admin reload of a Settings page fails
  // hydration), then show the cached answer straight after.
  const hydrated = useSyncExternalStore(noSubscription, isClient, isServer)
  const cached = useMemo(() => (hydrated ? readCachedOrgAdmin(userId, orgId) : null), [hydrated, userId, orgId])

  // Only the selected org's role counts: being admin of another org grants nothing here.
  // Fail closed: with no selected workspace, or an auth/me answer that names no org or a
  // different one, the answer cannot be tied to the workspace a write would go to.
  // (Core's require_admin also refuses a request without org context, platform admins included.)
  const meIsForSelectedOrg = Boolean(orgId) && Boolean(meData?.org_id) && meData?.org_id === orgId
  const selectedOrgRole = meIsForSelectedOrg
    ? meData?.role ?? meData?.organizations?.find((org) => org.id === orgId)?.role
    : undefined
  const isWorkspaceAdmin = meIsForSelectedOrg && (meData?.platformAdmin === true || isAdminRole(selectedOrgRole))
  const freshPositive = membership?.is_admin === true || isAdminRole(selectedOrgRole)
  const membershipSettled = membership !== undefined || membershipError !== undefined
  const meSettled = meData !== undefined || meError !== undefined
  const settled = Boolean(user) && !membershipLoading && !meLoading && membershipSettled && meSettled
  // A positive from either endpoint is authoritative on its own; a negative
  // needs both answers in.
  const confirmed = freshPositive || settled
  const gotAnswer = membership !== undefined || meData !== undefined

  useEffect(() => {
    if (!userId || !confirmed || !gotAnswer) return
    // Only persist real answers — a transient double failure must not flip a
    // cached admin to non-admin.
    writeCachedOrgAdmin(userId, orgId, freshPositive)
  }, [userId, orgId, confirmed, gotAnswer, freshPositive])

  return {
    isAdmin: freshPositive,
    isWorkspaceAdmin,
    showAdmin: confirmed ? freshPositive : cached === true,
    confirmed,
    loading: authLoading || membershipLoading || meLoading,
    pending: authLoading || (Boolean(user) && !confirmed && cached === undefined),
  }
}

function noSubscription(): () => void {
  return () => {}
}
const isClient = () => true
const isServer = () => false
