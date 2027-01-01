import { useOrgAdmin } from "@/lib/use-org-admin"

export const SHARED_AGENTS_NOTE = "Only an owner or admin can change what shared agents are told and may do."

/** True once the server confirms this person isn't an owner or admin. Controls turn read-only; Core and the database decide. */
export function useSharedAgentsLocked(): boolean {
  const { isWorkspaceAdmin, confirmed } = useOrgAdmin()
  return confirmed && !isWorkspaceAdmin
}
