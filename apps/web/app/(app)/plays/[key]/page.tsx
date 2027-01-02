"use client"

import { WorkspaceGate } from "@/components/gravitre/workspace-gate"
import Link from "next/link"
import { useRef, useState } from "react"
import { useParams, useSearchParams } from "next/navigation"
import useSWR from "swr"
import { AppShell } from "@/components/gravitre/app-shell"
import { HeroPill, PageHero } from "@/components/gravitre/page-hero"
import { BandPanel } from "@/components/workspace/band-panel"
import { PlayDetailArt } from "@/components/dashboard/art/dashboard-art"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { fetcher } from "@/lib/fetcher"
import { useActiveWorkspaceScope, useApprovalWorkspace, type ApprovalWorkspaceIdentity } from "@/lib/use-approval-workspace"
import { playDetailEndpoint, readScopedPlayInstallation, type PlayInstallationResponse } from "@/lib/play-run-handoff"
import { cn } from "@/lib/utils"
import { ArrowRight, CircleAlert, Workflow } from "lucide-react"
import { PlaySetup } from "@/components/plays/play-setup"
import { ProspectingReadiness } from "@/components/plays/prospecting-readiness"
import { ProspectingReviewQueue } from "@/components/plays/prospecting-review-queue"
import { PlayRunControl } from "@/components/plays/play-run-control"
import { PlayResults, type PlayOutcomesResponse } from "@/components/plays/play-results"
import { AuthorityLadder, earnedRungs } from "@/components/plays/authority-ladder"
import { blockerText } from "@/components/plays/plays-board-model"

type Readiness = {
  observe_ready?: boolean
  recommend_ready?: boolean
  act_with_approval_ready?: boolean
  act_within_policy_ready?: boolean
  blockers?: string[]
  connector_groups?: Array<Record<string, unknown>>
  actions?: Array<Record<string, unknown>>
  signals?: Array<Record<string, unknown>>
}
type Payload = {
  play: { key: string; name: string; objective: string; version: string }
  readiness: Readiness
  workflowBindings: Array<Record<string, unknown>>
  workflowBindingCount: number
}

function mode(readiness: Readiness): string {
  if (readiness.act_with_approval_ready) return "Act with approval"
  if (readiness.recommend_ready) return "Recommend"
  if (readiness.observe_ready) return "Observe"
  return "Needs setup"
}

/**
 * The path a play follows, with each stage tied to the level that unlocks it.
 * Measure is lit only once a result exists, so the strip never claims more than
 * the readiness and outcome data show.
 */
const OPERATING_PATH: Array<{ stage: string; rung: number | "results" }> = [
  { stage: "Detect", rung: 1 },
  { stage: "Understand", rung: 1 },
  { stage: "Decide", rung: 2 },
  { stage: "Approve", rung: 3 },
  { stage: "Act", rung: 3 },
  { stage: "Measure", rung: "results" },
]

function OperatingPath({ earned, hasResults }: { earned: number; hasResults: boolean }) {
  return (
    <ol className="grid grid-cols-3 gap-2 sm:grid-cols-6" aria-label="How this play works">
      {OPERATING_PATH.map(({ stage, rung }) => {
        const on = rung === "results" ? hasResults : earned >= rung
        return (
          <li key={stage} className="flex min-w-0 flex-col gap-1.5">
            <span
              aria-hidden
              className={cn(
                "h-1 rounded-full",
                on ? "bg-[color:var(--g-emerald)]" : "bg-[color:var(--g-border-default)]",
              )}
            />
            <span className="flex items-baseline gap-1.5">
              <span className={cn("text-[13px] font-medium", on ? "text-foreground" : "text-muted-foreground")}>
                {stage}
              </span>
            </span>
            <span className="sr-only">{on ? "on" : "not on yet"}</span>
          </li>
        )
      })}
    </ol>
  )
}

function verifiedOutcomes(outcomes: PlayOutcomesResponse["outcomes"]) {
  return outcomes.filter(
    (row) => row.metadata?.verification_state === "VERIFIED SUCCESS" && typeof row.metadata?.delta_value === "number",
  )
}

