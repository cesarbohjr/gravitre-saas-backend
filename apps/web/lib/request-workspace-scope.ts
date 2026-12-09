export type RequestWorkspaceScope = Readonly<{ orgId: string; environment: string; isCurrent?: () => boolean }>

export const WORKSPACE_SCOPE_CHANGED = "gravitre:workspace-scope-changed"

/** Organization recovery may resolve stale reads, but must never retarget a write. */
export function mayRecoverWorkspaceRequest(method: string | undefined, pinned: boolean): boolean {
  return !pinned && ["GET", "HEAD"].includes((method ?? "GET").toUpperCase())
}

export function sameRequestWorkspace(scope: RequestWorkspaceScope, orgId: string | null, environment: string): boolean {
  return scope.orgId === orgId && scope.environment === environment
}
