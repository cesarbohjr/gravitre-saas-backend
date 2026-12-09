import { useCallback, useEffect, useRef, useState } from "react"
import type { Api } from "@companion/api"
import { progressLine, STATUS, toAssignment, type Assignment, type Status } from "@companion/model"
import { errorText } from "@companion/receipt"
import { isUnconfirmed, reconcileJobs, releaseUnconfirmed } from "@companion/recovery"
import { OFFLINE_DECISIONS } from "../lib/decide"
import { actOnAssignment, ASSIGNMENT_HELD, canDecide, canPause, ROLE_CANT_APPROVE, type AssignmentAction } from "../lib/assignments"
import { onConnectivity, onResume } from "../lib/lifecycle"

const REASON_MAX = 500

type Props = {
  api: Pick<Api, "jobs" | "approveJob" | "rejectJob" | "pauseJob" | "capabilities">
  jobScope: string
  stillCurrent: () => boolean
  initiallyOnline?: boolean
  openWeb?: (path: string) => void
}

/** Waiting for a person first, then what's running, then the rest, newest first within each. */
const ORDER: Record<Status, number> = { waiting: 0, running: 1, paused: 2, queued: 3, failed: 4, done: 5 }
const sortRows = (rows: Assignment[]) =>
  [...rows].sort((a, b) => ORDER[a.status] - ORDER[b.status] || (b.createdAt || "").localeCompare(a.createdAt || ""))

/**
 * Assignments from Core's own list, pinned to the signed-in workspace. Decisions are taken from an
 * assignment's detail, never from the list, and follow the same one-request rules as approvals.
 */
export function Assignments({ api, jobScope, stillCurrent, initiallyOnline, openWeb = () => {} }: Props) {
  const [rows, setRows] = useState<Assignment[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const [busy, setBusy] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState("")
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

  const open = rows?.find((a) => a.id === openId) ?? null

  const act = async (a: Assignment, action: AssignmentAction) => {
    if (busy) return
    setBusy(true)
    const result = await actOnAssignment({ api, jobScope, assignment: a, action, reason, online, stillCurrent })
    setBusy(false)
    setMessage(result)
    if (result.tone === "ok") { setRejecting(false); setReason("") }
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
    const held = isUnconfirmed(jobScope, open.id)
    const done = open.steps.filter((s) => s.state === "done").length
    const blocked = !online || busy || held || !canApprove
    return (
      <main className="screen">
        {banner}
        <section className="detail" aria-labelledby="assignment-heading">
          <button className="btn secondary back" onClick={() => { setOpenId(null); setMessage(null); setRejecting(false) }}>Back to assignments</button>
          <h1 id="assignment-heading">{open.title}</h1>
          <p className="muted">{STATUS[open.status].label} · {open.agent}</p>
          {open.objective ? <p>{open.objective}</p> : null}
          {open.approvalPrompt && canDecide(open) ? <p className="note">{open.approvalPrompt}</p> : null}
          {open.outcome && !canDecide(open) ? <p className="note">{open.outcome}</p> : null}
          {open.steps.length ? (
            <>
              <h2>Plan · {done} of {open.steps.length} done</h2>
              <ol className="rows">
                {open.steps.map((s, i) => (
                  <li key={i} className="row-item"><span>{s.title}</span> <span className="muted">{STATUS[s.state as Status]?.label ?? s.state}</span></li>
                ))}
              </ol>
            </>
          ) : null}
          {canDecide(open) ? (
            <>
              {held ? <p role="status" className="note">{ASSIGNMENT_HELD}</p> : null}
              {!canApprove ? <p className="note">{ROLE_CANT_APPROVE}</p> : null}
              {rejecting ? (
                <div className="reject">
                  <label htmlFor="assignment-reason">Reason (optional)</label>
                  <textarea id="assignment-reason" maxLength={REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)} />
                  <p className="muted">{reason.length} of {REASON_MAX} characters. {open.agent} sees this.</p>
                  <div className="row">
                    <button className="btn secondary" disabled={busy} onClick={() => setRejecting(false)}>Cancel</button>
                    <button className="btn danger" disabled={blocked} onClick={() => void act(open, "reject")}>Reject</button>
                  </div>
                </div>
              ) : (
                <div className="row">
                  <button className="btn primary" disabled={blocked} onClick={() => void act(open, "approve")}>Approve</button>
                  <button className="btn secondary" disabled={blocked} onClick={() => setRejecting(true)}>Reject…</button>
                </div>
              )}
              {held ? (
                <button className="btn secondary" onClick={() => { releaseUnconfirmed(jobScope, open.id); setMessage(null); setTick((t) => t + 1) }}>
                  I checked, let me decide again
                </button>
              ) : null}
            </>
          ) : null}
          {canPause(open) ? (
            <div className="row">
              <button className="btn secondary" disabled={!online || busy} onClick={() => void act(open, "pause")}>Pause</button>
            </div>
          ) : null}
          <button className="link" onClick={() => openWeb(`/assignments/${encodeURIComponent(open.id)}`)}>Open on gravitre.app</button>
        </section>
      </main>
    )
  }

  return (
    <main className="screen">
      <h1>Assignments</h1>
      {banner}
      {settled.map((line) => <p key={line} className="note">{line}</p>)}
      {loadError ? <p role="alert" className="note error">{loadError}</p> : null}
      {rows === null && !loadError ? <p>Loading assignments…</p> : null}
      {rows?.length === 0 ? <p>No assignments yet. Hand an objective to an agent on gravitre.app.</p> : null}
      <ul className="list">
        {rows?.map((a) => (
          <li key={a.id} className="card">
            <button className="card-open" onClick={() => { setMessage(null); setRejecting(false); setReason(""); setOpenId(a.id) }}>
              <h2>{a.title}</h2>
              <p className="muted">{STATUS[a.status].label}{progressLine(a) && a.status !== "done" && a.status !== "failed" ? ` · ${progressLine(a)}` : ""}</p>
              {isUnconfirmed(jobScope, a.id) ? <p className="note">{ASSIGNMENT_HELD}</p> : null}
            </button>
          </li>
        ))}
      </ul>
    </main>
  )
}
