"use client"

import Link from "next/link"
import { useId, useState } from "react"
import useSWR from "swr"
import type { PlayListItem } from "@/lib/api"
import { objectivesApi } from "@/lib/api"
import type { ApprovalWorkspaceIdentity } from "@/lib/use-approval-workspace"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { fetchGoalList } from "@/lib/goals-list"
import { intelligenceEvidenceApi } from "@/lib/intelligence-evidence-api"
import {
  BASIS_LABEL,
  CAN_ACT_LABEL,
  CONNECTED_LABEL,
  INSTALLED_LABEL,
  buildTopRecommendations,
  evidenceLine,
  groupRecommendations,
  impactLine,
  librarySuggestions,
  loadRecommendationSources,
  measureLine,
  readinessCount,
  reasonLine,
  roleLine,
  sharedSetup,
  strengthLabel,
  type GoalPlan,
  type RecommendationGroup,
  type RecommendationReason,
  type TopRecommendation,
} from "@/lib/plays/top-recommendations"

/** Rows shown per group before "Show more". */
const GROUP_COUNT = 3

type Props = {
  /** `/api/plays` as the page already loaded it, for this workspace. */
  plays: PlayListItem[] | undefined
  identity: ApprovalWorkspaceIdentity
  scope: RequestWorkspaceScope | undefined
}

type GoalReason = Extract<RecommendationReason, { kind: "goal" }>
type EvidenceReason = Extract<RecommendationReason, { kind: "evidence" }>

const goalReasons = (r: TopRecommendation) => r.reasons.filter((x): x is GoalReason => x.kind === "goal")
const evidenceReasons = (r: TopRecommendation) => r.reasons.filter((x): x is EvidenceReason => x.kind === "evidence")

function BasisTag({ r }: { r: TopRecommendation }) {
  return (
    <span className="tr-basis" data-basis={r.basis}>
      {BASIS_LABEL[r.basis]}
    </span>
  )
}

/** Connected → installed → allowed to act, as three separate facts. */
function SetupTrack({ r }: { r: TopRecommendation }) {
  if (!r.inCatalog) {
    return <p className="tr-detail">Not in this workspace&rsquo;s Play catalog, so it can&rsquo;t be set up here yet.</p>
  }
  const steps: Array<{ label: string; done: boolean; warn?: boolean }> = [
    { label: CONNECTED_LABEL(r.connected), done: r.connected.state === "yes", warn: r.connected.state === "no" },
    { label: INSTALLED_LABEL[r.installed], done: r.installed === "yes" },
    { label: CAN_ACT_LABEL[r.canAct], done: r.canAct === "yes" },
  ]
  return (
    <ol className="tr-track" aria-label="Set-up">
      {steps.map((s) => (
        <li key={s.label} data-tone={s.done ? "ok" : s.warn ? "warn" : "off"}>
          <span aria-hidden className="tr-dot" />
          {s.label}
          <span className="ov-sr">{s.done ? " (done)" : " (not yet)"}</span>
        </li>
      ))}
    </ol>
  )
}

function NextLink({ r, strong }: { r: TopRecommendation; strong?: boolean }) {
  if (!r.inCatalog) return null
  return (
    <Link href={r.next.href} className={strong ? "ov-btn dark" : "ov-btn sm"}>
      {r.next.label}
      <span className="ov-sr"> for {r.name}</span>
    </Link>
  )
}

