import { outcomePackComposition } from "@/lib/outcome-pack-composition"

export function OutcomePackComposition({ config }: { config: Record<string, unknown> | undefined }) {
  const composition = outcomePackComposition(config)
  if (!composition) return null
  return <section aria-label="Outcome Pack capabilities" className="gv-card td-section space-y-3">
    <h2>What&apos;s in this pack</h2>
    <p className="text-sm text-muted-foreground">What you get when you install this pack.</p>
    <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
      {Object.entries({ Agents: composition.agents, Plays: composition.plays, "Knowledge sources": composition.knowledge, "Metrics": composition.metrics, Dashboards: composition.dashboards, Skills: composition.skillPackages.length }).map(([label, count]) => <div key={label}><dt>{label}</dt><dd className="font-semibold tabular-nums">{count}</dd></div>)}
    </dl>
    {composition.actions.length ? <details><summary className="cursor-pointer py-2 text-sm">Actions in your apps ({composition.actions.length})</summary><ul className="list-disc pl-5 text-sm">{composition.actions.map(action => <li key={action}>{action}</li>)}</ul></details> : null}
    {composition.approvalPlays.length ? <p className="text-sm">Needs approval: {composition.approvalPlays.join(", ")}.</p> : null}
    <p className="text-xs text-muted-foreground">Savings shown are estimates. Verified results appear only once the connected app confirms them.</p>
  </section>
}
