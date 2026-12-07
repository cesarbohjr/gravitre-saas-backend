"use client"

import Link from "next/link"
import { useState } from "react"
import useSWR from "swr"
import type { PlayListItem } from "@/lib/api"
import { objectivesApi } from "@/lib/api"
import { fetchGoalList } from "@/lib/goals-list"
import { intelligenceEvidenceApi } from "@/lib/intelligence-evidence-api"
import {
  CAN_ACT_LABEL,
  CONNECTED_LABEL,
  INSTALLED_LABEL,
  buildTopRecommendations,
  loadRecommendationSources,
  reasonLine,
  type TopRecommendation,
} from "@/lib/plays/top-recommendations"

const TOP_COUNT = 5

type Props = {
  /** `/api/plays` as the page already loaded it. */
  plays: PlayListItem[] | undefined
  orgId: string | null
}

function Pill({ ok, warn, children }: { ok?: boolean; warn?: boolean; children: React.ReactNode }) {
  return (
    <span className="tr-pill" data-tone={ok ? "ok" : warn ? "warn" : "off"}>
      <span aria-hidden>{ok ? "✓ " : ""}</span>
      {children}
    </span>
  )
}

function Row({ r }: { r: TopRecommendation }) {
  const evidence = r.reasons.find((x) => x.kind === "evidence")
  const goalWhy = r.reasons.find((x) => x.kind === "goal" && x.why)
  return (
    <li className="tr-row">
      <div className="tr-main">
        <Link href={`/plays/${encodeURIComponent(r.playKey)}`} className="tr-name">
          {r.name}
        </Link>
        <p className="tr-why">{reasonLine(r)}</p>
        {goalWhy && goalWhy.kind === "goal" ? <p className="tr-detail">{goalWhy.why}</p> : null}
        {evidence && evidence.kind === "evidence" ? <p className="tr-detail">{evidence.description}</p> : null}
      </div>
      <div className="tr-side">
        {r.inCatalog ? (
          <span className="tr-pills" aria-label="Readiness">
            <Pill ok={r.connected.state === "yes"} warn={r.connected.state === "no"}>
              {CONNECTED_LABEL(r.connected)}
            </Pill>
            <Pill ok={r.installed === "yes"}>{INSTALLED_LABEL[r.installed]}</Pill>
            <Pill ok={r.canAct === "yes"}>{CAN_ACT_LABEL[r.canAct]}</Pill>
          </span>
        ) : (
          <span className="tr-detail">Not in this workspace&rsquo;s Play catalog.</span>
        )}
        {r.inCatalog ? (
          <Link href={r.next.href} className="ov-btn sm">
            {r.next.label}
            <span className="ov-sr"> for {r.name}</span>
          </Link>
        ) : null}
      </div>
    </li>
  )
}

/**
 * Plays recommended for this workspace's measurable Goals and by Nexus evidence. Advice only:
 * nothing here installs, grants or runs anything.
 */
export function TopRecommendations({ plays, orgId }: Props) {
  const { data, error, mutate, isLoading } = useSWR(`play-recommendations:${orgId ?? "default"}`, () =>
    loadRecommendationSources({
      listGoals: fetchGoalList,
      progress: (goalId) => objectivesApi.progress(goalId, orgId),
      evidence: intelligenceEvidenceApi.evidenceRecommendations,
    }),
  )
  const [showAll, setShowAll] = useState(false)
  const items = data && plays ? buildTopRecommendations({ goals: data.goals, evidence: data.evidence, plays }) : null

  return (
    <section className="ov-panel tr" aria-labelledby="top-recs">
      <div className="pl-head">
        <div>
          <h2 id="top-recs">Top recommendations</h2>
          <span className="sub">For your measurable goals and what Nexus found. Advice only: nothing runs until you set it up and approve.</span>
        </div>
      </div>
      {error ? (
        <p role="alert" className="tr-note">
          Could not load recommendations.{" "}
          <button type="button" className="tr-link" onClick={() => void mutate()}>
            Try again
          </button>
        </p>
      ) : isLoading || !items ? (
        <p role="status" className="tr-note">
          Loading recommendations…
        </p>
      ) : items.length === 0 ? (
        <div className="tr-empty">
          <p>
            <b>No recommendations yet.</b> They come from goals with a measurable number and from Nexus evidence in your connected systems.
          </p>
          <Link href="/goals/new" className="ov-btn sm">
            Plan a goal around a number
          </Link>
        </div>
      ) : (
        <>
          <ol className="tr-list">
            {(showAll ? items : items.slice(0, TOP_COUNT)).map((r) => (
              <Row key={r.playKey} r={r} />
            ))}
          </ol>
          {items.length > TOP_COUNT ? (
            <p className="tr-note">
              <button type="button" className="tr-link" aria-expanded={showAll} onClick={() => setShowAll((v) => !v)}>
                {showAll ? "Show the top 5 only" : `Show ${items.length - TOP_COUNT} more`}
              </button>
            </p>
          ) : null}
        </>
      )}
      {data && (data.goalsUnread > 0 || data.evidenceUnavailable) ? (
        <p className="tr-note">
          {data.goalsUnread > 0 ? `Couldn’t read the plan for ${data.goalsUnread} ${data.goalsUnread === 1 ? "goal" : "goals"}. ` : ""}
          {data.evidenceUnavailable ? "Nexus evidence isn’t available right now, so only goal plans are shown." : ""}
        </p>
      ) : null}
    </section>
  )
}
