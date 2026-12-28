import { useCallback, useEffect, useRef, useState } from "react"
import type { Api } from "@companion/api"
import { age, initials, STATUS, systemBadge, toAssignment, type Assignment, type Status } from "@companion/model"
import { errorText } from "@companion/receipt"
import { isUnconfirmed, reconcileJobs, releaseUnconfirmed } from "@companion/recovery"
import { OFFLINE_DECISIONS } from "../lib/decide"
import { actOnAssignment, ASSIGNMENT_HELD, canDecide, canPause, ROLE_CANT_APPROVE, type AssignmentAction } from "../lib/assignments"
import { onConnectivity, onResume } from "../lib/lifecycle"
import { Icon } from "../ui/icons"
import { RejectSheet } from "../ui/RejectSheet"
import type { ConfirmApprove } from "../lib/approval-lock"
import { LINK_ASSIGNMENT_GONE } from "../lib/open-link"

const REASON_MAX = 500

type Props = {
  api: Pick<Api, "jobs" | "approveJob" | "rejectJob" | "pauseJob" | "capabilities">
  jobScope: string
  stillCurrent: () => boolean
  /** Face ID / screen lock before an approve (approval-lock.ts). */
  confirmApprove: ConfirmApprove
  initiallyOnline?: boolean
  openWeb?: (path: string) => void
  /** An assignment a link pointed at: opened once the list is read, or the screen says it isn't there. */
  openFirst?: string | null
  onOpened?: () => void
}

/** Waiting for a person first, then what's running, then the rest, newest first within each. */
const ORDER: Record<Status, number> = { waiting: 0, running: 1, paused: 2, queued: 3, unconfirmed: 4, failed: 4, done: 5 }
const sortRows = (rows: Assignment[]) =>
  [...rows].sort((a, b) => ORDER[a.status] - ORDER[b.status] || (b.createdAt || "").localeCompare(a.createdAt || ""))

/**
 * Assignments from Core's own list, pinned to the signed-in workspace. Decisions are taken from an
 * assignment's detail, never from the list, and follow the same one-request rules as approvals.
 */
