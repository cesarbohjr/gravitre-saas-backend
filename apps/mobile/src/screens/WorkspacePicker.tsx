import type { Workspace } from "../lib/workspaces"

/**
 * Shown only when Core lists more than one workspace for this person. The current one is named
 * either way, so the person always knows where a decision will land.
 */
export function WorkspacePicker(props: { choices: Workspace[]; current: string; environment: string; onSwitch: (orgId: string) => void }) {
  const { choices, current, environment, onSwitch } = props
  const here = choices.find((o) => o.id === current)
  const label = `${here?.name ?? "This workspace"}${environment && environment !== "production" ? ` · ${environment}` : ""}`
  if (choices.length < 2) return <p className="muted workspace">{label}</p>
  return (
    <div className="workspace">
      <label htmlFor="workspace-select">Workspace</label>
      <select id="workspace-select" value={current} onChange={(e) => onSwitch(e.target.value)}>
        {here ? null : <option value={current}>This workspace</option>}
        {choices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
      {environment && environment !== "production" ? <span className="muted"> · {environment}</span> : null}
    </div>
  )
}