function formatImpact(outcomes: PlayOutcomesResponse["outcomes"]): string {
  const verified = verifiedOutcomes(outcomes)
  if (verified.length === 0) return "None yet"
  const currencies = new Set(verified.map((row) => row.metadata?.currency ?? ""))
  // Mixed or unit-less deltas can't be summed into one honest number.
  if (currencies.size !== 1) return `${verified.length} verified`
  const currency = [...currencies][0]
  const total = verified.reduce((sum, row) => sum + (row.metadata?.delta_value ?? 0), 0)
  if (!currency) return total.toLocaleString()
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency, notation: "compact", maximumFractionDigits: 1 }).format(total)
  } catch {
    return `${currency} ${total.toLocaleString()}`
  }
}

export default function PlayDetailPage() {
  const params = useParams<{ key: string }>()
  const key = params.key
  const { identity } = useApprovalWorkspace()
  if (!identity) {
    return <AppShell title="Play"><div className="p-5 text-sm text-muted-foreground"><WorkspaceGate loading={<p>Loading your workspace…</p>} signedOut="Sign in to view this play." /></div></AppShell>
  }
  return <ScopedPlayDetail key={JSON.stringify([key, identity.key])} playKey={key} identity={identity} />
}

function ScopedPlayDetail({ playKey: key, identity }: { playKey: string; identity: ApprovalWorkspaceIdentity }) {
  const { scope } = useActiveWorkspaceScope(identity)
  const search = useSearchParams()
  const briefingId = search.get("briefing")
  const setupBusy = useRef(false)
  const [savingSetup, setSavingSetup] = useState(false)
  const onSavingChange = (saving: boolean) => {
    setupBusy.current = saving
    setSavingSetup(saving)
  }
  const read = <T,>([url]: readonly [string, string]) => fetcher<T>(url, { workspaceScope: scope })
  const scoped = (part: "readiness" | "installation" | "outcomes") => [playDetailEndpoint(key, part), identity.key] as const
  const { data, error, isLoading, mutate } = useSWR<Payload>(scoped("readiness"), read<Payload>, { keepPreviousData: false })
  const installation = useSWR<PlayInstallationResponse>(scope ? scoped("installation") : null,
    async ([url]: readonly [string, string]) => {
      if (!scope) throw new Error("Select a workspace to load Play setup.")
      return readScopedPlayInstallation(await fetcher(url, { workspaceScope: scope }), key, scope)
    },
    { keepPreviousData: false })
  const { data: outcomesData, error: outcomesError } = useSWR<PlayOutcomesResponse>(scoped("outcomes"), read<PlayOutcomesResponse>, { refreshInterval: 30_000, keepPreviousData: false })

  const playMissing = Boolean(data) && (data?.play?.key !== key || !data?.readiness)
  const currentInstallation = installation.error ? null : installation.data?.installation ?? null
  const outcomes = outcomesError ? [] : outcomesData?.outcomes ?? []
  const verifiedCount = verifiedOutcomes(outcomes).length
  const ready = data && !error && !playMissing && !isLoading ? data : null

  return (
    <AppShell title={data?.play?.name ?? "Play"}>
      <div className="mx-auto max-w-6xl pb-8 pt-5" data-composition="operate">
        <div className="space-y-5 px-[var(--np-page-pad-sm)] sm:px-[var(--np-page-pad)]">
          <PageHero
            art={<PlayDetailArt />}
            eyebrow="Play"
            back={{ href: "/plays", label: "Back to plays" }}
            title={isLoading ? "Loading…" : data?.play?.name ?? "Play"}
            pills={ready ? (
              <HeroPill tone={ready.readiness.observe_ready ? "green" : "amber"}>
                {ready.readiness.observe_ready ? `Ready for: ${mode(ready.readiness)}` : mode(ready.readiness)}
              </HeroPill>
            ) : null}
            description={data?.play?.objective}
            stats={ready ? [
              { label: "Verified results", value: outcomesError ? undefined : outcomesData ? formatImpact(outcomes) : null, tone: verifiedCount > 0 ? "green" : undefined },
              { label: "Results tracked", value: outcomesError ? undefined : outcomesData ? outcomes.length.toLocaleString() : null },
              { label: "Linked workflows", value: ready.workflowBindingCount.toLocaleString() },
            ] : []}
            note={outcomesError ? "Results couldn't be loaded." : null}
          />

          {error ? (
            <div className="space-y-4">
              <Illustration name="moment-error" width={160} />
              <WorkSectionErrorCard title="Could not load play" message={error instanceof Error ? error.message : "Try again in a moment."} onRetry={() => void mutate()} />
            </div>
          ) : playMissing ? (
            <section className="border-y border-divide py-6">
              <Illustration name="moment-focus-time" width={150} className="mb-4" />
              <h2 className="text-base font-semibold text-foreground">This play isn&apos;t available</h2>
              <p className="mt-1 text-pretty text-sm leading-relaxed text-muted-foreground">
                It may have been renamed or removed.
              </p>
              <Button size="sm" variant="outline" className="mt-4 min-h-11" asChild><Link href="/plays">Browse plays</Link></Button>
            </section>
          ) : isLoading || !data ? <Skeleton className="h-72 rounded-[10px]" /> : (
            <>
              <BandPanel
                title="How it works"
                note={data.readiness.observe_ready ? undefined : "Finish setup to use this play"}
              >
                <OperatingPath earned={earnedRungs(data.readiness)} hasResults={outcomes.length > 0} />
                {(data.readiness.blockers?.length ?? 0) > 0 || !data.readiness.observe_ready ? (
                  <div className="mt-4 rounded-[12px] border border-warning/30 bg-warning/10 px-4 py-3">
                    {(data.readiness.blockers?.length ?? 0) > 0 ? (
                      <ul className="space-y-1">
                        {data.readiness.blockers!.map((blocker) => (
                          <li key={blocker} className="flex items-start gap-2 text-[13px] text-foreground">
                            <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                            {blockerText(blocker)}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                    {!data.readiness.observe_ready ? (
                      <div className="mt-3 flex flex-wrap gap-2">
                        <Button size="sm" className="min-h-11" asChild><Link href="/connectors">Connect apps <ArrowRight className="size-4" /></Link></Button>
                        <Button size="sm" variant="outline" className="min-h-11" asChild><Link href="/workflows">Review workflows</Link></Button>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </BandPanel>

              <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
                <div className="min-w-0 space-y-5">
                  {data.play.key === "qualified-prospecting" ? <><ProspectingReadiness workflowCount={data.workflowBindingCount} /><ProspectingReviewQueue scope={scope} workspaceKey={identity.key} /></> : null}
                  {scope && installation.data && !installation.error
                    ? <PlayRunControl playKey={data.play.key} workspaceKey={identity.key} installation={currentInstallation} readiness={data.readiness} scope={scope} setupBusy={savingSetup} canStart={() => !setupBusy.current} briefingId={briefingId} briefingItem={search.get("item")} />
                    : null}
                  <PlayResults playKey={data.play.key} rows={outcomes} unavailable={Boolean(outcomesError)} loading={!outcomesData && !outcomesError} />
                </div>

                <aside className="min-w-0 space-y-5" aria-label="Play controls">
                  <div className="rounded-[12px] border border-divide bg-[color:var(--g-surface-1)] p-4">
                    <AuthorityLadder readiness={data.readiness} />
                  </div>
                  {installation.error
                    ? <WorkSectionErrorCard title="Could not load setup" message="You can't change or run this play until its setup loads." onRetry={() => void installation.mutate()} />
                    : scope && installation.data
                      ? <PlaySetup playKey={data.play.key} playVersion={data.play.version} readiness={data.readiness}
                          installation={currentInstallation} scope={scope} workspaceKey={identity.key}
                          onSavingChange={onSavingChange}
                          onSaved={async (saved) => { await installation.mutate(saved, { revalidate: false }) }} />
                      : <Skeleton className="h-52 rounded-[10px]" />}

                  <div className="rounded-[12px] border border-divide bg-[color:var(--g-surface-1)] p-4">
                    <div className="flex items-center gap-2 text-sm font-medium text-foreground">
                      <Workflow className="size-4 text-[color:var(--g-emerald)]" aria-hidden />
                      {data.workflowBindingCount} linked workflow{data.workflowBindingCount === 1 ? "" : "s"}
                    </div>
                    <p className="mt-1.5 text-xs leading-5 text-muted-foreground">This play does its work through these workflows.</p>
                    <Button className="-ml-2 mt-2 min-h-11" variant="ghost" size="sm" asChild><Link href="/workflows">View workflows <ArrowRight className="size-4" /></Link></Button>
                  </div>
                </aside>
              </div>
            </>
          )}
        </div>
      </div>
    </AppShell>
  )
}
