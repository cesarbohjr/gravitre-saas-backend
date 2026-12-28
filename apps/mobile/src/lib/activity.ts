import type { ActivityEvent } from "@companion/api"
import { activityActor, activityApproval, activityNote, activityResults, activityStatus, activityTitle, clock, dayLabel } from "@companion/model"
import { safeLink, type LinkScope } from "@companion/links"

export type ActivityRow = {
  id: string
  title: string
  /** What happened, when the title is the workflow's name. */
  note: string | null
  actor: string
  status: string
  day: string
  time: string
  results: string[]
  approval: string | null
  /** Only a link desktop would open: https (or a local dev server), no hidden credentials, Gravitre links carry the workspace. */
  link: string | null
}

/** Newest first, as Core sends it; the same wording as desktop. Nothing is inferred beyond what the event reported. */
export function activityRows(events: ActivityEvent[], appBase: string, scope: LinkScope): ActivityRow[] {
  return [...events]
    .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))
    .map((e) => ({
      id: e.id,
      title: activityTitle(e),
      note: activityNote(e),
      actor: activityActor(e),
      status: activityStatus(e).label,
      day: dayLabel(e.created_at),
      time: clock(e.created_at),
      results: activityResults(e),
      approval: activityApproval(e),
      link: e.url ? safeLink(appBase, e.url, scope)?.url ?? null : null,
    }))
}
