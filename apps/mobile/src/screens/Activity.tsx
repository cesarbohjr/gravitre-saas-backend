import { useCallback, useEffect, useRef, useState } from "react"
import type { Api } from "@companion/api"
import { errorText } from "@companion/receipt"
import { initials } from "@companion/model"
import { activityRows, type ActivityRow } from "../lib/activity"
import { onConnectivity, onResume } from "../lib/lifecycle"
import { Icon } from "../ui/icons"

export const ACTIVITY_OFFLINE = "You're offline. This list may be out of date."

type Props = {
  api: Pick<Api, "activity">
  appBase: string
  orgId: string
  environment: string
  stillCurrent: () => boolean
  openUrl: (url: string) => void
  initiallyOnline?: boolean
}

/**
 * What happened in the signed-in workspace, read-only, from Core's own feed. Nothing here acts on
 * anything; a link opens only if desktop's link rules allow it.
 */
export function Activity({ api, appBase, orgId, environment, stillCurrent, openUrl, initiallyOnline }: Props) {
  const [rows, setRows] = useState<ActivityRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const [openId, setOpenId] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const next = activityRows(await api.activity(50), appBase, { orgId, environment })
      // A feed that arrives after a workspace switch belongs to the old workspace: drop it.
      if (!stillCurrent()) return
      setRows(next)
      setError(null)
    } catch (err) {
      if (stillCurrent()) setError(errorText(err, "Couldn't load activity"))
    }
  }, [api, appBase, orgId, environment, stillCurrent])

  useEffect(() => { void load() }, [load])
  useEffect(() => onResume(() => void load()), [load])
  useEffect(() => onConnectivity(setOnline), [])

  const open = rows?.find((r) => r.id === openId) ?? null
  const offline = !online ? <p role="status" className="note">{ACTIVITY_OFFLINE}</p> : null

  if (open) {
    return (
      <main className="screen">
        {offline}
        <ActivityDetail row={open} onBack={() => setOpenId(null)} openUrl={openUrl} />
      </main>
    )
  }

  const days: { day: string; rows: ActivityRow[] }[] = []
  for (const r of rows ?? []) {
    const last = days[days.length - 1]
    if (last && last.day === r.day) last.rows.push(r)
    else days.push({ day: r.day, rows: [r] })
  }
  return (
    <main className="screen">
      {offline}
      {error ? (
        <div role="alert" className="note error">
          {/* A failed refresh keeps the last list, and says it may be out of date. */}
          <p>{rows === null ? error : `Couldn't refresh activity (${error}). Showing what loaded earlier.`}</p>
          <button className="btn secondary" onClick={() => void load()}>Try again</button>
        </div>
      ) : null}
      {rows === null && !error ? <p className="muted">Loading…</p> : null}
      {rows && rows.length === 0 && !error ? <p className="muted">Nothing has run yet. Runs, changes and decisions show here.</p> : null}
      {days.map((d) => (
        <section key={d.day} aria-label={d.day}>
          <h2 className="sec-h">{d.day}</h2>
          <ul className="grp">
            {d.rows.map((r) => (
              <li key={r.id}>
                <button className="ap-row act-row" onClick={() => setOpenId(r.id)}>
                  <span className="act-time mono">{r.time}</span>
                  <span className="av sm" aria-hidden="true">{initials(r.actor)}</span>
                  <span className="ap-main">
                    <span className="ap-title act-title">{r.title}</span>
                    {r.note ? <span className="ap-sub">{r.note}</span> : null}
                    <span className="sr-only">, {r.actor}</span>
                  </span>
                  <span className={`pill ${toneOf(r.status)}`}>{r.status}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </main>
  )
}

/** The pill colour for the status wording desktop uses. */
export function toneOf(status: string): string {
  if (status === "Done" || status === "Approved") return "risk-low"
  if (status === "Failed" || status === "Rejected" || status === "Cancelled") return "risk-high"
  if (status === "Waiting" || status === "Partly done" || status === "Not confirmed") return "risk-medium"
  if (status === "Running") return "tone-run"
  return ""
}

function ActivityDetail({ row, onBack, openUrl }: { row: ActivityRow; onBack: () => void; openUrl: (url: string) => void }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  return (
    <section className="detail" aria-labelledby="activity-heading">
      <div className="detail-page">
        <div className="dnav">
          <button className="nav-btn" aria-label="Back to activity" onClick={onBack}><Icon name="back" /></button>
        </div>
        <p className={`pill wait ${toneOf(row.status)}`}><i aria-hidden="true" />{row.status}</p>
        <h2 id="activity-heading" className="d-title" ref={heading} tabIndex={-1}>{row.title}</h2>
        {row.note ? <p className="muted act-note">{row.note}</p> : null}
        <p className="d-by">
          <span className="av sm" aria-hidden="true">{initials(row.actor)}</span>
          <span>{row.actor} · {row.day} {row.time}</span>
        </p>
        {row.approval ? (
          <div className="d-card">
            <h3 className="sec-h d-card-h">Details</h3>
            <dl className="d-rows kv"><div className="d-row"><dt>Approval</dt><dd>{row.approval}</dd></div></dl>
          </div>
        ) : null}
        {row.results.length ? (
          <div className="d-card">
            <h3 className="sec-h d-card-h">Result</h3>
            <ul className="d-rows">{row.results.map((l, i) => <li key={i} className="d-row"><span className="d-li">{l}</span></li>)}</ul>
          </div>
        ) : null}
        {row.link ? <button className="link d-link" onClick={() => openUrl(row.link!)}>Open in your browser</button> : null}
      </div>
    </section>
  )
}
