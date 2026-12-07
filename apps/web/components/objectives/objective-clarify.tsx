"use client"

import { useId, useMemo, useState } from "react"
import useSWR from "swr"
import { Button } from "@/components/ui/button"
import { TYPE } from "@/lib/design-system"
import { businessMetricsApi, type BusinessMetricDefinition } from "@/lib/api"

type Props = {
  question: string | undefined
  orgId: string | null
  disabled?: boolean
  onChoose: (metricKey: string) => void
}

/**
 * Clarification when Core cannot tell which number should move (`needs_metric`). The person picks
 * from Core's own metric catalog; nothing is guessed for them and nothing is saved.
 */
export function ObjectiveClarify({ question, orgId, disabled, onChoose }: Props) {
  const id = useId()
  const [choice, setChoice] = useState("")
  const { data, error, mutate } = useSWR(`metric-catalog:${orgId ?? "default"}`, () => businessMetricsApi.catalog())
  const groups = useMemo(() => {
    const byDept = new Map<string, BusinessMetricDefinition[]>()
    for (const m of data?.metrics ?? []) {
      const dept = m.department || "other"
      byDept.set(dept, [...(byDept.get(dept) ?? []), m])
    }
    const labels = new Map((data?.departments ?? []).map((d) => [d.id, d.label]))
    return [...byDept.entries()].map(([dept, metrics]) => ({ dept, label: labels.get(dept) ?? dept, metrics: metrics.sort((a, b) => a.label.localeCompare(b.label)) }))
  }, [data])
  const selected = data?.metrics.find((m) => m.metricKey === choice)

  return (
    <section aria-labelledby={`${id}-title`} className="space-y-3 rounded-md border border-warning/30 bg-warning/10 p-4">
      <h2 id={`${id}-title`} className="text-sm font-semibold">
        Which number should move?
      </h2>
      {question ? <p className={TYPE.body}>{question}</p> : null}
      {error ? (
        <p className={TYPE.meta}>
          Could not load the list of numbers Gravitre can measure. Rewrite the objective with the result you mean, or{" "}
          <button type="button" className="underline underline-offset-2" onClick={() => void mutate()}>
            try again
          </button>
          .
        </p>
      ) : (
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1.5">
            <label htmlFor={`${id}-metric`} className="block text-sm font-medium">
              Choose the number
            </label>
            <select
              id={`${id}-metric`}
              value={choice}
              onChange={(event) => setChoice(event.target.value)}
              disabled={!data || disabled}
              aria-describedby={`${id}-desc`}
              className="h-10 max-w-full rounded-md border border-input bg-background px-3 text-sm"
            >
              <option value="">{data ? "Select a number…" : "Loading…"}</option>
              {groups.map((g) => (
                <optgroup key={g.dept} label={g.label}>
                  {g.metrics.map((m) => (
                    <option key={m.metricKey} value={m.metricKey}>
                      {m.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </div>
          <Button type="button" disabled={!choice || disabled} onClick={() => onChoose(choice)} className="min-h-10">
            Plan with this number
          </Button>
        </div>
      )}
      <p id={`${id}-desc`} className={TYPE.meta}>
        {selected ? selected.description : "Or rewrite the objective with the result you mean, then check again."}
      </p>
    </section>
  )
}
