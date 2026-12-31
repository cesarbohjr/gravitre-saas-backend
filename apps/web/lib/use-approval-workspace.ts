"use client"

import { useCallback, useMemo, useRef, useState, useSyncExternalStore } from "react"
import useSWR from "swr"
import { useAuth } from "@/lib/auth-context"
import { fetcher } from "@/lib/fetcher"
import { ACCESS_REMOVED_MESSAGE, isMembershipDenied } from "@/lib/api-error-message"
import { getSelectedOrgFromStorage, ORG_STORAGE_KEY } from "@/lib/org-context"
import { getSelectedEnvironmentFromStorage, ENVIRONMENT_STORAGE_KEY } from "@/lib/environment-context"
import { WORKSPACE_SCOPE_CHANGED, type RequestWorkspaceScope } from "@/lib/request-workspace-scope"

export type ApprovalWorkspaceIdentity = { userId: string; workspace: string; key: string }

function readWorkspace(): string {
  const orgId = getSelectedOrgFromStorage()?.id
  return orgId ? JSON.stringify([orgId, getSelectedEnvironmentFromStorage()]) : ""
}

function subscribe(onChange: () => void) {
  const fromOtherTab = (event: StorageEvent) => {
    if (!event.key || event.key === ORG_STORAGE_KEY || event.key === ENVIRONMENT_STORAGE_KEY) onChange()
  }
  window.addEventListener("storage", fromOtherTab)
  window.addEventListener(WORKSPACE_SCOPE_CHANGED, onChange)
  window.addEventListener("gravitre:environment-changed", onChange)
  return () => {
    window.removeEventListener("storage", fromOtherTab)
    window.removeEventListener(WORKSPACE_SCOPE_CHANGED, onChange)
    window.removeEventListener("gravitre:environment-changed", onChange)
  }
}

export function useApprovalWorkspace() {
  const { user, loading } = useAuth()
  const workspace = useSyncExternalStore(subscribe, readWorkspace, () => "")
  const userId = user?.id
  const identity = useMemo<ApprovalWorkspaceIdentity | null>(() =>
    userId && workspace && !loading ? { userId, workspace, key: JSON.stringify([userId, workspace]) } : null,
  [userId, workspace, loading])
  return { identity, loading, signedIn: Boolean(userId), signedInAs: userId }
}

/** Capture one authenticated workspace until the owning view unmounts or switches. */
export function useActiveWorkspaceScope(identity: ApprovalWorkspaceIdentity | null) {
  // The identity this view last rendered with, written during render rather than in an effect. A workspace
  // switch can remount the view, and SWR starts the new workspace's read before an effect-updated ref holds the
  // new identity (it was still empty), so the new workspace's own read was rejected as "workspace changed" and
  // shown there as an error. Written during render, it only ever makes an OLDER identity stale sooner (fails
  // closed); the workspace check below still rejects any read whose workspace is no longer selected.
  const currentIdentity = useRef<string | null>(null)
  currentIdentity.current = identity?.key ?? null
  const isCurrent = useCallback(() => identity !== null &&
    currentIdentity.current === identity.key && readWorkspace() === identity.workspace, [identity])
  const scope = useMemo<RequestWorkspaceScope | undefined>(() => {
    if (!identity) return undefined
    const [orgId, environment] = JSON.parse(identity.workspace) as [string, string]
    return { orgId, environment, isCurrent }
  }, [identity, isCurrent])
  return { isCurrent, scope }
}

/** Both approval views share the same scoped reads and invalidate the same cache entries. */
export function useApprovalWorkspaceQueue(identity: ApprovalWorkspaceIdentity | null) {
  const { isCurrent, scope } = useActiveWorkspaceScope(identity)
  const read = useCallback((key: readonly [string, string, string]) =>
    fetcher<unknown>(key[0], { workspaceScope: scope }), [scope])
  const pending = useSWR(identity ? ["/api/approvals", identity.userId, identity.workspace] as const : null, read, {
    revalidateOnFocus: true,
    refreshInterval: 30_000,
    keepPreviousData: false,
  })
  const history = useSWR(identity ? ["/api/approvals?status=history", identity.userId, identity.workspace] as const : null, read, {
    revalidateOnFocus: false,
    refreshInterval: 120_000,
    keepPreviousData: false,
  })
  // Core says this person was removed, either while deciding or on the page's own refresh. SWR keeps what it had
  // on an error, so the requests are dropped here: they belong to a workspace this person can't see any more.
  const [lostKey, setLostKey] = useState<string | null>(null)
  const denied = (err: unknown) => err instanceof Error && isMembershipDenied(err.message)
  const accessLost = identity && (lostKey === identity.key || denied(pending.error) || denied(history.error)) ? ACCESS_REMOVED_MESSAGE : null
  /** True, and the queue is dropped, when this error says the person was removed. */
  const loseAccess = (err: unknown): boolean => {
    if (!identity || !denied(err)) return false
    setLostKey(identity.key)
    return true
  }
  return {
    pending: accessLost ? { ...pending, data: undefined } : pending,
    history: accessLost ? { ...history, data: undefined } : history,
    isCurrent, scope, accessLost, loseAccess,
  }
}
