import { notificationTime } from "@web/lib/notification-rows"
import { ART } from "../art"
import { inboxItems, inboxTarget, type InboxItem } from "../lib/inbox"
import { clock } from "../lib/model"
import { inboxNav, useStore } from "../store"
import { Empty, ErrorLine } from "../ui"

/** The shared notifications: the same list and the same read state as the website's bell. */
export function Inbox() {
  const { inbox, readInbox, refresh, go, web } = useStore()
  const items = inboxItems(inbox.data.rows)

  const open = (item: InboxItem) => {
    if (item.unread) void readInbox(item.ids)
    const nav = inboxNav(item.row)
    const to = inboxTarget(item.row)
    if (nav) go(nav)
    else if (to?.kind === "web") web(to.path)
  }

  return (
    <div className="body fade" style={{ minHeight: 0 }}>
      <section className="dpane" aria-label="Notifications">
        <div className="lhead" style={{ padding: "18px 24px 8px" }}>
          <h1>Notifications</h1>
          <span style={{ flex: 1 }} />
          {inbox.data.unread ? (
            <button className="btn btn-sm" onClick={() => void readInbox()}>
              Mark all as read
            </button>
          ) : null}
        </div>
        <div className="scroll" style={{ flex: 1, padding: "0 16px 16px" }}>
          {inbox.error ? (
            <ErrorLine
              message={inbox.at ? `Couldn't refresh notifications (${inbox.error}). Showing what loaded at ${clock(new Date(inbox.at).toISOString())}.` : inbox.error}
              onRetry={() => void refresh("inbox")}
            />
          ) : null}
          {items.length === 0 && !inbox.error ? (
            inbox.at ? (
              <Empty art={ART.reports} title="You're up to date" body="News about your approvals, runs and briefings shows here." />
            ) : (
              <div className="sub" style={{ padding: 12 }}>
                Loading…
              </div>
            )
          ) : null}
          {items.length ? (
            <div className="card" style={{ marginTop: 14, overflow: "hidden" }}>
              {items.map((i) => (
                <button key={i.ids[0]} className="rw rwb" onClick={() => open(i)}>
                  <span className="dot" role={i.unread ? "img" : undefined} aria-label={i.unread ? "Unread" : undefined} style={{ background: i.unread ? "var(--br)" : "transparent", flex: "none" }} />
                  <span className="wrap" style={{ flex: 1, fontSize: 13 }}>
                    <span style={{ fontWeight: i.unread ? 600 : 400 }}>{i.title}</span>
                    {i.ids.length > 1 ? <span className="sub"> · {i.ids.length} times</span> : null}
                    {i.body ? <span className="sub" style={{ display: "block" }}>{i.body}</span> : null}
                  </span>
                  <span className="sub" style={{ flex: "none" }}>{notificationTime(i.at)}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      </section>
    </div>
  )
}
