"use client"

import type { ReactNode } from "react"
import { NoWorkspace } from "@/components/gravitre/no-workspace"
import { useApprovalWorkspace } from "@/lib/use-approval-workspace"
import { useWorkspaceLookup } from "@/lib/use-workspace-lookup"

/** What a page shows while it has no workspace: still looking, signed out, or none found. Three different things. */
export function WorkspaceGate({ loading, signedOut }: { loading: ReactNode; signedOut: string }) {
  const { loading: signingIn, signedInAs } = useApprovalWorkspace()
  const { orgId, retry } = useWorkspaceLookup(signedInAs)
  if (signingIn) return <>{loading}</>
  if (!signedInAs) return <p role="status">{signedOut}</p>
  return orgId === null ? <NoWorkspace onRetry={retry} /> : <>{loading}</>
}