/** Evidence, impact, approvals and each goal's reason: shown on request, not by default. */
function Details({
  r,
  goals,
  summary = "Evidence and set-up",
  shown,
}: {
  r: TopRecommendation
  goals: GoalPlan[]
  summary?: string
  /** On the featured card the summary, home goal and set-up are already on screen: don't repeat them. */
  shown?: { goalId?: string }
}) {
  const evidence = evidenceReasons(r)
  const goal = goalReasons(r).filter((g) => !shown || g.goalId !== shown.goalId)
  return (
    <details className="tr-more">
      <summary>
        {summary}
        <span className="ov-sr"> for {r.name}</span>
      </summary>
      <dl className="tr-facts">
        {r.summary && !shown ? (
          <>
            <dt>What it does</dt>
            <dd>{r.summary}</dd>
          </>
        ) : null}
        {goal.map((g) => {
          const plan = goals.find((x) => x.goalId === g.goalId)
          return (
            <div key={g.goalId} className="tr-fact">
              <dt>
                {g.movesPrimary ? "Moves the main number of" : "Supports"} <Link href={`/goals/${encodeURIComponent(g.goalId)}`}>{g.statement}</Link>
              </dt>
              {g.why && g.why !== r.summary ? <dd>{g.why}</dd> : null}
              {plan ? <dd className="tr-muted">{measureLine(plan)}</dd> : null}
            </div>
          )
        })}
        {evidence.map((e) => (
          <div key={e.id} className="tr-fact">
            <dt>Evidence: {e.title}</dt>
            <dd>{e.description}</dd>
            {shown ? null : <dd className="tr-muted">{evidenceLine(e)}</dd>}
            <dd className="tr-muted">{impactLine(e)}</dd>
            {e.approvalRequired ? <dd className="tr-muted">Any change it proposes waits for your approval.</dd> : null}
            <dd>
              <Link href="/intelligence">See the evidence in Intelligence</Link>
            </dd>
          </div>
        ))}
        {r.basis === "library" ? (
          <div className="tr-fact">
            <dt>Why it&rsquo;s here</dt>
            <dd>You could set it up today with what&rsquo;s connected. No goal or evidence points to it, so it isn&rsquo;t a personal recommendation.</dd>
          </div>
        ) : null}
        {shown ? null : (
          <div className="tr-fact">
            <dt>Set-up</dt>
            <dd>
              <SetupTrack r={r} />
            </dd>
          </div>
        )}
      </dl>
    </details>
  )
}

/** The single strongest recommendation, with its reason and one clear next step. */
function Featured({ r, goals }: { r: TopRecommendation; goals: GoalPlan[] }) {
  const titleId = useId()
  const goal = goalReasons(r)
  const home = goal.find((g) => g.movesPrimary) ?? goal[0]
  const plan = home ? goals.find((g) => g.goalId === home.goalId) : undefined
  const evidence = evidenceReasons(r)[0]
  const why = home?.why ?? evidence?.description ?? r.summary
  return (
    <article className="tr-feature" aria-labelledby={titleId}>
      <div className="tr-feature-top">
        <span className="tr-eyebrow">Start here</span>
        <BasisTag r={r} />
      </div>
      <h3 id={titleId} className="tr-feature-name">
        <Link href={`/plays/${encodeURIComponent(r.playKey)}`}>{r.name}</Link>
      </h3>
      <p className="tr-feature-why">{reasonLine(r)}</p>
      {why ? <p className="tr-detail">{why}</p> : null}
      {evidence ? <p className="tr-detail">{evidenceLine(evidence)}</p> : null}
      {plan ? <p className="tr-measure">{measureLine(plan)}</p> : null}
      <div className="tr-feature-foot">
        <SetupTrack r={r} />
        <NextLink r={r} strong />
      </div>
      {goal.length > 1 || evidence ? <Details r={r} goals={goals} summary="More reasons and evidence" shown={{ goalId: home?.goalId }} /> : null}
    </article>
  )
}

function Row({ r, goals, goalId, sharedState }: { r: TopRecommendation; goals: GoalPlan[]; goalId?: string; sharedState: boolean }) {
  const evidence = evidenceReasons(r)[0]
  const strength = strengthLabel(r)
  const line = goalId ? roleLine(r, goalId) : evidence ? evidence.title : (r.summary ?? "")
  const ready = readinessCount(r)
  return (
    <li className="tr-row">
      <div className="tr-main">
        <div className="tr-name-line">
          <Link href={`/plays/${encodeURIComponent(r.playKey)}`} className="tr-name">
            {r.name}
          </Link>
          {strength ? (
            <span className="tr-basis" data-basis="evidence" data-strength={strength.strength}>
              {goalId ? `Evidence: ${strength.label.toLowerCase()}` : strength.label}
            </span>
          ) : null}
        </div>
        <p className="tr-why">{line}</p>
        <Details r={r} goals={goals} />
      </div>
      <div className="tr-side">
        {sharedState ? null : (
          <span className="tr-ready" data-tone={!r.inCatalog ? "off" : ready === 3 ? "ok" : r.connected.state === "no" ? "warn" : "off"}>
            {r.inCatalog ? `${ready} of 3 ready` : "Not in your catalog yet"}
          </span>
        )}
        <NextLink r={r} />
      </div>
    </li>
  )
}

