import { useCallback, useEffect, useRef, useState } from "react"
import type { Agent, Api } from "@companion/api"
import { age, initials, STATUS, toAssignment, type Assignment, type Status } from "@companion/model"
import { errorText } from "@companion/receipt"
import { onResume } from "../lib/lifecycle"
import { Icon } from "../ui/icons"
import { TONE } from "./Assignments"

type Props = {
  api: Pick<Api, "agents" | "jobs">
  stillCurrent: () => boolean
  openWeb: (path: string) => void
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

const ORDER: Record<Status, number> = { waiting: 0, running: 1, paused: 2, queued: 3, failed: 4, done: 5 }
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
export function Agents({ api, stillCurrent, openWeb, onBack }: Props) {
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

  if (open) return <AgentDetail agent={open} jobs={jobsFailed ? null : of(open.id)} openWeb={openWeb} onBack={() => setOpenId(null)} />

  return (
    <main className="screen">
      <div className="dnav">
        <button className="nav-btn" aria-label="Back" onClick={onBack}><Icon name="back" /></button>
      </div>
      <h2 id="agents-heading" className="d-title" ref={heading} tabIndex={-1}>Agents</h2>
      {error ? <p role="alert" className="note error">{error}</p> : null}
      {agents === null && !error ? <p className="muted">Loading agents…</p> : null}
      {agents?.length === 0 ? <p className="muted">No agents in this workspace yet. Create one on gravitre.app.</p> : null}
      {agents?.length && jobsFailed ? <p role="status" className="note">What each agent is working on couldn't be loaded.</p> : null}
      {agents?.length ? (
        <ul className="grp" aria-labelledby="agents-heading">
          {agents.map((a) => {
            const st = agentStatus(a.status)
            const about = [a.role, a.department].filter(Boolean).join(" · ")
            const work = jobsFailed ? null : workLine(of(a.id))
            return (
              <li key={a.id}>
                <button className="ap-row ag-row" onClick={() => setOpenId(a.id)}>
                  <span className="av" aria-hidden="true">{initials(a.name)}</span>
                  <span className="ap-main">
                    <span className="ap-top"><span className="ap-title">{a.name}</span></span>
                    {about ? <span className="ap-sub">{about}</span> : null}
                    <span className="ap-meta"><span className={`pill ${st.tone}`}>{st.label}</span>{work ? <span className="ap-agent">{work}</span> : null}</span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      ) : null}
    </main>
  )
}

/** One agent as a pushed page: who it is, its status, and its assignments from Core, newest needing you first. */
function AgentDetail({ agent, jobs, openWeb, onBack }: { agent: Agent; jobs: Assignment[] | null; openWeb: (path: string) => void; onBack: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  const st = agentStatus(agent.status)
  const about = [agent.role, agent.department].filter(Boolean).join(" · ")
  return (
    <main className="screen">
      <section className="detail" aria-labelledby="agent-heading">
        <div className="dnav">
          <button className="nav-btn" aria-label="Back to agents" onClick={onBack}><Icon name="back" /></button>
          <button className="nav-btn" aria-label="Open on gravitre.app" onClick={() => openWeb(`/agents/${encodeURIComponent(agent.id)}`)}><Icon name="ext" size={22} /></button>
        </div>
        <p className={`pill wait ${st.tone}`}><i aria-hidden="true" />{st.label}</p>
        <h2 id="agent-heading" className="d-title" ref={heading} tabIndex={-1}>{agent.name}</h2>
        {about ? <p className="d-by"><span className="av sm" aria-hidden="true">{initials(agent.name)}</span>{about}</p> : null}
        <h3 className="sec-h">Assignments</h3>
        {jobs === null ? <p className="note">This agent's assignments couldn't be loaded.</p> : null}
        {jobs?.length === 0 ? <p className="muted">Nothing assigned to this agent yet.</p> : null}
        {jobs?.length ? (
          <>
            <ul className="grp">
              {jobs.map((j) => (
                <li key={j.id} className="ag-job">
                  <span className="ap-main">
                    <span className="ap-top"><span className="ap-title">{j.title}</span><span className="ap-time">{age(j.createdAt)}</span></span>
                    <span className="ap-meta"><span className={`pill ${TONE[j.status]}`}>{STATUS[j.status].label}</span></span>
                  </span>
                </li>
              ))}
            </ul>
            <p className="foot">Decide on these in Assignments.</p>
          </>
        ) : null}
      </section>
    </main>
  )
}
