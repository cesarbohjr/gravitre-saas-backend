"use client"

import useSWR from "swr"
import { fetcher } from "@/lib/fetcher"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { toast } from "@/components/connectors/overlays/toast"
import { useState } from "react"
import { TYPE } from "@/lib/design-system"
import { useActiveWorkspaceScope, useApprovalWorkspace } from "@/lib/use-approval-workspace"

type TriggerRow = {
  id?: string | null
  event: string
  status?: string | null
  workflow_id: string
  active?: boolean
  label?: string | null
}

type SetupPayload = {
  inbound_url: string
  webhook_secret: string
  secret_header: string
  sample_payload: Record<string, unknown>
}

type TriggersResponse = {
  triggers: TriggerRow[]
  setup: SetupPayload
}

const SAVE_AGAIN = "Select Save triggers again: it replaces the whole list, so nothing is duplicated."

/**
 * Customer-safe words for a failed save. The PUT replaces the connector's whole trigger list, so saving
 * again after an unconfirmed answer is safe. Duck-typed so it works with the client's error classes.
 */
export function freshserviceSaveFailure(raw: unknown): string {
  const err = raw instanceof Error ? (raw as Error & { status?: unknown; sent?: unknown }) : null
  if (err?.name === "WorkspaceChangedError") {
    return err.sent === true ? err.message : "Your workspace or environment changed, so the triggers weren't saved."
  }
  const status = typeof err?.status === "number" ? err.status : null
  if (!err || status === 408 || err.name === "TypeError" || err.name === "AbortError") {
    return `No answer from the server, so the triggers may not have saved. ${SAVE_AGAIN}`
  }
  if (status !== null && status >= 500) return `The server didn't confirm the save. ${SAVE_AGAIN}`
  return err.message.trim() || "The triggers weren't saved."
}

export function FreshserviceTriggersPanel({ connectorId }: { connectorId: string }) {
  // Read and write pinned to the workspace this panel was opened in; the cache entry is keyed by it too.
  const { identity } = useApprovalWorkspace()
  const { scope } = useActiveWorkspaceScope(identity)
  const url = `/api/connectors/${connectorId}/freshservice-triggers`
  const { data, error, isLoading, mutate } = useSWR<TriggersResponse>(
    identity && scope ? ([url, identity.key] as const) : null,
    ([key]: readonly [string, string]) => fetcher<TriggersResponse>(key, { workspaceScope: scope }),
  )
  const [draft, setDraft] = useState<TriggerRow[] | null>(null)
  const [saving, setSaving] = useState(false)

  const rows = draft ?? data?.triggers ?? []

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 py-4 text-muted-foreground">
        <Spinner className="h-4 w-4" />
        <span className={TYPE.body}>Loading event triggers…</span>
      </div>
    )
  }
  if (error) {
    return <p className={TYPE.body}>Event triggers could not be loaded.</p>
  }
  if (!data?.setup) return null

  const addRow = () => {
    setDraft([
      ...rows,
      { event: "ticket.updated", workflow_id: "", active: true, label: "New binding" },
    ])
  }

  const save = async () => {
    setSaving(true)
    try {
      if (!scope) throw new Error("Your workspace isn't confirmed yet, so the triggers weren't saved.")
      await fetcher<TriggersResponse>(url, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ triggers: rows.filter((r) => r.workflow_id.trim()) }),
        workspaceScope: scope,
      })
      toast.success("Freshservice triggers saved")
      setDraft(null)
      await mutate()
    } catch (e) {
      toast.error(freshserviceSaveFailure(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="space-y-4 rounded-lg border border-border/60 p-4">
      <div>
        <h3 className={TYPE.sectionTitle}>Freshservice event triggers</h3>
        <p className={`${TYPE.body} text-muted-foreground mt-1`}>
          Inbound URL and secret for Freshservice webhooks. Test delivery status is shown after Freshservice posts an event.
        </p>
      </div>
      <div className="space-y-2 text-sm">
        <div>
          <span className="text-muted-foreground">Inbound URL</span>
          <Input readOnly value={data.setup.inbound_url} className="font-mono text-xs mt-1" />
        </div>
        <div>
          <span className="text-muted-foreground">Secret header</span>
          <Input readOnly value={data.setup.secret_header} className="font-mono text-xs mt-1" />
        </div>
      </div>
      <div className="space-y-3">
        {rows.map((row, idx) => (
          <div key={row.id ?? idx} className="grid gap-2 sm:grid-cols-3">
            <Input
              placeholder="ticket.updated"
              value={row.event}
              onChange={(e) => {
                const next = [...rows]
                next[idx] = { ...row, event: e.target.value }
                setDraft(next)
              }}
            />
            <Input
              placeholder="Workflow ID"
              value={row.workflow_id}
              onChange={(e) => {
                const next = [...rows]
                next[idx] = { ...row, workflow_id: e.target.value }
                setDraft(next)
              }}
            />
            <Input
              placeholder="Status filter (optional)"
              value={row.status ?? ""}
              onChange={(e) => {
                const next = [...rows]
                next[idx] = { ...row, status: e.target.value || null }
                setDraft(next)
              }}
            />
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" onClick={addRow}>
          Add trigger
        </Button>
        <Button type="button" size="sm" onClick={save} disabled={saving}>
          {saving ? "Saving…" : "Save triggers"}
        </Button>
      </div>
    </section>
  )
}
