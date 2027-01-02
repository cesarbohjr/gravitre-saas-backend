import { useCallback, useEffect, useState } from "react"
import type { Api } from "@companion/api"
import { inboxItems, inboxTarget, type InboxItem, type InboxRow, type InboxTarget } from "@companion/inbox"
import { errorText } from "@companion/receipt"
import { notificationTime } from "@web/lib/notification-rows"
import { onResume } from "../lib/lifecycle"
import { Icon } from "../ui/icons"

type Props = {
  api: Pick<Api, "notifications" | "readNotifications">
  stillCurrent: () => boolean
  onBack: () => void
  onOpen: (to: InboxTarget) => void
  onUnread: (count: number) => void
}

/** The shared notifications: the same list and the same read state as the website's bell. Opening one decides nothing. */
export function Inbox({ api, stillCurrent, onBack, onOpen, onUnread }: Props) {
  const [data, setData] = useState<{ rows: InboxRow[]; unread: number } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const next = await api.notifications()
      if (!stillCurrent()) return
      setData(next)
      setError(null)
      onUnread(next.unread)
    } catch (err) {
      if (stillCurrent()) setError(errorText(err, "Couldn't load notifications"))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, stillCurrent])
  useEffect(() => { void load() }, [load])
  useEffect(() => onResume(() => void load()), [load])

  const read = async (ids?: string[]) => {
    try {
      await api.readNotifications(ids)
      await load()
    } catch (err) {
      if (stillCurrent()) setError(errorText(err, "Couldn't mark it as read"))
    }
  }
  const open = (item: InboxItem) => {
    if (item.unread) void read(item.ids)
    const to = inboxTarget(item.row)
    if (to) onOpen(to)
  }

  const items = data ? inboxItems(data.rows) : []
  return (
    <main className="screen">
      <div className="dnav in-nav">
        <button className="nav-btn" aria-label="Back" onClick={onBack}><Icon name="back" /></button>
        {data?.unread ? <button className="link" onClick={() => void read()}>Mark all as read</button> : null}
      </div>
      {error ? (
        <div role="alert" className="note error">
          <p>{data ? `${error}. Showing what loaded earlier.` : error}</p>
          <button className="btn secondary" onClick={() => void load()}>Try again</button>
        </div>
      ) : null}
      {!data && !error ? <p className="muted">Loading…</p> : null}
      {data && !items.length ? <p className="muted">You&apos;re up to date. News about your approvals, runs and briefings shows here.</p> : null}
      {items.length ? (
        <ul className="grp in-list">
          {items.map((i) => (
            <li key={i.ids[0]}>
              <button className="ap-row" onClick={() => open(i)}>
                <i className={`in-dot${i.unread ? " on" : ""}`} aria-hidden="true" />
                <span className="ap-main">
                  <span className={`ap-title${i.unread ? " in-new" : ""}`}>{i.unread ? <span className="sr-only">Unread: </span> : null}{i.title}</span>
                  {i.body ? <span className="ap-sub">{i.body}</span> : null}
                  <span className="ap-sub">{notificationTime(i.at)}{i.ids.length > 1 ? ` · ${i.ids.length} times` : ""}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </main>
  )
}
