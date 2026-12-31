"use client"

import { EmptyState } from "@/components/gravitre/empty-state"

/** Shown instead of a list when no workspace was found, so the page neither loads for ever nor claims it's empty. */
export function NoWorkspace({ onRetry }: { onRetry: () => void }) {
  return (
    <EmptyState
      title="No workspace found"
      description="You may not belong to one any more, or it couldn’t be checked just now. Try again, or ask your workspace’s owner to invite you."
      action={{ label: "Try again", onClick: onRetry }}
    />
  )
}
