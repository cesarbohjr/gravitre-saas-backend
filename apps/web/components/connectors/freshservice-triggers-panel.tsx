"use client"

import useSWR from "swr"
import { fetcher } from "@/lib/fetcher"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { toast } from "@/components/connectors/overlays/toast"
import { useState } from "react"
import { TYPE } from "@/lib/design-system"
import { plainLabel } from "@/lib/display-names"
import { useWorkflows } from "@/components/connectors/redesign/connector-usage"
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

const EVENTS = [
  ["ticket.created", "A ticket is created"],
  ["ticket.updated", "A ticket is updated"],
  ["ticket.status_changed", "A ticket’s status changes"],
] as const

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

/** Not shown anywhere during the pilot: starting work from ticket events is off on the server (FRESHSERVICE_AUTO_START_ENABLED). */
export function FreshserviceTriggersPanel({ connectorId }: { connectorId: string }) {
  // Read and write pinned to the workspace this panel was opened in; the cache entry is keyed by it too.
  const { identity } = useApprovalWorkspace()
  const { scope } = useActiveWorkspaceScope(identity)
  const url = `/api/connectors/${connectorId}/freshservice-triggers`
  const { data, error, isLoading, mutate } = useSWR<TriggersResponse>(
    identity && scope ? ([url, identity.key] as const) : null,
    ([key]: readonly [string, string]) => fetcher<TriggersResponse>(key, { workspaceScope: scope }),
  )
  const { workflows } = useWorkflows(true)
  const [draft, setDraft] = useState<TriggerRow[] | null>(null)
  const [saving, setSaving] = useState(false)

  const rows = draft ?? data?.triggers ?? []

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 py-4 text-muted-foreground">
        <Spinner className="h-4 w-4" />
        <span className={TYPE.body}>Loading triggers…</span>
      </div>
    )
  }
  if (error) {
    return <p className={TYPE.body}>Triggers didn’t load. Reload the page to try again.</p>
  }
  if (!data?.setup) return null

  const addRow = () => {
    setDraft([
      ...rows,
      { event: "ticket.updated", workflow_id: "", active: true, label: null },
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
        <h3 className={TYPE.sectionTitle}>Start workflows from Freshservice</h3>
        <p className={`${TYPE.body} text-muted-foreground mt-1`}>
          Add this webhook in Freshservice, then choose which workflow each ticket event starts.
        </p>
      </div>
      <div className="space-y-2 text-sm">
        <div>
          <span className="text-muted-foreground">Webhook URL</span>
          <Input readOnly value={data.setup.inbound_url} className="font-mono text-xs mt-1" />
        </div>
        <div>
          <span className="text-muted-foreground">Header name for the secret</span>
          <Input readOnly value={data.setup.secret_header} className="font-mono text-xs mt-1" />
        </div>
      </div>
      <div className="space-y-3">
        {rows.map((row, idx) => (
          <div key={row.id ?? idx} className="grid gap-2 sm:grid-cols-3">
            <select
              className="cn-select full"
              aria-label={`When, trigger ${idx + 1}`}
              value={row.event}
              onChange={(e) => {
                const next = [...rows]
                next[idx] = { ...row, event: e.target.value }
                setDraft(next)
              }}
            >
              {EVENTS.some(([value]) => value === row.event) ? null : <option value={row.event}>{plainLabel(row.event, "Other event")}</option>}
              {EVENTS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <select
              className="cn-select full"
              aria-label={`Workflow to run, trigger ${idx + 1}`}
              value={row.workflow_id}
              onChange={(e) => {
                const next = [...rows]
                next[idx] = { ...row, workflow_id: e.target.value }
                setDraft(next)
              }}
            >
              <option value="">Choose a workflow</option>
              {row.workflow_id && !workflows.some((w) => w.id === row.workflow_id) ? (
                <option value={row.workflow_id}>A workflow that isn’t in your list</option>
              ) : null}
              {workflows.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
            <Input
              placeholder="Any status"
              aria-label={`Only when the ticket status is, trigger ${idx + 1}`}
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
