"use client"

import { useId } from "react"

import { Input } from "@/components/ui/input"

/** What a loop goes through, and how many items it may have. The server holds a run to both (backend/app/workflows/repeat.py). */
export function LoopForm({ config, onChange }: { config: Record<string, unknown>; onChange: (config: Record<string, unknown>) => void }) {
  const id = useId()
  const most = config.max_iterations
  return (
    <div className="space-y-4">
      <div>
        <label htmlFor={`${id}-list`} className="text-xs font-medium text-muted-foreground">List to go through</label>
        <Input id={`${id}-list`} value={String(config.collection ?? "")} placeholder="order.items" spellCheck={false} autoCapitalize="none" aria-describedby={`${id}-about`}
          className="mt-1.5 h-9 border-border bg-secondary font-mono text-sm" onChange={(e) => onChange({ ...config, collection: e.target.value.trim() })} />
        <p id={`${id}-about`} className="mt-1.5 text-xs text-muted-foreground">
          The name of a list in the event that starts the run. Use dots to go inside a group, like order.items. A run that wasn&apos;t started with this list doesn&apos;t start.
        </p>
      </div>
      <div>
        <label htmlFor={`${id}-most`} className="text-xs font-medium text-muted-foreground">Most items</label>
        <Input id={`${id}-most`} type="number" min={1} max={50} value={most === undefined ? "10" : String(most)} className="mt-1.5 h-9 border-border bg-secondary text-sm" aria-describedby={`${id}-limit`}
          onChange={(e) => onChange({ ...config, max_iterations: e.target.value === "" ? undefined : Number(e.target.value) })} />
        <p id={`${id}-limit`} className="mt-1.5 text-xs text-muted-foreground">A longer list doesn&apos;t start, so nothing is left half done. A run has 50 steps at most, counting each repeat.</p>
      </div>
      <p className="text-xs text-muted-foreground">
        The steps after this one are done once for each item, up to a Merge step if there is one. Only steps in a connected app can repeat, and each must use a value from the item.
        Put an approval before the loop: it shows every item&apos;s change. If one item fails, the run stops there and the items after it aren&apos;t done. To do the rest, start a new run with only what is left: “Run again” uses the whole list.
      </p>
    </div>
  )
}
