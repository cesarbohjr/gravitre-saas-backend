import { getSelectedOrgFromStorage, ORG_STORAGE_KEY } from "@/lib/org-context"
import { getSelectedEnvironmentFromStorage, ENVIRONMENT_STORAGE_KEY } from "@/lib/environment-context"
import { WORKSPACE_SCOPE_CHANGED } from "@/lib/request-workspace-scope"

/** The selected workspace as one comparable string ([orgId, environment]); "" when none is selected. */
export function readSelectedWorkspace(): string {
  const orgId = getSelectedOrgFromStorage()?.id
  return orgId ? JSON.stringify([orgId, getSelectedEnvironmentFromStorage()]) : ""
}

/** Calls onChange when the org or environment may have changed, in this tab or another. */
export function subscribeSelectedWorkspace(onChange: () => void): () => void {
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

/** Shown instead of sending an Approve whose workspace is no longer the selected one. */
export const APPROVAL_HELD_WORKSPACE_SWITCH =
  "This approval belongs to the workspace you switched from, so nothing was sent. Switch back to approve it."

/**
 * True when an approval captured in one workspace would now be sent from another. Requests read
 * the org and environment headers at send time, so an Approve pressed after a switch would go out
 * under the new workspace. Unknown capture (null) is not treated as moved.
 */
export function approvalWorkspaceMoved(capturedIn: string | null): boolean {
  return capturedIn !== null && capturedIn !== readSelectedWorkspace()
}