export function Assignments({ api, jobScope, stillCurrent, confirmApprove, initiallyOnline, openWeb = () => {}, openFirst = null, onOpened }: Props) {
  const [rows, setRows] = useState<Assignment[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const [busy, setBusy] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [view, setView] = useState<"active" | "done">("active")
  const [canApprove, setCanApprove] = useState(true)
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null)
  const [settled, setSettled] = useState<string[]>([])
  const [, setTick] = useState(0)
  const status = useRef<HTMLParagraphElement>(null)

  const load = useCallback(async () => {
    try {
      const next = sortRows((await api.jobs()).map(toAssignment))
      if (!stillCurrent()) return
      setRows(next)
      setLoadError(null)
      setSettled(reconcileJobs(jobScope, next))
    } catch (err) {
      if (stillCurrent()) setLoadError(errorText(err, "Couldn't load assignments"))
    }
  }, [api, jobScope, stillCurrent])

  useEffect(() => { void load() }, [load])
  useEffect(() => onResume(() => void load()), [load])
  useEffect(() => onConnectivity(setOnline), [])
  useEffect(() => { if (message) status.current?.focus() }, [message])
  useEffect(() => {
    // Unknown capabilities leave the buttons on, as on desktop: Core enforces the role either way.
    void api.capabilities().then((caps) => {
      if (stillCurrent() && caps) setCanApprove(caps.capabilities.includes("approve_writes"))
    }).catch(() => {})
  }, [api, stillCurrent])

  // A link opens only the assignment it names, and only from Core's own list.
  const opened = useRef(onOpened)
  opened.current = onOpened
  useEffect(() => {
    if (!openFirst || rows === null) return
    if (rows.some((a) => a.id === openFirst)) {
      setMessage(null)
      setRejecting(false)
      setOpenId(openFirst)
    } else setMessage({ tone: "error", text: LINK_ASSIGNMENT_GONE })
    opened.current?.()
  }, [openFirst, rows])

  const open = rows?.find((a) => a.id === openId) ?? null

  const act = async (a: Assignment, action: AssignmentAction, reason = "") => {
    if (busy) return
    setBusy(true)
    const result = await actOnAssignment({ api, jobScope, assignment: a, action, reason, online, stillCurrent, confirmApprove })
    setBusy(false)
    setMessage(result)
    // The result shows on the page, so the sheet closes whatever Core answered.
    setRejecting(false)
    // Core's list decides what the screen shows next, whatever the answer was.
    void load()
  }

  const banner = (
    <>
      {!online ? <p role="status" className="note">{OFFLINE_DECISIONS}</p> : null}
      {message ? <p ref={status} tabIndex={-1} role="status" className={`note ${message.tone}`}>{message.text}</p> : null}
    </>
  )

  if (open) {
    return (
      <main className="screen">
        {banner}
        <AssignmentDetail
          assignment={open}
          held={isUnconfirmed(jobScope, open.id)}
          online={online}
          busy={busy}
          canApprove={canApprove}
          rejecting={rejecting}
          setRejecting={setRejecting}
          onBack={() => { setOpenId(null); setMessage(null); setRejecting(false) }}
          onAct={(action, reason) => void act(open, action, reason)}
          onRelease={() => { releaseUnconfirmed(jobScope, open.id); setMessage(null); setTick((t) => t + 1) }}
          openWeb={openWeb}
        />
      </main>
    )
  }

  const active = rows?.filter((a) => a.status !== "done") ?? []
  const done = rows?.filter((a) => a.status === "done") ?? []
  const shown = view === "active" ? active : done
  return (
    <main className="screen">
      {banner}
      {settled.map((line) => <p key={line} className="note">{line}</p>)}
      {loadError ? <p role="alert" className="note error">{loadError}</p> : null}
      {rows === null && !loadError ? <p className="muted">Loading assignments…</p> : null}
      {rows?.length === 0 ? <p className="muted">No assignments yet. Give an agent some work on gravitre.app.</p> : null}
      {rows?.length ? (
        <div className="seg" role="group" aria-label="Show">
          <button aria-pressed={view === "active"} onClick={() => setView("active")}>Active {active.length}</button>
          <button aria-pressed={view === "done"} onClick={() => setView("done")}>Done {done.length}</button>
        </div>
      ) : null}
      {rows?.length && !shown.length ? <p className="muted">{view === "active" ? "Nothing is active." : "Nothing is done yet."}</p> : null}
      {GROUPS.map((g) => {
        const list = shown.filter((a) => g.statuses.includes(a.status))
        if (!list.length) return null
        return (
          <section key={g.title} aria-labelledby={`as-${g.key}`}>
            <h2 id={`as-${g.key}`} className="sec-h">{g.title}</h2>
            <ul className="grp">
              {list.map((a) => (
                <li key={a.id}>
                  <AssignmentRow a={a} held={isUnconfirmed(jobScope, a.id)} onOpen={() => { setMessage(null); setRejecting(false); setOpenId(a.id) }} />
                </li>
              ))}
            </ul>
          </section>
        )
      })}
    </main>
  )
}

const GROUPS: { key: string; title: string; statuses: Status[] }[] = [
  { key: "you", title: "Needs approval", statuses: ["waiting"] },
  { key: "run", title: "Running", statuses: ["running"] },
  { key: "later", title: "Queued or paused", statuses: ["queued", "paused"] },
  { key: "att", title: "Needs attention", statuses: ["failed", "unconfirmed"] },
  { key: "done", title: "Done", statuses: ["done"] },
]

/** The status pill's colour, from Core's status. */
export const TONE: Record<Status, string> = { waiting: "risk-medium", running: "tone-run", failed: "risk-high", unconfirmed: "risk-medium", done: "risk-low", queued: "", paused: "" }

