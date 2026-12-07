"use client"

import Link from "next/link"
import { TYPE } from "@/lib/design-system"
import { readableReason } from "@/lib/dashboard/business-kpis"
import type { ObjectiveBrief } from "@/lib/api"
import { rankResources, resourceView, runReadiness, vendorName, watchedMetrics } from "@/lib/objectives/objective-solution"

/** Investigation: what Gravitre will read, what is already known, and what is not. */
export function ObjectiveEvidence({ brief }: { brief: ObjectiveBrief }) {
  const metrics = watchedMetrics(brief)
  if (metrics.length === 0) return null
  const baseline = brief.contract.baseline
  const connected = brief.context?.connected ?? []
  return (
    <section aria-labelledby="objective-evidence-plan" className="space-y-3">
      <h2 id="objective-evidence-plan" className="text-base font-semibold">
        What Gravitre will measure
      </h2>
      <ul className="flex flex-wrap gap-2" aria-label="Metrics this objective watches">
        {metrics.map((m) => (
          <li key={m.metricKey} className={`rounded-full border px-3 py-1 text-sm ${m.main ? "border-foreground/40 font-medium" : "border-[color:var(--g-border)] text-muted-foreground"}`}>
            {m.label}
            {m.main ? <span className="sr-only"> (main number)</span> : null}
          </li>
        ))}
      </ul>
      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        <div>
          <dt className={TYPE.meta}>Evidence so far</dt>
          <dd>
            {baseline && typeof baseline.value === "number"
              ? `${baseline.verifiedResultCount} verified ${baseline.verifiedResultCount === 1 ? "result" : "results"} in the ${baseline.range === "30d" ? "last 30 days" : baseline.range}.`
              : readableReason(baseline?.reason) || "Nothing verified yet, so the starting point is unknown."}
          </dd>
        </div>
        <div>
          <dt className={TYPE.meta}>Where results are read from</dt>
          <dd>
            {connected.length > 0
              ? `${connected.map(vendorName).join(", ")}. Results count only after Gravitre re-reads them there.`
              : "No connected system yet. Nothing can be verified until one is connected."}
          </dd>
        </div>
      </dl>
      {brief.context?.webResearch ? <p className={TYPE.meta}>Public web research is available for context. It never counts as a verified result.</p> : null}
    </section>
  )
}

/** Ranked recommendations with their reasons and how each would be carried out. */
export function ObjectiveSolution({ brief }: { brief: ObjectiveBrief }) {
  const resources = rankResources(brief.resources ?? [])
  if (resources.length === 0) return null
  return (
    <section aria-labelledby="objective-solution" className="space-y-3">
      <h2 id="objective-solution" className="text-base font-semibold">
        How Gravitre would do it
      </h2>
      <p className={TYPE.bodyMuted}>
        {resources.length} {resources.length === 1 ? "Play fits" : "Plays fit"} this objective, best first. Open one to see why it was chosen and what it would use.
      </p>
      <ol className="space-y-2">
        {resources.map((resource, index) => {
          const v = resourceView(resource, brief.contract.metricKey)
          return (
            <li key={v.playKey} className="rounded-md border border-[color:var(--g-border)]">
              <details className="group">
                <summary className="flex cursor-pointer list-none flex-wrap items-baseline justify-between gap-2 p-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
                  <span className="font-medium">
                    {index + 1}. {v.name}
                  </span>
                  <span className={TYPE.meta}>
                    {v.readiness} · {v.installed ? "Installed" : "Not installed"} · {v.role}
                    {v.connections.length > 0 ? ` · ${v.connections[0].text}` : ""}
                  </span>
                </summary>
                <div className="space-y-2 border-t border-divide p-3 text-sm">
                  {v.does ? <p>{v.does}</p> : null}
                  {v.moves.length > 0 ? (
                    <p>
                      <span className="font-medium">Moves: </span>
                      {v.moves.join(", ")}
                    </p>
                  ) : null}
                  {v.connections.map((c) => (
                    <p key={c.text} className={c.ok ? undefined : "font-medium"}>
                      {c.text}
                      {c.ok ? null : (
                        <>
                          {" "}
                          <Link href="/connectors" className="underline underline-offset-2">
                            Connect one
                          </Link>
                        </>
                      )}
                    </p>
                  ))}
                  {v.providers.length > 0 ? (
                    <div>
                      <p className="font-medium">Provider choices</p>
                      <ul className="mt-1 space-y-1">
                        {v.providers.map((p) => (
                          <li key={p.capability}>
                            {p.capability}: {p.chosen}
                            {p.others.length > 0 ? <span className={`block ${TYPE.meta}`}>Also considered: {p.others.join("; ")}</span> : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  <p>{v.approvals}</p>
                  {v.measurement ? <p>{v.measurement}</p> : null}
                  <p className={TYPE.meta}>
                    {v.installed ? "Installed in this workspace." : "Not installed in this workspace yet."}{" "}
                    <Link href={`/plays/${encodeURIComponent(v.playKey)}`} className="underline underline-offset-2">
                      {v.installed ? "Open the Play" : "Set up this Play"}
                    </Link>
                  </p>
                </div>
              </details>
            </li>
          )
        })}
      </ol>
    </section>
  )
}

/** Execution-plan preview: what would start, what would not and why, before anything is saved or run. */
export function ObjectiveRunPreview({ brief }: { brief: ObjectiveBrief }) {
  if (!brief.plan) return null
  const r = runReadiness(brief)
  const groups: Array<{ id: string; title: string; note: string; items: Array<{ playKey: string; name: string }> }> = [
    { id: "start", title: "Would start when you choose", note: "Installed and allowed to act.", items: r.startable },
    { id: "install", title: "Needs setting up first", note: "The Play is not installed in this workspace.", items: r.notInstalled },
    { id: "mode", title: "Installed, but only observing", note: "Set the Play to act with approval to let it run.", items: r.observeOnly },
    { id: "blocked", title: "Blocked until a connection is added", note: "A system it needs is not connected.", items: r.blocked },
  ]
  return (
    <section aria-labelledby="objective-run-preview" className="space-y-3 rounded-md border border-[color:var(--g-border)] p-4">
      <h2 id="objective-run-preview" className="text-base font-semibold">
        Before anything runs
      </h2>
      {r.startable.length === 0 ? (
        <p className="text-sm font-medium" role="status">
          Nothing in this plan can start yet. The steps below say what each one needs.
        </p>
      ) : null}
      <div className="grid gap-4 sm:grid-cols-2">
        {groups
          .filter((g) => g.items.length > 0)
          .map((g) => (
            <div key={g.id}>
              <h3 className="text-sm font-semibold">
                {g.title} ({g.items.length})
              </h3>
              <p className={TYPE.meta}>{g.note}</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">
                {g.items.map((item) => (
                  <li key={item.playKey}>
                    {g.id === "start" ? (
                      item.name
                    ) : (
                      <Link href={g.id === "blocked" ? "/connectors" : `/plays/${encodeURIComponent(item.playKey)}`} className="underline underline-offset-2">
                        {item.name}
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
      </div>
      <ul className="space-y-1 text-sm">
        <li>{r.approvals}</li>
        {r.cadence ? <li>{r.cadence}</li> : null}
        {r.measurement ? <li>{r.measurement}</li> : null}
      </ul>
    </section>
  )
}
