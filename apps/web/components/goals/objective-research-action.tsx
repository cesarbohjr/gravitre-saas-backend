"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { objectivesApi, type ObjectiveProgress, type ObjectiveResearchControl } from "@/lib/api"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { formatBusinessValue } from "@/lib/dashboard/business-kpis"
import { windowRange } from "@/lib/goals/objective-measurement"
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
    <h2 className="font-medium">{confirm ? "Confirm this target" : "Let this goal continue"}</h2>
    <p>{formatBusinessValue(control.target.value, "currency", control.target.currency)}, {windowRange(control.target.window.start, control.target.window.end)}</p>
    <p>{confirm ? "Gravitre worked out this target from your connected apps. Confirming it starts nothing." : "Gravitre can start the next steps of the plan on its own. Each change to your systems still needs its approval."}</p>
    <Button type="button" disabled={busy || done || error} onClick={() => void submit()}>{busy ? "Saving…" : done ? "Saved" : confirm ? "Confirm target" : "Let it continue"}</Button>
    {error ? <p role="alert">Your decision wasn’t accepted. Reload this goal before you try again. <Button type="button" variant="outline" onClick={() => { setError(false); onChanged() }}>Reload goal</Button></p> : null}
    {done ? <p role="status">Decision saved. It approved no changes to your systems.</p> : null}
  </section>
}

export function ObjectiveResearchAction({ progress, scope, onChanged }: {progress:ObjectiveProgress;scope?:RequestWorkspaceScope;onChanged:()=>void}) {
  const control=researchControl(progress)
  if (!control || !scope) return null
  return <Decision key={`${control.objectiveId}:${control.revisionId}:${control.kind}:${control.evidenceFingerprint}`} control={control} scope={scope} onChanged={onChanged}/>
}
