import type { Workspace } from "../lib/workspaces"
import { Icon } from "../ui/icons"

/**
 * The workspace line under the title. With one workspace it only names it. With more, the phone's
 * own picker opens from the name. The current one is always named, so the person knows where a
 * decision will land.
 */
export function WorkspacePicker(props: { choices: Workspace[]; current: string; environment: string; onSwitch: (orgId: string) => void }) {
  const { choices, current, environment, onSwitch } = props
  const here = choices.find((o) => o.id === current)
  const name = here?.name ?? "This workspace"
  const env = environment && environment !== "production" ? ` · ${environment}` : ""
  const tile = <span className="ws" aria-hidden="true">{name.trim().charAt(0).toUpperCase() || "W"}</span>
  if (choices.length < 2) return <p className="workspace">{tile}<span className="ws-name">{name}{env}</span></p>
  return (
    <div className="workspace">
      {tile}
      <span aria-hidden="true">{name}{env}</span>
      <Icon name="chevUD" size={15} />
      <label htmlFor="workspace-select" className="sr-only">Workspace</label>
      <select id="workspace-select" value={current} onChange={(e) => onSwitch(e.target.value)}>
        {here ? null : <option value={current}>This workspace</option>}
        {choices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
    </div>
  )
}
