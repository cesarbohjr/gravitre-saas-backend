import { useEffect, useState } from "react"
import { useStore, type View } from "../store"
import { ChatIcon } from "../lib/chat-parts"
import { Avatar, Icon, Mark, WorkspaceTile, type IconName } from "../ui"

const NAV: [View, string, IconName][] = [
  ["home", "Home", "home"],
  ["brief", "Briefing", "spark"],
  ["ask", "Ask", "ask"],
  ["assign", "Assignments", "assign"],
  ["appr", "Approvals", "appr"],
  ["act", "Activity", "act"],
  ["inbox", "Notifications", "bell"],
  ["voice", "Voice", "voice"],
]

/** Ask and Voice give the thread room: the rail collapses to icons. */
const COMPACT: View[] = ["ask", "voice"]

/** The window's CSS size after zoom: narrow or short windows get the compact rail. */
const TIGHT = "(max-width: 899px), (max-height: 559px)"
export function useTight(): boolean {
  const [tight, setTight] = useState(() => window.matchMedia?.(TIGHT).matches ?? false)
  useEffect(() => {
    const mq = window.matchMedia?.(TIGHT)
    if (!mq) return
    const on = (e: MediaQueryListEvent) => setTight(e.matches)
    mq.addEventListener("change", on)
    return () => mq.removeEventListener("change", on)
  }, [])
  return tight
}

/** The app's main navigation. In Chat it stands in for the hidden sidebar and `onExpand` brings that back. */
export function Rail({ onExpand }: { onExpand?: () => void }) {
  const { nav, go, setOverlay, me, session, approvals, inbox, web, synced } = useStore()
  const tight = useTight()
  const view = nav.view
  const ws = me?.organizations.find((o) => o.id === session.orgId)
  const wsName = ws?.name || "Workspace"
  const count = (v: View) => (v === "appr" ? approvals.data.length : v === "inbox" ? inbox.data.unread : 0)
  const syncLabel = synced.offline ? "Offline" : synced.at ? "Synced" : "Connecting…"
  const syncDot = synced.offline ? "var(--ap)" : synced.at ? "var(--ok)" : "var(--bx)"

  if (COMPACT.includes(view) || tight) {
    return (
      <nav className="crail" aria-label="Main">
        <span style={{ height: 6 }} />
        <Mark width={28} height={16} color="#19c37d" />
        <span style={{ height: 18 }} />
        {onExpand ? (
          <button className="cn" aria-label="Show conversations" title="Show conversations" onClick={onExpand}>
            <ChatIcon name="side" />
          </button>
        ) : null}
        {NAV.map(([v, label, icon]) => (
          <button key={v} className={`cn ${view === v ? "on" : ""}`} aria-current={view === v ? "page" : undefined} aria-label={label} title={label} onClick={() => go(v)}>
            <Icon name={icon} />
            {count(v) ? <span className="badge">{count(v)}</span> : null}
          </button>
        ))}
        <span style={{ flex: 1 }} />
        <span className="dot" role="img" title={syncLabel} aria-label={syncLabel} style={{ background: syncDot, marginBottom: 10 }} />
        <button className="cn" onClick={() => setOverlay("ws")} aria-label={`Switch workspace, current ${wsName}`} title={wsName}>
          <WorkspaceTile name={wsName} size={24} />
        </button>
        <button className={`cn ${view === "settings" ? "on" : ""}`} onClick={() => setOverlay("user")} aria-label="Account menu" title={me?.name || "Account"}>
          <Avatar name={me?.name || "You"} size={24} color="var(--carbon)" />
        </button>
      </nav>
    )
  }

  return (
    <nav className="rail" aria-label="Main">
      <div className="brand">
        <Mark width={28} height={16} color="#19c37d" />
        <span style={{ fontWeight: 600, fontSize: 15 }}>Gravitre</span>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        {NAV.map(([v, label, icon]) => (
          <button key={v} className={`nv ${view === v ? "on" : ""}`} aria-current={view === v ? "page" : undefined} onClick={() => go(v)}>
            <Icon name={icon} />
            <span style={{ flex: 1 }}>{label}</span>
            {count(v) ? <span className="count">{count(v)}</span> : null}
          </button>
        ))}
      </div>
      <div style={{ height: 1, background: "var(--bd)", margin: "10px 4px" }} />
      <button className="nv" onClick={() => web("/home")}>
        <Icon name="ext" />
        <span>Open Gravitre</span>
      </button>
      <span style={{ flex: 1 }} />
      <div title={synced.at ? `Synced ${new Date(synced.at).toLocaleTimeString()}` : syncLabel} style={{ display: "flex", alignItems: "center", gap: 6, padding: "0 10px 8px", fontSize: 12, color: "var(--t3)" }}>
        <span className="dot" style={{ background: syncDot }} />
        {syncLabel}
      </div>
      <button className="wsbox" onClick={() => setOverlay("ws")} aria-label={`Switch workspace, current ${wsName}`}>
        <WorkspaceTile name={wsName} />
        <span className="wrap" style={{ flex: 1, textAlign: "left", fontSize: 13, fontWeight: 600 }}>
          {wsName}
        </span>
        <Icon name="chevrons" size={14} style={{ color: "var(--t3)" }} />
      </button>
      <button className={`mebtn ${view === "settings" ? "on" : ""}`} onClick={() => setOverlay("user")} aria-label="Account menu">
        <Avatar name={me?.name || "You"} size={24} color="var(--carbon)" />
        <span className="wrap" style={{ flex: 1, fontSize: 13 }}>
          {me?.name || "Account"}
        </span>
      </button>
    </nav>
  )
}
