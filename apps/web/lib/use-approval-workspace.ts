"use client"

import { useCallback, useMemo, useRef, useSyncExternalStore } from "react"
import useSWR from "swr"
import { useAuth } from "@/lib/auth-context"
import { fetcher } from "@/lib/fetcher"
import { type RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { readSelectedWorkspace, subscribeSelectedWorkspace } from "@/lib/selected-workspace"

export type ApprovalWorkspaceIdentity = { userId: string; workspace: string; key: string }

const readWorkspace = readSelectedWorkspace
const subscribe = subscribeSelectedWorkspace

export function useApprovalWorkspace() {
  const { user, loading } = useAuth()
  const workspace = useSyncExternalStore(subscribe, readWorkspace, () => "")
  const userId = user?.id
  const identity = useMemo<ApprovalWorkspaceIdentity | null>(() =>
    userId && workspace && !loading ? { userId, workspace, key: JSON.stringify([userId, workspace]) } : null,
  [userId, workspace, loading])
  return { identity, loading, signedIn: Boolean(userId) }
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
  return { pending, history, isCurrent, scope }
}
