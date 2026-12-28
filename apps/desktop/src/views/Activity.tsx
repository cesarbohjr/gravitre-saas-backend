import { useEffect, useMemo, useState } from "react"
import { ART } from "../art"
import { useStore } from "../store"
import { AgentAvatar, Empty, ErrorLine, Icon, Logo } from "../ui"
import {
  activityActor,
  activityApproval as approvalLine,
  activityNote as noteOf,
  activityResults as resultLines,
  activityStatus,
  activitySystems as systemsOf,
  activityTitle as titleOf,
  clock,
  dayLabel,
  systemName,
} from "../lib/model"
import { identityOf } from "../lib/identity"

export function Activity() {
  const { activity, nav, refresh, web, agents } = useStore()
  const [open, setOpen] = useState<string | null>(nav.select ?? null)
  const [agent, setAgent] = useState("")
  const [system, setSystem] = useState("")

  useEffect(() => {
    if (nav.select) setOpen(nav.select)
  }, [nav.select])

  const events = activity.data
  const actors = useMemo(() => [...new Set(events.map(activityActor))].sort(), [events])
  const systems = useMemo(() => [...new Set(events.flatMap(systemsOf))].sort(), [events])
  const shown = events.filter((e) => (!agent || activityActor(e) === agent) && (!system || systemsOf(e).includes(system)))
  const dr = events.find((e) => e.id === open) || null
  const days = shown.reduce<{ day: string; rows: typeof shown }[]>((all, e) => {
    const day = dayLabel(e.created_at)
    if (all[all.length - 1]?.day === day) all[all.length - 1].rows.push(e)
    else all.push({ day, rows: [e] })
    return all
  }, [])

  return (
    <div className="body fade" style={{ minHeight: 0 }}>
      <section className="dpane" aria-label="Activity">
        <div className="lhead" style={{ padding: "18px 24px 8px" }}>
          <h1>Activity</h1>
          <span style={{ flex: 1 }} />
          <select className="select select-sm" style={{ width: "auto" }} aria-label="Agent" value={agent} onChange={(e) => setAgent(e.target.value)}>
            <option value="">All agents</option>
            {actors.map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
          <select className="select select-sm" style={{ width: "auto" }} aria-label="System" value={system} onChange={(e) => setSystem(e.target.value)}>
            <option value="">All systems</option>
            {systems.map((s) => (
              <option key={s} value={s}>
                {systemName(s)}
              </option>
            ))}
          </select>
        </div>
        <div className="scroll" style={{ flex: 1, padding: "0 16px 16px" }}>
          {activity.error && !activity.at ? <ErrorLine message={activity.error} onRetry={() => void refresh("activity")} /> : null}
          {/* A failed refresh keeps the last list, and says it may be out of date. */}
          {activity.error && activity.at ? (
            <ErrorLine message={`Couldn't refresh activity (${activity.error}). Showing what loaded at ${clock(new Date(activity.at).toISOString())}.`} onRetry={() => void refresh("activity")} />
          ) : null}
          {activity.error && !activity.at ? null : shown.length === 0 ? (
            activity.at ? (
              events.length ? (
                <div className="sub" style={{ padding: 12 }}>
                  Nothing matches these filters.
                </div>
              ) : (
                <Empty art={ART.reports} title="Nothing has run yet" body="Runs, changes and decisions show here." />
              )
            ) : (
              <div className="sub" style={{ padding: 12 }}>
                Loading…
              </div>
            )
          ) : null}
          {days.map(({ day, rows }) => (
            <section key={day} className="card" style={{ marginTop: 14, overflow: "hidden" }}>
              <div className="sech">
                <h2>{day}</h2>
              </div>
              {rows.map((e) => {
                const st = activityStatus(e)
                return (
                  <button key={e.id} className={`rw rwb ${open === e.id ? "on" : ""}`} aria-current={open === e.id ? "true" : undefined} onClick={() => setOpen(e.id)}>
                    <span className="mono sub" style={{ width: 64, flex: "none", whiteSpace: "nowrap" }}>
                      {clock(e.created_at)}
                    </span>
                    <AgentAvatar id={identityOf(agents, activityActor(e))} size={20} />
                    <span className="wrap" style={{ flex: 1, fontSize: 13 }}>
                      {titleOf(e)}
                      {noteOf(e) ? <span className="sub" style={{ display: "block" }}>{noteOf(e)}</span> : null}
                    </span>
                    <Logo system={e.integration} />
                    <span className={`pill ${st.cls}`}>{st.label}</span>
                  </button>
                )
              })}
            </section>
          ))}
        </div>
      </section>
      {dr ? (
        <aside className="fade" role="dialog" aria-label="Activity details" style={{ width: 312, flex: "none", borderLeft: "1px solid var(--bd)", display: "flex", flexDirection: "column", background: "var(--s1)", minHeight: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "12px 12px 12px 16px", borderBottom: "1px solid var(--bs)" }}>
            <span className={`pill ${activityStatus(dr).cls}`}>
              <span className="dot" />
              {activityStatus(dr).label}
            </span>
            <span style={{ flex: 1 }} />
            <button className="ib" aria-label="Close details" onClick={() => setOpen(null)}>
              <Icon name="x" />
            </button>
          </div>
          <div className="scroll" style={{ flex: 1, padding: "16px", display: "flex", flexDirection: "column", gap: 16 }}>
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              <span className="wrap" style={{ fontSize: 16, fontWeight: 600 }}>{titleOf(dr)}</span>
              {noteOf(dr) ? <span style={{ fontSize: 13, color: "var(--t2)" }}>{noteOf(dr)}</span> : null}
              <span className="sub">
                {dayLabel(dr.created_at)} {clock(dr.created_at)}
              </span>
            </div>
            <div style={{ display: "flex", flexDirection: "column" }}>
              <div className="kv" style={{ gridTemplateColumns: "80px 1fr", borderTop: 0, padding: "6px 0" }}>
                <span>Who</span>
                <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <AgentAvatar id={identityOf(agents, activityActor(dr))} size={18} />
                  {activityActor(dr)}
                </span>
              </div>
              {systemsOf(dr).length ? (
                <div className="kv" style={{ gridTemplateColumns: "80px 1fr", padding: "6px 0" }}>
                  <span>Systems</span>
                  <span style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                    {systemsOf(dr).map((s) => (
                      <span key={s} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <Logo system={s} />
                        {systemName(s)}
                      </span>
                    ))}
                  </span>
                </div>
              ) : null}
              {approvalLine(dr) ? (
                <div className="kv" style={{ gridTemplateColumns: "80px 1fr", padding: "6px 0" }}>
                  <span>Approval</span>
                  <span>{approvalLine(dr)}</span>
                </div>
              ) : null}
            </div>
            {resultLines(dr).length ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <span style={{ fontSize: 13, fontWeight: 600 }}>Result</span>
                <div className="card" style={{ padding: "10px 12px", display: "flex", flexDirection: "column", gap: 6, boxShadow: "none" }}>
                  {resultLines(dr).map((l, i) => (
                    <span key={i} style={{ display: "flex", gap: 8, fontSize: 13 }}>
                      {/* A tick only beside work that finished: a waiting, partial or unproven result has none. */}
                      {activityStatus(dr).cls === "st-fail" || activityStatus(dr).cls === "st-done" ? (
                        <Icon name={activityStatus(dr).cls === "st-fail" ? "alert" : "check"} size={13} style={{ color: activityStatus(dr).cls === "st-fail" ? "var(--dg)" : "var(--ok)", marginTop: 3, flex: "none" }} />
                      ) : null}
                      <span className="wrap">{l}</span>
                    </span>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, padding: "12px 16px", borderTop: "1px solid var(--bs)" }}>
            <button className="btn btn-sm" style={{ flex: 1 }} onClick={() => web("/trust-safety?tab=audit")}>
              Audit log ↗
            </button>
            <button className="btn btn-sm" style={{ flex: 1 }} onClick={() => web(dr.url || "/activity")}>
              Open on web ↗
            </button>
          </div>
        </aside>
      ) : null}
    </div>
  )
}
