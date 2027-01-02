/**
 * The shared notifications, as the website's bell shows them: the same rows, the same words and one
 * read state. Used by the desktop and the phone (@companion/inbox).
 */
import { groupNotifications, notificationText } from "@web/lib/notification-rows"

export type InboxRow = {
  id: string
  type: string
  title: string
  body: string
  entity_type?: string | null
  entity_id?: string | null
  url?: string | null
  is_read: boolean
  created_at: string
}

export type InboxItem = { ids: string[]; title: string; body: string; unread: boolean; at: string; row: InboxRow }

/** A message sent more than once is one line; reading it reads all of them. */
export function inboxItems(rows: InboxRow[]): InboxItem[] {
  return groupNotifications(rows, (r) => ({ title: r.title, body: r.body, url: r.url ?? undefined, read: r.is_read })).map(({ row, ids, unread }) => ({
    ids,
    unread,
    row,
    title: notificationText(row.title) || "Update",
    body: notificationText(row.body),
    at: row.created_at,
  }))
}

/** Where a notification leads. The apps open what they have themselves; the rest opens on the website. */
export type InboxTarget = { kind: "approvals"; select: string | null } | { kind: "assignments"; select: string | null } | { kind: "briefing" } | { kind: "web"; path: string }

export function inboxTarget(row: InboxRow): InboxTarget | null {
  const url = (row.url ?? "").trim()
  const path = url.split(/[?#]/)[0].replace(/\/+$/, "")
  if (path === "/approvals") return { kind: "approvals", select: new URLSearchParams(url.split("?")[1]?.split("#")[0]).get("id") || (row.entity_type === "approval" && row.entity_id ? row.entity_id : null) }
  const assignment = /^\/assignments(?:\/([^/]+))?$/.exec(path)
  if (assignment && assignment[1] !== "new") return { kind: "assignments", select: assignment[1] ?? null }
  if (path === "/intelligence/briefing") return { kind: "briefing" }
  return url ? { kind: "web", path: url } : null
}
