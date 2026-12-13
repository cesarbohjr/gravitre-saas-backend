import { useCallback, useEffect, useRef, useState } from "react"
import type { Agent, Api } from "@companion/api"
import { age, initials, STATUS, toAssignment, type Assignment, type Status } from "@companion/model"
import { errorText } from "@companion/receipt"
import { onResume } from "../lib/lifecycle"
import { Icon } from "../ui/icons"
import { TONE } from "./Assignments"

type Props = {
  api: Pick<Api, "agents" | "jobs"> & Partial<Pick<Api, "agentTools">>
  /** The workspace's name, for the line under the title; left out when it isn't known. */
  workspace?: string | null
  stillCurrent: () => boolean
  openWeb: (path: string) => void
  /** Opens Assignments, where waiting work is decided. Agents never decides anything itself. */
  onReview?: () => void
  onBack: () => void
}

/** Core's agent statuses, said plainly. An unknown one is shown as Core wrote it, never guessed. */
const AGENT_STATUS: Record<string, { label: string; tone: string }> = {
  active: { label: "Active", tone: "risk-low" },
  running: { label: "Working", tone: "tone-run" },
  idle: { label: "Idle", tone: "" },
  paused: { label: "Paused", tone: "" },
  draft: { label: "Draft", tone: "" },
  disabled: { label: "Off", tone: "" },
  error: { label: "Needs attention", tone: "risk-high" },
}

