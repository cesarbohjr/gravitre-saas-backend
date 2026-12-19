/**
 * A view belongs to one workspace and environment. Keying it by both means a workspace switch that lands on
 * the view already open (a link or notification for another workspace) starts it fresh: a half-written
 * rejection, an open detail or a filter from the old workspace never carries over to the new one's items.
 */
export function viewKey(view: string, session: { orgId: string | null; environment: string }): string {
  return `${view}|${session.orgId ?? ""}|${session.environment}`
}
