"use client"

import type { ReactNode } from "react"
import useSWR from "swr"
import { accountIntelligenceApi } from "@/lib/api"
import { formatShortDate } from "@/lib/goal-insights"
import { TYPE } from "@/lib/design-system"

/**
 * A goal made from a business briefing, counted from the same records each time the briefing is refreshed.
 * Any other goal shows `children`, as does one whose count couldn't be read, with a line saying so.
 */
export function GoalMeasured({ goalId, workspace, children }: { goalId: string; workspace: string; children: ReactNode }) {
  const { data, error } = useSWR(workspace ? ["goal-measured", goalId, workspace] : null, () => accountIntelligenceApi.goalMeasured(goalId), {
    shouldRetryOnError: false,
  })
  const m = data?.measured
  if (!m)
    return (
      <>
        {children}
        {error ? <p role="status" className="text-sm text-muted-foreground">What this goal has reached couldn&rsquo;t be read just now.</p> : null}
      </>
    )
  const dates = [formatShortDate(m.from), formatShortDate(m.to)].filter(Boolean).join(" to ")
  return (
    <section aria-labelledby="goal-measured-heading" className="flex flex-col gap-4 border-y border-divide py-6">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <div className="flex min-w-0 flex-col gap-1">
          <h2 id="goal-measured-heading" className={TYPE.eyebrow}>{m.metric}</h2>
          <p className="text-xl font-medium">{m.title}</p>
        </div>
        {m.value === null ? null : (
          <p className="font-sans text-4xl font-medium tabular-nums leading-none">
            {m.value}
            <span className="text-xl text-muted-foreground"> of {m.total}</span>
          </p>
        )}
      </div>
      <p className="max-w-prose text-sm">{m.text}</p>
      {error ? <p role="status" className="text-sm text-muted-foreground">This is the last count Gravitre read. It couldn&rsquo;t be refreshed just now.</p> : null}
      <details className="text-sm text-muted-foreground">
        <summary className="min-h-11 cursor-pointer content-center text-foreground">How this is counted</summary>
        <div className="max-w-prose space-y-2 pb-2">
          <p>The list, the target and the rule are those of the briefing this goal came from{dates ? `, for ${dates}` : ""}. Editing the goal doesn&rsquo;t change them.</p>
          {m.counted ? <p>{m.counted}</p> : null}
          {m.before ? <p>Before this goal: {m.before.value} of {m.before.total}.</p> : null}
        </div>
      </details>
    </section>
  )
}