export function agentStatus(status: string | null): { label: string; tone: string } {
  if (!status) return { label: "Status unknown", tone: "" }
  const known = AGENT_STATUS[status.toLowerCase()]
  if (known) return known
  const words = status.replace(/[_-]+/g, " ").trim()
  return { label: words.charAt(0).toUpperCase() + words.slice(1), tone: "" }
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

const ORDER: Record<Status, number> = { waiting: 0, running: 1, paused: 2, queued: 3, unconfirmed: 4, failed: 4, done: 5 }
const sortJobs = (rows: Assignment[]) =>
  [...rows].sort((a, b) => ORDER[a.status] - ORDER[b.status] || (b.createdAt || "").localeCompare(a.createdAt || ""))

/** What an agent is doing now, from Core's assignments: only counts that aren't zero. */
export function workLine(jobs: Assignment[]): string | null {
  const n = (s: Status) => jobs.filter((j) => j.status === s).length
  const parts = [
    n("running") ? `${n("running")} running` : "",
    n("waiting") ? `${n("waiting")} needs you` : "",
    n("failed") ? `${n("failed")} needs attention` : "",
  ].filter(Boolean)
  return parts.length ? parts.join(" · ") : null
}

/**
 * The workspace's agents, from Core's own list, with what each is working on from Core's
 * assignments. Read-only: decisions stay in Approvals and Assignments; anything else opens the web.
 */
export function Agents({ api, workspace = null, stillCurrent, openWeb, onReview, onBack }: Props) {
  const [agents, setAgents] = useState<Agent[] | null>(null)
  const [jobs, setJobs] = useState<Assignment[] | null>(null)
  const [jobsFailed, setJobsFailed] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  const load = useCallback(async () => {
    const [a, j] = await Promise.allSettled([api.agents(), api.jobs()])
    if (!stillCurrent()) return
    if (a.status === "fulfilled") { setAgents(a.value); setError(null) }
    else setError(errorText(a.reason, "Couldn't load agents"))
    if (j.status === "fulfilled") { setJobs(j.value.map(toAssignment)); setJobsFailed(false) }
    else setJobsFailed(true)
  }, [api, stillCurrent])

  useEffect(() => { void load() }, [load])
  useEffect(() => onResume(() => void load()), [load])
  useEffect(() => { if (!openId) heading.current?.focus() }, [openId])

  const of = (id: string) => sortJobs((jobs ?? []).filter((j) => j.agentId === id))
  const open = agents?.find((a) => a.id === openId) ?? null

  if (open) {
    return (
      <AgentDetail
        agent={open}
        jobs={jobsFailed ? null : of(open.id)}
        tools={api.agentTools}
        stillCurrent={stillCurrent}
        openWeb={openWeb}
        onReview={onReview}
        onBack={() => setOpenId(null)}
      />
    )
  }

  const line = [workspace, agents ? plural(agents.length, "agent", "agents") : null].filter(Boolean).join(" · ")

  return (
    <main className="screen">
      <div className="dnav">
        <button className="nav-btn" aria-label="Back" onClick={onBack}><Icon name="back" /></button>
        <button className="nav-btn" aria-label="Agents on gravitre.app" onClick={() => openWeb("/agents")}><Icon name="ext" size={22} /></button>
      </div>
      <h2 id="agents-heading" className="d-title" ref={heading} tabIndex={-1}>Agents</h2>
      {line ? <p className="muted td-hello">{line}</p> : null}
      {error ? <p role="alert" className="note error">{error}</p> : null}
      {agents === null && !error ? <p className="muted">Loading agents…</p> : null}
      {agents?.length === 0 ? <p className="muted">No agents in this workspace yet. Create one on gravitre.app.</p> : null}
      {agents?.length && jobsFailed ? <p role="status" className="note">What each agent is working on couldn't be loaded.</p> : null}
      {agents?.length ? (
        <>
          <ul className="grp ag-list" aria-labelledby="agents-heading">
            {agents.map((a) => {
              const st = agentStatus(a.status)
              const about = [a.role, a.department].filter(Boolean).join(" · ")
              const work = jobsFailed ? null : workLine(of(a.id))
              return (
                <li key={a.id}>
                  <button className="ap-row ag-row" onClick={() => setOpenId(a.id)}>
                    <span className={`av ag-av ${hue(a.id)}`} aria-hidden="true">{initials(a.name)}</span>
                    <span className="ap-main">
                      <span className="ap-top"><span className="ap-title">{a.name}</span></span>
                      {about ? <span className="ap-sub">{about}</span> : null}
                      <span className="ap-meta"><span className={`pill ${st.tone}`}>{st.label}</span>{work ? <span className="ap-agent">{work}</span> : null}</span>
                    </span>
                    <Icon name="chev" size={18} className="ag-chev" />
                  </button>
                </li>
              )
            })}
          </ul>
          <p className="foot">Create and train agents on gravitre.app.</p>
        </>
      ) : null}
    </main>
  )
}

const WEEK_MS = 7 * 24 * 60 * 60 * 1000

/** The detail page's three counts, from this agent's assignments. Done counts only the last seven days. */
export function agentCounts(jobs: Assignment[], now = Date.now()): { waiting: number; running: number; doneThisWeek: number } {
  const recent = (j: Assignment) => {
    const t = Date.parse(j.finishedAt || j.createdAt || "")
    return Number.isFinite(t) && now - t <= WEEK_MS
  }
  return {
    waiting: jobs.filter((j) => j.status === "waiting").length,
    running: jobs.filter((j) => j.status === "running").length,
    doneThisWeek: jobs.filter((j) => j.status === "done" && recent(j)).length,
  }
}

const CONNECTOR_NAMES: Record<string, string> = {
  hubspot: "HubSpot", gmail: "Gmail", google_drive: "Google Drive", gdrive: "Google Drive", salesforce: "Salesforce",
  slack: "Slack", notion: "Notion", apollo: "Apollo", linear: "Linear", zapier: "Zapier", outlook: "Outlook",
  google_calendar: "Google Calendar", github: "GitHub", jira: "Jira", stripe: "Stripe", intercom: "Intercom",
}

/** A connector type as people know it; an unknown one is tidied, never renamed. */
export function connectorName(type: string): string {
  const known = CONNECTOR_NAMES[type.toLowerCase()]
  if (known) return known
  const words = type.replace(/[_-]+/g, " ").trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** A steady colour per agent, so the same agent looks the same everywhere on the phone. */
function hue(id: string): string {
  let h = 0
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0
  return `hue-${h % 4}`
}

/**
 * One agent as a pushed page: who it is, what needs you, its assignments and, for admins, the
 * connectors Core lets it use. Waiting work opens Assignments to be decided; nothing is decided here.
 */
function AgentDetail(props: {
  agent: Agent
  jobs: Assignment[] | null
  tools?: (agentId: string) => Promise<string[]>
  stillCurrent: () => boolean
  openWeb: (path: string) => void
  onReview?: () => void
  onBack: () => void
}) {
  const { agent, jobs, tools, stillCurrent, openWeb, onReview, onBack } = props
  const heading = useRef<HTMLHeadingElement>(null)
  const [canUse, setCanUse] = useState<string[] | null>(null)
  useEffect(() => heading.current?.focus(), [])
  useEffect(() => {
    if (!tools) return
    let live = true
    // A refusal (Core shows these to admins only) or a failure leaves the section out.
    void tools(agent.id).then((t) => { if (live && stillCurrent()) setCanUse(t) }).catch(() => {})
    return () => { live = false }
  }, [tools, agent.id, stillCurrent])

  const st = agentStatus(agent.status)
  const about = [agent.role, agent.department].filter(Boolean).join(" · ")
  const counts = jobs ? agentCounts(jobs) : null
  const needs = jobs?.filter((j) => j.status === "waiting") ?? []
  const rest = jobs?.filter((j) => j.status !== "waiting") ?? []
  const stats: { label: string; value: number | null; tone: string }[] = [
    { label: "Needs you", value: counts?.waiting ?? null, tone: "td-wait" },
    { label: "Running", value: counts?.running ?? null, tone: "" },
    { label: "Done this week", value: counts?.doneThisWeek ?? null, tone: "" },
  ]
  return (
    <main className="screen">
      <section className="detail" aria-labelledby="agent-heading">
        <div className="dnav">
          <button className="nav-btn" aria-label="Back to agents" onClick={onBack}><Icon name="back" /></button>
          <button className="nav-btn" aria-label="Open on gravitre.app" onClick={() => openWeb(`/agents/${encodeURIComponent(agent.id)}`)}><Icon name="ext" size={22} /></button>
        </div>
        <div className="ag-head">
          <span className={`av ag-av lg ${hue(agent.id)}`} aria-hidden="true">{initials(agent.name)}</span>
          <div>
            <h2 id="agent-heading" className="d-title" ref={heading} tabIndex={-1}>{agent.name}</h2>
            {about ? <p className="ap-sub">{about}</p> : null}
            <p className="ag-st"><span className={`pill ${st.tone}`}>{st.label}</span></p>
          </div>
        </div>
        {jobs === null ? <p className="note">This agent's assignments couldn't be loaded.</p> : null}
        <ul className="td-tiles ag-stats" aria-label="This agent">
          {stats.map((t) => (
            <li key={t.label}>
              <div className={`td-tile ${t.value ? t.tone : ""}`}>
                <span className="td-n">{t.value === null ? "–" : t.value}</span>
                <span className="td-l">{t.label}</span>
              </div>
            </li>
          ))}
        </ul>
        {needs.length ? (
          <>
            <h3 className="sec-h">Needs you</h3>
            <ul className="grp">
              {needs.map((j) => (
                <li key={j.id} className="ag-job ag-need">
                  <span className="ap-main">
                    <span className="ap-title">{j.title}</span>
                    <span className="ap-meta"><span className={`pill ${TONE[j.status]}`}>{STATUS[j.status].label}</span><span className="ap-time">{age(j.createdAt)}</span></span>
                  </span>
                  {onReview ? <button className="btn primary ag-review" onClick={onReview}>Review</button> : null}
                </li>
              ))}
            </ul>
          </>
        ) : null}
        <h3 className="sec-h">Assignments</h3>
        {jobs?.length === 0 ? <p className="muted">Nothing assigned to this agent yet.</p> : null}
        {jobs && jobs.length > 0 && rest.length === 0 ? <p className="muted">Nothing else right now.</p> : null}
        {rest.length ? (
          <ul className="grp">
            {rest.map((j) => (
              <li key={j.id} className="ag-job">
                <span className="ap-main">
                  <span className="ap-top"><span className="ap-title">{j.title}</span><span className="ap-time">{age(j.finishedAt || j.createdAt)}</span></span>
                  <span className="ap-meta"><span className={`pill ${TONE[j.status]}`}>{STATUS[j.status].label}</span></span>
                </span>
              </li>
            ))}
          </ul>
        ) : null}
        {jobs?.length ? <p className="foot">Decide on waiting work in Assignments.</p> : null}
        {canUse?.length ? (
          <>
            <h3 className="sec-h">Can use</h3>
            <ul className="ag-tools" aria-label="Connectors this agent can use">
              {canUse.map((t) => <li key={t} className="chip">{connectorName(t)}</li>)}
            </ul>
          </>
        ) : null}
      </section>
    </main>
  )
}
