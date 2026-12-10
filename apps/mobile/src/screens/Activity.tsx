import { useCallback, useEffect, useState } from "react"
import type { Api } from "@companion/api"
import { errorText } from "@companion/receipt"
import { activityRows, type ActivityRow } from "../lib/activity"
import { onConnectivity, onResume } from "../lib/lifecycle"

export const ACTIVITY_OFFLINE = "You're offline. This is what Core last sent and may be out of date."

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
        <section className="detail" aria-labelledby="activity-heading">
          <button className="btn secondary back" onClick={() => setOpenId(null)}>Back to activity</button>
          <h1 id="activity-heading">{open.title}</h1>
          <p className="muted">{open.status} · {open.day} {open.time}</p>
          <dl className="rows">
            <div className="row-item"><dt>Who</dt><dd>{open.actor}</dd></div>
            {open.approval ? <div className="row-item"><dt>Approval</dt><dd>{open.approval}</dd></div> : null}
          </dl>
          {open.results.length ? (
            <>
              <h3>What it reported</h3>
              <ul className="rows">{open.results.map((l, i) => <li key={i}>{l}</li>)}</ul>
            </>
          ) : null}
          {open.link ? <button className="link" onClick={() => openUrl(open.link!)}>Open in your browser</button> : null}
        </section>
      </main>
    )
  }

  let lastDay = ""
  return (
    <main className="screen">
      <h1>Activity</h1>
      {offline}
      {error ? (
        <div role="alert" className="note error">
          {/* A failed refresh keeps the last list, and says it may be out of date. */}
          <p>{rows === null ? error : `Couldn't refresh activity (${error}). Showing what loaded earlier.`}</p>
          <button className="btn secondary" onClick={() => void load()}>Try again</button>
        </div>
      ) : null}
      {rows === null && !error ? <p className="muted">Loading…</p> : null}
      {rows && rows.length === 0 && !error ? <p className="muted">Nothing has run yet. Runs, changes and decisions show up here as they happen.</p> : null}
      {rows && rows.length ? (
        <ul className="list" aria-label="Activity">
          {rows.map((r) => {
            const header = r.day !== lastDay
            lastDay = r.day
            return (
              <li key={r.id}>
                {header ? <h2>{r.day}</h2> : null}
                <button className="card card-open" onClick={() => setOpenId(r.id)}>
                  <span className="mono muted">{r.time}</span> {r.title}
                  <br />
                  <span className="muted">{r.actor} · {r.status}</span>
                </button>
              </li>
            )
          })}
        </ul>
      ) : null}
    </main>
  )
}
