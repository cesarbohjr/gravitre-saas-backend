"use client"

import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export type RunCharge = { run_id: string; org_id: string; outcome: "refund_due" | "held"; reason: string; created_at: string }

const WHAT: Record<RunCharge["outcome"], string> = {
  refund_due: "Never started, and may already have been paid",
  held: "Not clear whether it started",
}

/** Runs that ended with a charge only a person can decide on. Settling records the decision; it never moves money. */
export function RunChargesAdmin({ charges, busy, onSettle }: {
  charges: RunCharge[] | null
  busy: boolean
  onSettle: (runId: string, note: string) => Promise<void>
}) {
  const [notes, setNotes] = useState<Record<string, string>>({})
  if (charges === null) return <p role="alert" className="text-destructive">Run charges couldn&apos;t be read, so some may be waiting for a decision.</p>
  if (!charges.length) return <p className="text-muted-foreground">No run charges are waiting for a decision.</p>
  return (
    <div className="space-y-2">
      <h3 className="font-medium">Run charges waiting for your decision</h3>
      <p className="text-muted-foreground">Check the run and whether the customer paid. Make any refund in Stripe first: this only records what you decided. The customer can see that you decided, but not your note.</p>
      <ul className="space-y-3">
        {charges.map(({ run_id, org_id, outcome, reason, created_at }) => {
          const note = (notes[run_id] ?? "").trim()
          return (
            <li key={run_id} className="space-y-2 rounded-lg border border-border p-3">
              <p className="font-medium">{WHAT[outcome]}</p>
              <p className="break-all text-muted-foreground">Run {run_id} · workspace {org_id} · {new Date(created_at).toLocaleDateString()} · {reason}</p>
              <div className="flex flex-wrap gap-2">
                <Input className="min-w-48 flex-1" aria-label={`What you decided for run ${run_id}`} placeholder="What you decided" maxLength={300}
                  value={notes[run_id] ?? ""} onChange={event => setNotes(all => ({ ...all, [run_id]: event.target.value }))} />
                <Button size="sm" variant="outline" disabled={busy || note.length < 5} aria-label={`Mark run ${run_id} as settled`}
                  onClick={() => void onSettle(run_id, note)}>Mark as settled</Button>
              </div>
            </li>
          )
        })}
      </ul>
      {charges.length === 100 && <p className="text-muted-foreground">Showing the oldest 100.</p>}
    </div>
  )
}