/** Steps done out of the plan, only when Core reported a plan or a percentage. */
export function progressOf(a: Assignment): { value: number; label: string } | null {
  if (a.status === "done" || a.status === "failed" || a.status === "unconfirmed") return null
  const total = a.steps.length
  if (total > 1) {
    const doneSteps = a.steps.filter((s) => s.state === "done").length
    return { value: doneSteps / total, label: `Step ${Math.min(doneSteps + 1, total)} of ${total}` }
  }
  if (a.progress != null) return { value: a.progress / 100, label: `${a.progress}%` }
  return null
}

/** The row's second line: what is waiting, what went wrong, or the objective. */
export function assignmentLine(a: Assignment): string | null {
  if (a.status === "waiting" && a.approvalPrompt) return a.approvalPrompt
  if ((a.status === "failed" || a.status === "unconfirmed" || a.status === "done") && a.outcome) return a.outcome
  return hasObjective(a) ? a.objective : null
}

/** The model writes "Agent task" when Core sent no readable objective: that is not shown as one. */
const hasObjective = (a: Assignment) => Boolean(a.objective) && a.objective !== a.title && a.objective !== "Agent task"

function AssignmentRow({ a, held, onOpen }: { a: Assignment; held: boolean; onOpen: () => void }) {
  const p = progressOf(a)
  const line = assignmentLine(a)
  return (
    <button className="ap-row" onClick={onOpen}>
      <span className="av" aria-hidden="true">{initials(a.agent)}</span>
      <span className="ap-main">
        <span className="ap-top"><span className="ap-title">{a.title}</span><span className="ap-time">{age(a.createdAt)}</span></span>
        {line ? <span className="ap-sub">{line}</span> : null}
        {p ? (
          <span className="prog">
            <span className="pbar" aria-hidden="true"><i className={a.status === "waiting" ? "wait" : undefined} style={{ width: `${Math.round(p.value * 100)}%` }} /></span>
            <span className="prog-l">{p.label}</span>
          </span>
        ) : null}
        <span className="ap-meta"><span className={`pill ${TONE[a.status]}`}>{STATUS[a.status].label}</span><span className="ap-agent">{a.agent}</span></span>
        {held ? <span className="held">{ASSIGNMENT_HELD}</span> : null}
      </span>
    </button>
  )
}

type DetailProps = {
  assignment: Assignment
  held: boolean
  online: boolean
  busy: boolean
  canApprove: boolean
  rejecting: boolean
  setRejecting: (v: boolean) => void
  onBack: () => void
  onAct: (action: AssignmentAction, reason?: string) => void
  onRelease: () => void
  openWeb: (path: string) => void
}

