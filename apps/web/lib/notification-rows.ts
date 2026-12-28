import { withoutIds } from "@/lib/plain-english"

type Row = { title: string; url?: string; read: boolean }

/** The same message sent more than once is one row that says how many times. Newest first; acting on it acts on all of them. */
export function groupNotifications<T extends { id: string }>(rows: T[], read: (row: T) => Row & { body: string }): Array<{ row: T; ids: string[]; unread: boolean }> {
  const groups = new Map<string, { row: T; ids: string[]; unread: boolean }>()
  for (const row of rows) {
    const { title, body, url, read: isRead } = read(row)
    const key = [title, body, url ?? ""].join("\u0000")
    const group = groups.get(key)
    if (group) {
      group.ids.push(row.id)
      group.unread ||= !isRead
    } else groups.set(key, { row, ids: [row.id], unread: !isRead })
  }
  return [...groups.values()]
}

// "<id> is waiting…": the id is the subject, so dropping it alone would leave half a sentence.
const LEADING_ID = /^\s*["'“`]?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}["'”`]?\s+(?=[a-z])/i

/** What a notification says, without the ids some stored messages carry. */
export const notificationText = (text: string | null | undefined): string => withoutIds((text ?? "").replace(LEADING_ID, "It "))

export function notificationTime(value: string | Date, now = new Date()): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return "Time not reported"
  const mins = Math.floor((now.getTime() - date.getTime()) / 60_000)
  if (mins < 1) return "Just now"
  if (mins < 60) return `${mins} ${mins === 1 ? "minute" : "minutes"} ago`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours} ${hours === 1 ? "hour" : "hours"} ago`
  const sameYear = date.getFullYear() === now.getFullYear()
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) })
}
