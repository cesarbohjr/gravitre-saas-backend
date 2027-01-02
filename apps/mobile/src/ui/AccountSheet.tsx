import type { Me } from "@companion/api"
import { initials } from "@companion/model"
import { roleLabel } from "../screens/WorkspacePicker"
import { currentPlatform } from "../lib/platform"
import { Icon } from "./icons"
import { Sheet } from "./Sheet"

export type AccountPage = "today" | "briefing" | "inbox" | "agents" | "settings"

/**
 * Who is signed in, as Core says (name, email, role in this workspace), the Agents and Settings
 * pages, and Sign out. Settings the phone doesn't have (alerts, driving mode) are never
 * offered as switches; the Settings page says they aren't on the phone yet.
 */
export type AccountCounts = { waiting: number | null; agents: number | null; unread?: number | null }

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** A row's trailing count, only when Core sent it. iOS shows the bare agent count, Android names it. */
export function countLabel(page: AccountPage, counts: AccountCounts | undefined, android: boolean): string | null {
  if (page === "today") return counts?.waiting ? `${counts.waiting} waiting` : null
  if (page === "inbox") return counts?.unread ? `${counts.unread} new` : null
  if (page === "agents" && counts?.agents != null) return android ? plural(counts.agents, "agent", "agents") : String(counts.agents)
  return null
}

const ROWS: { page: AccountPage; label: string; icon: "sun" | "bell" | "people" | "gear" }[] = [
  { page: "today", label: "Today", icon: "sun" },
  { page: "inbox", label: "Notifications", icon: "bell" },
  { page: "agents", label: "Agents", icon: "people" },
  { page: "settings", label: "Settings", icon: "gear" },
]

export function AccountSheet(props: {
  me: Me | null
  workspace: string | null
  role: string | null
  counts?: AccountCounts
  onSignOut: () => void
  onClose: () => void
  onOpen?: (page: AccountPage) => void
  /** Opens gravitre.app/delete-account in the browser (store prep O2). */
  onDeleteAccount?: () => void
}) {
  const { me, workspace, role, counts, onSignOut, onClose, onOpen, onDeleteAccount } = props
  const where = [roleLabel(role), workspace].filter(Boolean).join(" · ")
  const android = currentPlatform() === "android"
  return (
    <Sheet id="account-sheet" title="Account" closeLabel="Done" onClose={onClose} className="acct-sheet">
      <div className="acct-who">
        <span className="acct-av" aria-hidden="true">{me ? initials(me.name) : <Icon name="person" size={34} />}</span>
        <div className="acct-txt">
          <p className="acct-name">{me?.name ?? "Signed in"}</p>
          {where ? <p className="acct-sub">{where}</p> : null}
          {me?.email ? <p className="acct-mail">{me.email}</p> : null}
        </div>
      </div>
      {onOpen ? (
        <ul className="grp acct-links">
          {ROWS.map((r) => {
            const value = countLabel(r.page, counts, android)
            return (
              <li key={r.page}>
                <button className="srow linkrow" onClick={() => onOpen(r.page)}>
                  <span className="acct-ic"><Icon name={r.icon} size={20} /></span>
                  <span className="srow-t">{r.label}</span>
                  {value ? <span className="srow-v">{value}</span> : null}
                  <Icon name="chev" size={18} />
                </button>
              </li>
            )
          })}
        </ul>
      ) : null}
      <button className="btn acct-out" onClick={onSignOut}><Icon name="signout" size={20} />Sign out</button>
      <p className="foot acct-foot">Signs out this {android ? "phone" : "iPhone"}.</p>
      {onDeleteAccount ? (
        <>
          <button className="link acct-del" onClick={onDeleteAccount}>Delete account</button>
          <p className="foot acct-foot">Opens gravitre.app in your browser. Signing out doesn&apos;t delete your account.</p>
        </>
      ) : null}
    </Sheet>
  )
}
