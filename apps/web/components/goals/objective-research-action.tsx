"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { objectivesApi, type ObjectiveProgress, type ObjectiveResearchControl } from "@/lib/api"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { researchControl } from "@/lib/goals/research-control"

function Decision({ control, scope, onChanged }: { control: ObjectiveResearchControl; scope: RequestWorkspaceScope; onChanged: () => void }) {
  const [busy,setBusy]=useState(false)
  const [done,setDone]=useState(false)
  const [error,setError]=useState(false)
  const confirm=control.kind==="confirm_target"
  async function submit() {
    if (busy || done || error || scope.isCurrent?.() === false) return
    setBusy(true); setError(false)
    const base={revisionId:control.revisionId,evidenceFingerprint:control.evidenceFingerprint,confirmed:true as const}
    try {
      const result=confirm
        ? await objectivesApi.confirmResearchTarget(control.objectiveId,{...base,definitionConfirmed:true},scope)
        : await objectivesApi.enableResearchContinuation(control.objectiveId,{...base,continuation:"unattended"},scope)
      if (scope.isCurrent?.() === false) return
      if(result.objectiveId!==control.objectiveId || result.executionAuthorized!==false ||
          (confirm ? result.revisionId===control.revisionId : result.revisionId!==control.revisionId)) throw Error("Unexpected decision")
      setDone(true)
      onChanged()
    } catch { setError(true) }
    finally { setBusy(false) }
  }
  return <section className="gv-card space-y-3 p-4" aria-label="Research decision">
    <h2 className="font-medium">{confirm ? "Confirm researched target" : "Enable governed continuation"}</h2>
    <p>{control.target.currency} {String(control.target.value)} · {control.target.window.start} – {control.target.window.end} (UTC)</p>
    <p>{confirm ? "Confirm this specific source-derived target. This does not approve execution." : "Allow this confirmed objective to continue through its governed plan. Individual writes still require their existing approvals."}</p>
    <Button type="button" disabled={busy || done || error} onClick={() => void submit()}>{busy ? "Submitting…" : done ? "Saved" : confirm ? "Confirm target" : "Enable continuation"}</Button>
    {error ? <p role="alert">Core did not accept this decision. Refresh the objective before trying again. <Button type="button" variant="outline" onClick={() => { setError(false); onChanged() }}>Refresh objective</Button></p> : null}
    {done ? <p role="status">Decision saved. No provider write was approved by this decision.</p> : null}
  </section>
}

export function ObjectiveResearchAction({ progress, scope, onChanged }: {progress:ObjectiveProgress;scope?:RequestWorkspaceScope;onChanged:()=>void}) {
  const control=researchControl(progress)
  if (!control || !scope) return null
  return <Decision key={`${control.objectiveId}:${control.revisionId}:${control.kind}:${control.evidenceFingerprint}`} control={control} scope={scope} onChanged={onChanged}/>
}
