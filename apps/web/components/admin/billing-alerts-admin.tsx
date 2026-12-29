"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export type BillingAlert = { id: string; kind: string; org_id: string | null; occurrences: number; details?: Record<string, unknown> | null }

/** Open billing alerts. Closing one records what was found; it changes nothing the alert is about. */
export function BillingAlertsAdmin({ alerts, busy, onResolve }: {
  alerts: BillingAlert[]
  busy: boolean
  onResolve: (id: string, note: string, occurrences: number) => Promise<void>
}) {
  const [notes, setNotes] = useState<Record<string, string>>({})
  if (!alerts.length) return <p className="text-muted-foreground">No unresolved billing alerts.</p>
  return (
    <>
    <p className="text-muted-foreground">Put the cause right first. Closing an alert only saves what you found. For a partner transfer, check in Stripe whether it was sent: that question isn&apos;t asked again.</p>
    <ul className="space-y-3" aria-label="Open billing alerts">
      {alerts.map(({ id, kind, org_id, occurrences, details }) => {
        const what = kind.replaceAll("_", " ")
        const note = (notes[id] ?? "").trim()
        return (
          <li key={id} className="space-y-2 rounded-lg border border-border p-3">
            <p className="font-medium first-letter:uppercase">{what}</p>
            <p className="break-all text-muted-foreground">{org_id ? `Workspace ${org_id}` : "No workspace"} · seen {occurrences} {occurrences === 1 ? "time" : "times"}</p>
            {details && Object.keys(details).length > 0 && (
              <p className="break-all text-muted-foreground">{Object.entries(details).map(([name, value]) => `${name.replaceAll("_", " ")}: ${String(value)}`).join(" · ")}</p>
            )}
            <div className="flex flex-wrap gap-2">
              <Input className="min-w-48 flex-1" aria-label={`What you found out about: ${what}, alert ${id}`} placeholder="What you found out" maxLength={300}
                value={notes[id] ?? ""} onChange={event => setNotes(all => ({ ...all, [id]: event.target.value }))} />
              <Button size="sm" variant="outline" disabled={busy || note.length < 5} aria-label={`Close alert ${id}`} onClick={() => void onResolve(id, note, occurrences)}>Close alert</Button>
            </div>
          </li>
        )
      })}
    </ul>
    </>
  )
}
