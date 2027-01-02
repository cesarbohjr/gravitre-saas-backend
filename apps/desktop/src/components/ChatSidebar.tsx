import { useState, type ReactNode, type RefObject } from "react"
import { useStore, type View } from "../store"
import { ChatIcon } from "../lib/chat-parts"
import { dayLabel } from "../lib/model"
import type { Conversation, Surface } from "../lib/api"
import { Avatar, Icon, ChatMark, MOD, type IconName } from "../ui"

export const SURFACE: Record<Surface, { label: string; icon: IconName; started: string }> = {
  web: { label: "Web", icon: "globe", started: "Started on the web" },
  desktop: { label: "Desktop", icon: "monitor", started: "Started on desktop" },
  extension: { label: "Extension", icon: "puzzle", started: "Started in the extension" },
  voice: { label: "Voice", icon: "voice", started: "Started by voice" },
  mobile: { label: "Phone", icon: "phone", started: "Started on a phone" },
}

/** Chat's one sidebar: where to go, and the conversations from every device. */
export function ChatSidebar({ list, error, current, open, onNew, onHide, query, onQuery, searching, onSearching, searchRef }: {
  list: Conversation[]
  error: string | null
  current: string | null
  open: (id: string) => void
  onNew: () => void
  onHide: () => void
  query: string
  onQuery: (q: string) => void
  searching: boolean
  onSearching: (on: boolean) => void
  searchRef: RefObject<HTMLInputElement | null>
}) {
  const { go, web, me, session, approvals, inbox, synced, setOverlay } = useStore()
  const [more, setMore] = useState(false)
  const workspace = me?.organizations.find((o) => o.id === session.orgId)?.name || "Workspace"
  const waiting = new Set(approvals.data.map((a) => a.context.conversationId).filter(Boolean))
  const unread = inbox.data.unread
  const sync = synced.offline ? "Offline" : synced.at ? "Synced" : "Connecting…"

  const item = (label: string, icon: ReactNode, run: () => void, extra?: { on?: boolean; count?: number; expanded?: boolean }) => (
    <button type="button" className={extra?.on ? "on" : ""} aria-current={extra?.on ? "page" : undefined} aria-expanded={extra?.expanded} onClick={run}>
      {icon}
      <span>{label}</span>
      {extra?.count ? <em>{extra.count}</em> : null}
    </button>
  )
  const view = (label: string, icon: IconName, v: View, count?: number) => item(label, <Icon name={icon} />, () => go(v), { count })

  let day = ""
  return (
    <section className="gcd-side" aria-label="Conversations">
      <div className="hd">
        <ChatMark size={26} />
        Gravitre
        <button type="button" className="gc-ico" aria-label="Hide conversations" title="Hide conversations" onClick={onHide}>
          <ChatIcon name="side" />
        </button>
      </div>
      <nav className="nav" aria-label="Main">
        {item("New chat", <ChatIcon name="compose" />, onNew, { on: !current })}
        {item("Search", <Icon name="search" />, () => onSearching(!searching), { expanded: searching })}
        {searching ? (
          <label className="find">
            <input
              ref={searchRef}
              autoFocus
              aria-label="Search conversations"
              placeholder="Search conversations"
              value={query}
              onChange={(e) => onQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Escape") return
                onQuery("")
                onSearching(false)
              }}
            />
            <span className="kbd">{MOD} F</span>
          </label>
        ) : null}
        {view("Home", "home", "home")}
        {view("Approvals", "appr", "appr", approvals.data.length)}
        {view("Assignments", "assign", "assign")}
        {view("Activity", "act", "act")}
        {item("More", <ChatIcon name="more" />, () => setMore(!more), { expanded: more, count: more ? 0 : unread })}
        {more ? (
          <>
            {view("Briefing", "spark", "brief")}
            {view("Notifications", "bell", "inbox", unread)}
            {view("Voice", "voice", "voice")}
            {item("Open Gravitre ↗", <Icon name="ext" />, () => web("/home"))}
          </>
        ) : null}
      </nav>
      <div className="rec">
        {error ? <p className="gc-note">{error}</p> : null}
        {!error && list.length === 0 ? (
          <p className="gc-note">{query ? "No conversations match." : "Your conversations from the web, desktop, extension and phone show up here."}</p>
        ) : null}
        {list.map((c) => {
          const label = dayLabel(c.updatedAt)
          const first = label !== day
          day = label
          const from = c.surface ? SURFACE[c.surface] : null
          return (
            <div key={c.id}>
              {first ? <div className="grp">{label === "Today" ? "Recent" : label}</div> : null}
              <button
                type="button"
                className={`row ${c.id === current ? "on" : ""}`}
                aria-current={c.id === current ? "true" : undefined}
                title={[c.title, from?.started, c.preview].filter(Boolean).join("\n")}
                onClick={() => open(c.id)}
              >
                <span className="t">
                  <span className="ell">{c.title}</span>
                  {/* While searching, the last words help tell two chats apart. */}
                  {query ? <small className="ell">{c.preview || "No messages yet"}</small> : null}
                </span>
                {from ? <span className="from" role="img" aria-label={from.label}><Icon name={from.icon} size={12} /></span> : null}
                {waiting.has(c.id) ? <i role="img" aria-label="Needs approval" /> : null}
              </button>
            </div>
          )
        })}
      </div>
      <div className="me">
        <button type="button" aria-label="Account menu" onClick={() => setOverlay("user")}>
          <Avatar name={me?.name || "You"} size={28} color="#0a6b47" />
          <span>
            <span className="ell">{me?.name || "Account"}</span>
            <small title={synced.at ? `Synced ${new Date(synced.at).toLocaleTimeString()}` : sync}>
              {workspace}
              {sync === "Synced" ? <span className="sr"> · {sync}</span> : ` · ${sync}`}
            </small>
          </span>
        </button>
        <button type="button" className="gc-ico" aria-label={`Switch workspace, current ${workspace}`} title="Switch workspace" onClick={() => setOverlay("ws")}>
          <Icon name="chevrons" size={14} />
        </button>
      </div>
    </section>
  )
}
