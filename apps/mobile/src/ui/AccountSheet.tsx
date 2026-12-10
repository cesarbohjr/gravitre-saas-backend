import type { Me } from "@companion/api"
import { initials } from "@companion/model"
import { roleLabel } from "../screens/WorkspacePicker"
import { Icon } from "./icons"
import { Sheet } from "./Sheet"

export type AccountPage = "today" | "agents" | "settings"

/**
 * Who is signed in, as Core says (name, email, role in this workspace), the Agents and Settings
 * pages, and Sign out. Settings the phone doesn't have (notifications, driving mode) are never
 * offered as switches; the Settings page says they aren't on the phone yet.
 */
export function AccountSheet(props: { me: Me | null; workspace: string | null; role: string | null; onSignOut: () => void; onClose: () => void; onOpen?: (page: AccountPage) => void }) {
  const { me, workspace, role, onSignOut, onClose, onOpen } = props
  const where = [roleLabel(role), workspace].filter(Boolean).join(" · ")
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
          <li><button className="srow linkrow" onClick={() => onOpen("today")}><Icon name="pulse" size={20} /><span className="srow-t">Today</span><Icon name="chev" size={18} /></button></li>
          <li><button className="srow linkrow" onClick={() => onOpen("agents")}><Icon name="person" size={20} /><span className="srow-t">Agents</span><Icon name="chev" size={18} /></button></li>
          <li><button className="srow linkrow" onClick={() => onOpen("settings")}><Icon name="gear" size={20} /><span className="srow-t">Settings</span><Icon name="chev" size={18} /></button></li>
        </ul>
      ) : null}
      <button className="btn acct-out" onClick={onSignOut}><Icon name="signout" size={20} />Sign out</button>
      <p className="foot acct-foot">Signing out forgets this phone's session. Gravitre is asked to end it too.</p>
    </Sheet>
  )
}
