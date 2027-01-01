"use client"

import { useState } from "react"
import useSWR from "swr"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { workflowsApi } from "@/lib/api"
import { getQuickEnvironment } from "@/lib/environment-context"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { otherPlace, PLACE, settingName, type SavedVersion, type VersionChanges } from "@/lib/workflows/versions"

const reason = (error: unknown) => (error instanceof Error && error.message ? error.message : "Try again.")

function Changes({ changes }: { changes: VersionChanges }) {
  if (changes.published_version === null) {
    return <p className="text-sm text-muted-foreground">No version is published in {PLACE[changes.environment === "staging" ? "staging" : "production"]} yet.</p>
  }
  if (changes.same) return <p className="text-sm text-muted-foreground">It does the same as version {changes.published_version}, which is published there now.</p>
  return (
    <div className="space-y-2 text-sm">
      <p className="text-muted-foreground">Compared with version {changes.published_version}, which is published there now:</p>
      <ul className="space-y-2">
        {changes.added.map((step, i) => <li key={`a${i}`}><span className="font-medium">{step}</span> is added</li>)}
        {changes.removed.map((step, i) => <li key={`r${i}`}><span className="font-medium">{step}</span> is removed</li>)}
        {changes.changed.map((row, i) => (
          <li key={`c${i}`}>
            <span className="font-medium">{row.step}</span>
            <ul className="mt-1 space-y-1 border-l border-border pl-3 text-muted-foreground">
              {row.settings.map((s) => (
                <li key={s.setting} className="break-words">{settingName(s.setting)}: {s.from ?? "not set"} <span aria-hidden>→</span><span className="sr-only"> becomes </span> <span className="text-foreground">{s.to ?? "not set"}</span></li>
              ))}
            </ul>
          </li>
        ))}
        {changes.order_changed && <li>The steps run in a different order, or under different conditions</li>}
        {changes.other && <li>Other settings are different</li>}
      </ul>
    </div>
  )
}

/** Every saved version: publish an older one again, or copy one to the other environment. Shows what would change first. */
export function WorkflowVersionsDialog({ workflowId, onClose }: { workflowId: string; onClose: () => void }) {
  const here = getQuickEnvironment()
  const there = otherPlace(here)
  const { isWorkspaceAdmin } = useOrgAdmin()
  const { data, error, isLoading, mutate } = useSWR(["workflow-versions", workflowId, here], () => workflowsApi.listVersions(workflowId))
  const [chosen, setChosen] = useState<{ version: SavedVersion; to: "publish" | "copy" } | null>(null)
  const [busy, setBusy] = useState(false)
  const target = chosen?.to === "copy" ? there : here
  // What's published is part of the key: a comparison with the version before it must not be shown.
  const changes = useSWR(chosen ? ["workflow-version-changes", chosen.version.id, target, data?.versions.find((v) => v.active)?.id] : null, () => workflowsApi.versionChanges(workflowId, chosen!.version.id, target))

  const go = async () => {
    if (!chosen || busy) return
    setBusy(true)
    try {
      if (chosen.to === "publish") {
        await workflowsApi.activateVersion(workflowId, chosen.version.id)
        toast.success(`Version ${chosen.version.version} is published in ${PLACE[here]}`, { description: "New runs use it. The canvas still shows your last save, and saving, testing or running it from here publishes that instead." })
      } else {
        const made = await workflowsApi.promoteVersion(workflowId, chosen.version.id, there)
        toast.success(`Copied to ${PLACE[there]} as version ${made.version}`, { description: `It isn't used until an admin publishes it in ${PLACE[there]}.` })
      }
      setChosen(null)
      await mutate()
    } catch (err) {
      toast.error(chosen.to === "publish" ? "The version wasn't published" : "The version wasn't copied", { description: reason(err) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="flex max-h-[85vh] max-w-lg flex-col overflow-hidden">
        <DialogHeader>
          <DialogTitle>{chosen ? `${chosen.to === "publish" ? "Publish" : "Copy"} version ${chosen.version.version}?` : `Versions in ${PLACE[here]}`}</DialogTitle>
          <DialogDescription>
            {!chosen ? "Each save is a version. New runs use the published one; runs already started keep theirs."
              : chosen.to === "publish" ? "New runs will use it. Runs already started keep their own version, and changes already made in your apps aren't undone. The canvas still shows your last save: saving, testing or running it from here publishes that instead."
                : `It's added to ${PLACE[there]} and isn't used until an admin publishes it there.`}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {chosen ? (
            changes.data ? <Changes changes={changes.data} />
              : changes.error ? <p role="alert" className="text-sm text-destructive">What would change couldn&apos;t be read. {reason(changes.error)}</p>
                : <p role="status" className="text-sm text-muted-foreground">Comparing…</p>
          ) : error ? (
            <div role="alert" className="flex items-center justify-between gap-2 text-sm">
              <span>The versions couldn&apos;t be read. {reason(error)}</span>
              <Button variant="outline" size="sm" onClick={() => void mutate()}>Try again</Button>
            </div>
          ) : isLoading ? <p role="status" className="text-sm text-muted-foreground">Loading versions…</p>
            : !data?.versions.length ? <p className="text-sm text-muted-foreground">No versions in {PLACE[here]} yet. Saving the workflow makes one.</p> : (
              <ul className="divide-y divide-border">
                {data.versions.map((version) => (
                  <li key={version.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                    <div className="min-w-0 text-sm">
                      <p className="font-medium">Version {version.version}{version.active && <span className="ml-2 font-normal text-muted-foreground">Published</span>}</p>
                      <p className="text-xs text-muted-foreground">{new Date(version.created_at).toLocaleString()}{version.created_by_name ? ` · ${version.created_by_name}` : ""}</p>
                    </div>
                    {isWorkspaceAdmin && (
                      <div className="flex gap-2">
                        {!version.active && <Button variant="outline" size="sm" aria-label={`Publish version ${version.version}`} onClick={() => setChosen({ version, to: "publish" })}>Publish</Button>}
                        <Button variant="outline" size="sm" aria-label={`Copy version ${version.version} to ${PLACE[there]}`} onClick={() => setChosen({ version, to: "copy" })}>Copy to {PLACE[there]}</Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
        </div>
        {chosen ? (
          <div className="flex justify-end gap-2">
            <Button variant="outline" disabled={busy} onClick={() => setChosen(null)}>Back</Button>
            <Button disabled={busy || !changes.data || changes.isValidating} aria-busy={busy} onClick={() => void go()}>{chosen.to === "publish" ? "Publish" : `Copy to ${PLACE[there]}`}</Button>
          </div>
        ) : !isWorkspaceAdmin && data?.versions.length ? <p className="text-xs text-muted-foreground">Only owners and admins can publish or copy a version.</p> : null}
      </DialogContent>
    </Dialog>
  )
}
