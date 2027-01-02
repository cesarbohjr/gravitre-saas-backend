import { useCallback, useEffect, useRef, useState } from "react"
import type { Api } from "@companion/api"
import { age, greeting, initials, toAssignment, type Assignment } from "@companion/model"
import heroArt from "@web/public/illustrations/home-hero.svg?url"
import { briefingArt } from "@companion/../art"
import { onResume } from "../lib/lifecycle"
import { Icon } from "../ui/icons"

export type TodayTab = "approvals" | "assignments" | "ask"

type Totals = { hoursSaved: number | null; completed: number | null }

type Props = {
  api: Pick<Api, "approvals" | "jobs" | "weekTotals">
  /** The signed-in person's name from Core, or null when it isn't known. */
  name: string | null
  stillCurrent: () => boolean
  onTab: (tab: TodayTab) => void
  onBack?: () => void
  /** Opens the business briefing; only given to owners and admins. */
  onBriefing?: () => void
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** Core's estimate of hours saved, in whole hours. Zero is said as zero; a sliver as under an hour. */
function hours(h: number): string {
  const n = Math.round(h)
  if (n === 0 && h > 0) return "under an hour saved"
  return `about ${plural(n, "hour saved", "hours saved")}`
}

/** The week's totals, only those Core sent; null when it sent neither. */
export function weekLine(t: Totals): string | null {
  const parts = [
    t.completed !== null ? plural(t.completed, "task done", "tasks done") : "",
    // Hours saved are Core's estimate, so they're said as one.
    t.hoursSaved !== null ? hours(t.hoursSaved) : "",
  ].filter(Boolean)
  return parts.length ? `${parts.join(" · ")} this week` : null
}

/** Finished work, newest first, three at most. Anything still waiting on a person isn't a result. */
export function recentResults(jobs: Assignment[]): Assignment[] {
  return jobs
    .filter((j) => j.status === "done")
    .sort((a, b) => (b.finishedAt || b.createdAt || "").localeCompare(a.finishedAt || a.createdAt || ""))
    .slice(0, 3)
}

/**
 * Today: a one-screen summary of the workspace, from Core's own lists. It decides nothing: each
 * count opens the tab where the work is, and a count Core didn't send is a dash, never zero.
 */
export function Today({ api, name, stillCurrent, onTab, onBack, onBriefing }: Props) {
  const [waiting, setWaiting] = useState<number | null>(null)
  const [jobs, setJobs] = useState<Assignment[] | null>(null)
  const [totals, setTotals] = useState<Totals | null>(null)
  const [failed, setFailed] = useState<{ approvals: boolean; jobs: boolean }>({ approvals: false, jobs: false })
  const heading = useRef<HTMLHeadingElement>(null)

  const load = useCallback(async () => {
    const [a, j, t] = await Promise.allSettled([api.approvals(), api.jobs(), api.weekTotals()])
    // Answers for a workspace the person has left are dropped.
    if (!stillCurrent()) return
    if (a.status === "fulfilled") setWaiting(a.value.length)
    if (j.status === "fulfilled") setJobs(j.value.map(toAssignment))
    setTotals(t.status === "fulfilled" ? t.value : null)
    setFailed({ approvals: a.status === "rejected", jobs: j.status === "rejected" })
  }, [api, stillCurrent])

  useEffect(() => { void load() }, [load])
  useEffect(() => onResume(() => void load()), [load])
  useEffect(() => heading.current?.focus(), [])

  const showJobs = jobs !== null && !failed.jobs
  const count = (s: Assignment["status"]) => (showJobs ? jobs!.filter((j) => j.status === s).length : null)
  const shownWaiting = failed.approvals ? null : waiting
  // Work that ended without a confirmed result needs looking at too.
  const attention = showJobs ? (count("failed") ?? 0) + (count("unconfirmed") ?? 0) : null
  const tiles: { label: string; value: number | null; tab: TodayTab; tone: string }[] = [
    { label: "Approvals waiting", value: shownWaiting, tab: "approvals", tone: "td-wait" },
    { label: "Running now", value: count("running"), tab: "assignments", tone: "td-run" },
    { label: "Needs attention", value: attention, tab: "assignments", tone: "td-fail" },
  ]
  const problems = [failed.approvals ? "Approvals couldn't be loaded." : "", failed.jobs ? "Assignments couldn't be loaded." : ""].filter(Boolean)
  const week = totals ? weekLine(totals) : null
  const results = showJobs ? recentResults(jobs!) : null
  const today = new Date().toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })
  const quiet = shownWaiting === 0 && count("running") === 0 && attention === 0

  return (
    <main className="screen">
      {onBack ? (
        <div className="dnav">
          <button className="nav-btn" aria-label="Back" onClick={onBack}><Icon name="back" /></button>
        </div>
      ) : null}
      <div className="hero">
      <span className="hero-art" aria-hidden="true"><img src={heroArt} alt="" /></span>
      <p className="eyebrow">{today}</p>
      <h2 id="today-heading" className="hero-t" ref={heading} tabIndex={-1}>{greeting(name ?? undefined)}</h2>
      {problems.length ? <p role="alert" className="note error">{problems.join(" ")} Counts Gravitre couldn't load show a dash.</p> : null}
      <ul className="td-tiles" aria-label="Right now">
        {tiles.map((t) => (
          <li key={t.label}>
            <button className={`td-tile ${t.value ? t.tone : ""}`} onClick={() => onTab(t.tab)}>
              <span className="td-n">{t.value === null ? "–" : t.value}</span>
              <span className="td-l">{t.label}</span>
            </button>
          </li>
        ))}
      </ul>
      {quiet ? <p className="muted">Nothing needs a decision right now.</p> : null}
      {week ? <p className="td-week">{week}</p> : null}
      </div>
      {onBriefing ? (
        <button className="td-brief" onClick={onBriefing}>
          <img src={briefingArt("briefing-easel")} alt="" />
          <span><b>Business briefing</b><span>What your connected apps say needs you</span></span>
          <Icon name="chev" size={18} />
        </button>
      ) : null}
      <div className="td-actions">
        <button className="srow linkrow td-ask" onClick={() => onTab("ask")}>
          <span className="td-ic td-ic-ask"><Icon name="bubble" size={19} /></span>
          <span className="srow-t">Ask Gravitre</span>
          <Icon name="chev" size={18} />
        </button>
        {shownWaiting ? (
          <button className="srow linkrow td-review" onClick={() => onTab("approvals")}>
            <span className="td-ic td-ic-wait"><Icon name="shield" size={19} /></span>
            <span className="srow-t"><span className="td-verb">Review </span>{plural(shownWaiting, "approval", "approvals")}</span>
            <Icon name="chev" size={18} />
          </button>
        ) : null}
      </div>
      {results ? (
        <section aria-labelledby="td-results-h">
          <h3 id="td-results-h" className="sec-h">Recent results</h3>
          {results.length === 0 ? (
            <p className="muted">No finished work yet.</p>
          ) : (
            <ul className="grp td-results">
              {results.map((r) => (
                <li key={r.id} className="td-result">
                  <span className="av" aria-hidden="true">{initials(r.agent)}</span>
                  <span className="ap-main">
                    <span className="ap-title">{r.title}</span>
                    <span className="ap-sub">{[r.agent, age(r.finishedAt || r.createdAt)].filter(Boolean).join(" · ")}</span>
                  </span>
                  <span className="pill risk-low">Done</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}
    </main>
  )
}
