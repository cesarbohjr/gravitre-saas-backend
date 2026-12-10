import type { Me } from "@companion/api"
import { initials } from "@companion/model"
import { roleLabel } from "../screens/WorkspacePicker"
import { Icon } from "./icons"
import { Sheet } from "./Sheet"

/**
 * Who is signed in, as Core says (name, email, role in this workspace), and Sign out. Settings
 * the phone doesn't have yet (screen lock to approve, notifications, driving mode, theme) aren't shown.
 */
export function AccountSheet(props: { me: Me | null; workspace: string | null; role: string | null; onSignOut: () => void; onClose: () => void }) {
  const { me, workspace, role, onSignOut, onClose } = props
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
      <button className="btn acct-out" onClick={onSignOut}><Icon name="signout" size={20} />Sign out</button>
      <p className="foot acct-foot">Signing out forgets this phone's session. Gravitre is asked to end it too.</p>
    </Sheet>
  )
}