/** One assignment as a pushed page: its plan as steps, and the decision bar when Core shows it waiting. */
function AssignmentDetail({ assignment: a, held, online, busy, canApprove, rejecting, setRejecting, onBack, onAct, onRelease, openWeb }: DetailProps) {
  const heading = useRef<HTMLHeadingElement>(null)
  const rejectButton = useRef<HTMLButtonElement>(null)
  const reopenFocus = useRef(false)
  useEffect(() => heading.current?.focus(), [])
  useEffect(() => { if (!rejecting && reopenFocus.current) rejectButton.current?.focus() }, [rejecting])
  const doneSteps = a.steps.filter((s) => s.state === "done").length
  const blocked = !online || busy || held || !canApprove
  const deciding = canDecide(a)
  const systems = [...new Set(a.steps.map((s) => systemBadge(s.system)).filter(Boolean))]
  const closeSheet = () => { reopenFocus.current = true; setRejecting(false) }
  const sheetOpen = rejecting && deciding && !held

  return (
    <section className="detail" aria-labelledby="assignment-heading">
      <div className="detail-page" inert={sheetOpen}>
        <div className="dnav">
          <button className="nav-btn" aria-label="Back to assignments" onClick={onBack}><Icon name="back" /></button>
          <button className="nav-btn" aria-label="Open on gravitre.app" onClick={() => openWeb(`/assignments/${encodeURIComponent(a.id)}`)}><Icon name="ext" size={22} /></button>
        </div>
        <p className={`pill wait ${TONE[a.status]}`}><i aria-hidden="true" />{STATUS[a.status].label}</p>
        <h2 id="assignment-heading" className="d-title" ref={heading} tabIndex={-1}>{a.title}</h2>
        <p className="d-by">
          <span className="av sm" aria-hidden="true">{initials(a.agent)}</span>
          <span>{[a.agent, age(a.createdAt)].filter(Boolean).join(" · ")}</span>
        </p>
        {hasObjective(a) ? <p className="d-text">{a.objective}</p> : null}
        {/* Core's approval prompt shows in the plan's "Approval" step, so it isn't repeated here. */}
        {a.outcome && !deciding ? <p className="note">{a.outcome}</p> : null}

        {a.steps.length ? (
          <div className="d-card">
            <h3 className="sec-h d-card-h steps-h">Steps<span>{doneSteps} of {a.steps.length} done</span></h3>
            <ol className="steps">
              {a.steps.map((s, i) => (
                <li key={i} className={`step ${s.state}`}>
                  <span className="dot" aria-hidden="true">{s.state === "done" ? <Icon name="check" size={16} /> : s.state === "failed" ? <Icon name="warn" size={16} /> : i + 1}</span>
                  <span className="step-main">
                    <span className="step-t">{s.title}</span>
                    <span className="step-s">{[STATUS[s.state as Status]?.label ?? s.state, s.detail !== "Done" ? s.detail : ""].filter(Boolean).join(" · ")}</span>
                  </span>
                  {systemBadge(s.system) ? <span className="app" aria-hidden="true">{systemBadge(s.system)}</span> : null}
                </li>
              ))}
            </ol>
          </div>
        ) : null}

        <div className="d-card">
          <h3 className="sec-h d-card-h">Details</h3>
          <dl className="d-rows kv">
            <div className="d-row"><dt>Agent</dt><dd>{a.agent}</dd></div>
            {systems.length ? <div className="d-row"><dt>Systems</dt><dd>{systems.map((b) => <span key={b} className="app">{b}</span>)}</dd></div> : null}
          </dl>
        </div>

        {deciding && !sheetOpen ? (
          <div className="dbar">
            {!canApprove ? <p className="note">{ROLE_CANT_APPROVE}</p> : null}
            {held ? (
              <>
                <p role="status" className="note">{ASSIGNMENT_HELD}</p>
                <button className="btn secondary" onClick={onRelease}>I checked, let me decide again</button>
              </>
            ) : (
              <div className="row">
                <button ref={rejectButton} className="btn ghost-danger" disabled={blocked} onClick={() => setRejecting(true)}>Reject</button>
                <button className="btn primary wide" disabled={blocked} onClick={() => onAct("approve")}>Approve</button>
              </div>
            )}
          </div>
        ) : null}
        {canPause(a) ? (
          <div className="dbar">
            <div className="row"><button className="btn secondary" disabled={!online || busy} onClick={() => onAct("pause")}>Pause</button></div>
          </div>
        ) : null}
      </div>
      {sheetOpen ? (
        <RejectSheet
          fieldId="assignment-reason"
          summary={{ title: a.title, sub: [a.agent, a.steps.length ? `step ${Math.min(doneSteps + 1, a.steps.length)} of ${a.steps.length}` : ""].filter(Boolean).join(" · ") }}
          nothingRuns="The waiting step doesn't run."
          reader={a.agent || "The agent"}
          max={REASON_MAX}
          busy={busy}
          canDecide={!blocked}
          onCancel={closeSheet}
          onReject={(reason) => onAct("reject", reason)}
        />
      ) : null}
    </section>
  )
}
