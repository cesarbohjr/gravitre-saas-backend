"use client"

import { Suspense } from "react"
import { AppShell } from "@/components/gravitre/app-shell"
import { NewAssignmentPageContent } from "@/components/assignments/assignment-create-workspace"
import { useLinkedWorkspaceLock } from "@/components/gravitre/workspace-link-notice"

// Opened from Gravitre for desktop for another workspace (or before the active one is known): a new assignment
// would be created in the workspace on screen, not the one the person came from. Offer nothing, and load none
// of this workspace's agents or connections, until they switch with the notice at the top of the page.
function NewAssignmentForWorkspace() {
  const linkLocked = useLinkedWorkspaceLock()
  if (linkLocked) {
    return (
      <AppShell title="New assignment">
        <p className="p-6 text-sm" role="status" data-testid="assignment-new-link-locked">
          This page was opened for a different workspace than the one you&apos;re viewing. Switch workspace with the
          notice above before assigning work. Nothing has been created.
        </p>
      </AppShell>
    )
  }
  return <NewAssignmentPageContent />
}

export default function NewAssignmentPage() {
  return (
    <Suspense
      fallback={
        <AppShell title="New assignment">
          <p className="p-6 text-sm text-muted-foreground">
            Loading assignment creation…
          </p>
        </AppShell>
      }
    >
      <NewAssignmentForWorkspace />
    </Suspense>
  )
}