function Group({ group, goals }: { group: RecommendationGroup; goals: GoalPlan[] }) {
  const [all, setAll] = useState(false)
  const headingId = useId()
  const shown = all ? group.items : group.items.slice(0, GROUP_COUNT)
  const shared = sharedSetup(group.items)
  return (
    <section className="tr-group" aria-labelledby={headingId} data-kind={group.kind}>
      <header className="tr-group-head">
        {group.kind === "goal" ? (
          <>
            <span className="tr-eyebrow">For your goal</span>
            <h3 id={headingId}>
              <Link href={`/goals/${encodeURIComponent(group.goal.goalId)}`}>{group.goal.statement}</Link>
            </h3>
            <p className="tr-measure">{measureLine(group.goal)}</p>
          </>
        ) : group.kind === "evidence" ? (
          <>
            <span className="tr-eyebrow">Found in your data</span>
            <h3 id={headingId}>From records in your connected systems</h3>
            <p className="tr-detail">Not tied to a goal yet. Review the evidence before acting; results aren&rsquo;t counted toward a goal.</p>
          </>
        ) : (
          <>
            <span className="tr-eyebrow">From the library</span>
            <h3 id={headingId}>Ready to set up with what&rsquo;s connected</h3>
            <p className="tr-detail">General suggestions. Not based on your goals or data.</p>
          </>
        )}
        {shared ? <p className="tr-shared">{shared}</p> : null}
      </header>
      <ol className="tr-list">
        {shown.map((r) => (
          <Row key={r.playKey} r={r} goals={goals} goalId={group.kind === "goal" ? group.goal.goalId : undefined} sharedState={Boolean(shared)} />
        ))}
      </ol>
      {group.items.length > GROUP_COUNT ? (
        <p className="tr-note">
          <button type="button" className="tr-link" aria-expanded={all} onClick={() => setAll((v) => !v)}>
            {all ? "Show fewer" : `Show ${group.items.length - GROUP_COUNT} more`}
          </button>
        </p>
      ) : null}
    </section>
  )
}

/**
 * Plays recommended for this workspace's measured Goals and by evidence in its systems, with general
 * library picks kept apart. Advice only: nothing here installs, grants or runs anything.
 */
export function TopRecommendations({ plays, identity, scope }: Props) {
  // Goals, their plans and the evidence are all read for the active workspace and keyed by it.
  const { data, error, mutate, isLoading } = useSWR(
    scope ? (["play-recommendations", identity.key] as const) : null,
    () =>
      loadRecommendationSources({
        listGoals: () => fetchGoalList(scope),
        progress: (goalId) => objectivesApi.progress(goalId, scope),
        evidence: () => intelligenceEvidenceApi.evidenceRecommendations(scope),
      }),
    { keepPreviousData: false },
  )
  const items = data && plays ? buildTopRecommendations({ goals: data.goals, evidence: data.evidence, plays }) : null
  const featured = items?.find((r) => r.inCatalog) ?? items?.[0] ?? null
  const rest = items && featured ? items.filter((r) => r !== featured) : []
  const library = items && plays ? librarySuggestions(plays, items) : []
  const groups = data ? groupRecommendations(rest, data.goals, library) : []

  return (
    <section className="ov-panel tr" aria-labelledby="top-recs">
      <div className="pl-head">
        <div>
          <h2 id="top-recs">Top recommendations</h2>
          <span className="sub">For your measured goals and what your connected systems show. Advice only: nothing runs until you set it up and approve.</span>
        </div>
      </div>
      {error ? (
        <p role="alert" className="tr-note">
          Couldn&rsquo;t load recommendations.{" "}
          <button type="button" className="tr-link" onClick={() => void mutate()}>
            Try again
          </button>
        </p>
      ) : isLoading || !items ? (
        <p role="status" className="tr-note">
          Loading recommendations…
        </p>
      ) : !featured ? (
        <div className="tr-empty">
          <p>
            <b>No recommendations yet.</b> They come from goals Gravitre measures and from evidence in your connected systems.
          </p>
          <Link href="/goals" className="ov-btn sm">
            Open goals
          </Link>
        </div>
      ) : (
        <div className="tr-body">
          <Featured r={featured} goals={data?.goals ?? []} />
          {groups.map((g) => (
            <Group key={g.kind === "goal" ? `goal:${g.goal.goalId}` : g.kind} group={g} goals={data?.goals ?? []} />
          ))}
        </div>
      )}
      {data && (data.goalsUnread > 0 || data.evidenceUnavailable) ? (
        <p className="tr-note">
          {data.goalsUnread > 0 ? `Couldn’t read the plan for ${data.goalsUnread} ${data.goalsUnread === 1 ? "goal" : "goals"}. ` : ""}
          {data.evidenceUnavailable ? "Evidence from your connected systems isn’t available right now, so only goal plans are shown." : ""}
        </p>
      ) : null}
    </section>
  )
}
