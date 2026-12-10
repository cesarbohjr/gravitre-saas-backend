import { useRef, useState } from "react"
import type { Workspace } from "../lib/workspaces"
import { Icon } from "../ui/icons"
import { Sheet } from "../ui/Sheet"

const initial = (name: string) => name.trim().charAt(0).toUpperCase() || "W"
/** Core's role for the person in a workspace, as a word ("admin" → "Admin"). */
export const roleLabel = (role: string | null | undefined) => (role ? role.charAt(0).toUpperCase() + role.slice(1).replace(/_/g, " ") : null)

/**
 * The workspace line under the title. With one workspace it only names it. With more, the name
 * opens a sheet of Core's workspaces for this person, each with their role there. The current one
 * is always named, so the person knows where a decision will land.
 */
export function WorkspacePicker(props: { choices: Workspace[]; current: string; environment: string; onSwitch: (orgId: string) => void }) {
  const { choices, current, environment, onSwitch } = props
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  const here = choices.find((o) => o.id === current)
  const name = here?.name ?? "This workspace"
  const env = environment && environment !== "production" ? ` · ${environment}` : ""
  const tile = <span className="ws" aria-hidden="true">{initial(name)}</span>
  if (choices.length < 2) return <p className="workspace">{tile}<span className="ws-name">{name}{env}</span></p>
  const shut = () => { setOpen(false); opener.current?.focus() }
  return (
    <div className="workspace">
      <button ref={opener} className="ws-btn" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        {tile}
        <span className="ws-name">{name}{env}</span>
        <Icon name="chevUD" size={15} />
        <span className="sr-only">, switch workspace</span>
      </button>
      {open ? (
        <Sheet id="workspace-sheet" title="Workspaces" onClose={shut} className="ws-sheet">
          <ul className="ws-list">
            {choices.map((o) => (
              <li key={o.id}>
                <button
                  className="ws-row"
                  data-org={o.id}
                  aria-current={o.id === current ? "true" : undefined}
                  onClick={() => { setOpen(false); opener.current?.focus(); if (o.id !== current) onSwitch(o.id) }}
                >
                  <span className="ws lg" aria-hidden="true">{initial(o.name)}</span>
                  <span className="ws-txt">
                    <span className="ws-n">{o.name}</span>
                    {roleLabel(o.role) ? <span className="ws-r">{roleLabel(o.role)}</span> : null}
                  </span>
                  {o.id === current ? <Icon name="check" size={22} className="ws-on" /> : null}
                </button>
              </li>
            ))}
          </ul>
          <p className="foot">Approvals and counts switch with the workspace. Add or leave workspaces on gravitre.app.</p>
        </Sheet>
      ) : null}
    </div>
  )
}
