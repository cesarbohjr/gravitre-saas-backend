"use client"

import { plainLabel } from "@/lib/display-names"
import Link from "next/link"
import { useState } from "react"
import useSWR from "swr"
import { mlAdminApi, type TrainingPermission } from "@/lib/api"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { getQuickOrgId } from "@/lib/org-context"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"

/** Only real backend detections can open a prompt. No training begins on close. */
export function TrainingPermissionDialog({ showList = true }: { showList?: boolean } = {}) {
  const { isAdmin } = useOrgAdmin()
  const orgId = typeof window === "undefined" ? null : getQuickOrgId()
  const { data, error, mutate } = useSWR(
    isAdmin && orgId ? ["ml/training-permissions", orgId] : null,
    () => mlAdminApi.trainingPermissions(),
    { refreshInterval: 60000, revalidateOnFocus: false },
  )
  const [dismissed, setDismissed] = useState<string[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const models = isAdmin ? (data?.models ?? []).filter((model) => model.permission_visible !== false) : []
  const detected = models.find((model) => model.candidate_data_detected && model.consent_state === "pending"
    && !dismissed.includes(`${orgId}:${model.model_name}:${model.scope_digest}`))
  const current = selected ? models.find((model) => model.model_name === selected) : detected

  function close() {
    if (current) setDismissed((items) => [...items, `${orgId}:${current.model_name}:${current.scope_digest}`])
    setSelected(null)
    setSaveError(null)
  }

  async function update(model: TrainingPermission, state: "approved" | "paused" | "revoked" | "deferred") {
    if (!isAdmin || pending || getQuickOrgId() !== orgId) return
    setPending(true)
    setSaveError(null)
    try {
      await mlAdminApi.updateTrainingPermission(model.model_name, state, model.scope_digest)
      setDismissed((items) => [...items, `${orgId}:${model.model_name}:${model.scope_digest}`])
      setSelected(null)
      await mutate()
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Permission wasn’t saved. The last saved permission still applies.")
    } finally { setPending(false) }
  }

  if (!isAdmin) return null
  const dialog = (
      <Dialog open={Boolean(current)} onOpenChange={(open) => { if (!open && !pending) close() }}>
        <DialogContent className="sm:max-w-xl max-h-[85dvh] overflow-y-auto" showCloseButton={!pending}>
          {current ? <>
            <DialogHeader>
              <DialogTitle>{current.processing_kind && current.processing_kind !== "training" ? "Permission to use your data" : current.consent_state === "pending" ? "Data detected for learning" : "Training permission"}</DialogTitle>
              <DialogDescription>
                {current.processing_kind && current.processing_kind !== "training"
                  ? `Review permission to ${current.what.toLowerCase()}. It doesn’t start anything, and it doesn’t let Gravitre publish or send.`
                  : current.candidate_data_detected
                    ? `Gravitre has detected data for training the ${current.what} model. Training starts after you approve, if the data passes its checks.`
                    : `Review permission for the ${current.what} model. Training won’t start until there’s suitable data.`}
              </DialogDescription>
            </DialogHeader>
            <dl className="space-y-3 text-sm">
              {[["What", current.what], ["Why", current.why], ["Data", current.data], ["When", current.when],
                ["Where", current.where], ["Security", current.security], ["Controls", current.controls]].map(([label, value]) => (
                <div key={label}><dt className="font-medium">{label}</dt><dd className="mt-1 text-muted-foreground">{value}</dd></div>
              ))}
            </dl>
            <p className="text-xs text-muted-foreground">{current.eligibility_note} Approving doesn’t guarantee better results.</p>
            <p className="text-xs">{current.sharing_scope === "cross_tenant_private_updates" ? "Shared: privacy-protected updates go to other organizations in the program shown above." : "Your data stays with this organization, plus any outside provider named above."} You can change access and how long data is kept in security settings.</p>
            {saveError ? <p role="alert" className="text-sm text-destructive">{saveError}</p> : null}
            <Link href="/trust-safety?tab=security" className="text-sm underline">Open security settings</Link>
            <div className="flex flex-wrap gap-2">
              <Button disabled={pending || current.consent_state === "approved"} onClick={() => update(current, "approved")}>{current.processing_kind && current.processing_kind !== "training" ? current.consent_state === "paused" ? "Resume permission" : "Approve" : current.consent_state === "paused" ? "Resume automatic training" : "Approve automatic training"}</Button>
              {current.consent_state === "approved" ? <Button variant="outline" disabled={pending} onClick={() => update(current, "paused")}>Pause</Button> : null}
              {current.consent_state !== "pending" && current.consent_state !== "revoked" ? <Button variant="outline" disabled={pending} onClick={() => update(current, "revoked")}>Remove permission</Button> : null}
              {current.consent_state === "pending" ? <Button variant="ghost" disabled={pending} onClick={() => update(current, "deferred")}>Not now</Button> : <Button variant="ghost" disabled={pending} onClick={close}>Close</Button>}
            </div>
          </> : null}
        </DialogContent>
      </Dialog>
  )
  // The prompt opens on any Intelligence page when data is detected; the list
  // of permissions lives on Models, under "Show technical details".
  if (!showList) return dialog
  return (
    <section aria-label="Training permissions" className="rounded-[var(--g-radius-panel)] border border-[color:var(--g-border-subtle)] bg-[color:var(--g-surface-1)] p-4">
      <details>
        <summary className="cursor-pointer text-sm font-medium">Training permissions</summary>
        <p className="mt-2 text-sm text-muted-foreground">Approve, pause or remove permission to train on your data. Outside providers and sharing need their own permission.</p>
        {error ? <p role="alert">Could not load training permissions. No new permission was given.</p> : null}
        <div className="mt-3 space-y-2">
          {models.map((model) => (
            <div key={model.model_name} className="flex items-center justify-between gap-3 text-sm">
              <span>{plainLabel(model.what)} · {plainLabel(model.consent_state)}</span>
              <Button variant="outline" size="sm" onClick={() => { setSaveError(null); setSelected(model.model_name) }}>Review</Button>
            </div>
          ))}
        </div>
      </details>
      {dialog}
    </section>
  )
}
