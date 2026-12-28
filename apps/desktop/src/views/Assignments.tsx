import { useEffect, useState } from "react"
import { ART } from "../art"
import { useStore } from "../store"
import { AgentAvatar, Empty, ErrorLine, Icon, Logo, StatusPill, StepDot } from "../ui"
import { clock, dayLabel, progressLine, type Assignment, type Status } from "../lib/model"
import { identityOf } from "../lib/identity"
import { approvalFailure, approvalOutcomeUnknown, errorText } from "../lib/receipt"

type Filter = "all" | "running" | "waiting" | "done" | "failed"

const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "running", label: "Running" },
  { key: "waiting", label: "Waiting" },
  { key: "done", label: "Done" },
  { key: "failed", label: "Failed" },
]

function matches(a: Assignment, f: Filter): boolean {
  if (f === "all") return true
  if (f === "running") return a.status === "running" || a.status === "queued" || a.status === "paused"
  return a.status === (f as Status)
}

function rowLine(a: Assignment): string {
  if (a.status === "done" || a.status === "failed" || a.status === "unconfirmed") return a.outcome || ""
  return progressLine(a)
}

function when(iso: string): string {
  const d = dayLabel(iso)
  return d === "Today" ? clock(iso) : d
}

export function Assignments() {
  const { assignments, nav, api, toast, refresh, web, agents, canApprove, jobDecisionUnconfirmed, jobUnconfirmed } = useStore()
  const [filter, setFilter] = useState<Filter>("all")
  const [selected, setSelected] = useState<string | null>(nav.select ?? null)
  const [busy, setBusy] = useState(false)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState("")

  useEffect(() => {
    if (nav.select) {
      setSelected(nav.select)
      setFilter("all")
    }
  }, [nav.select])

  const all = assignments.data
  const rows = all.filter((a) => matches(a, filter))
  const sel = rows.find((a) => a.id === selected) || rows[0] || null
  const doneN = sel ? sel.steps.filter((s) => s.state === "done").length : 0

  type Action = "pause" | "approve" | "reject"
  const NOT_SENT: Record<Action, string> = {
    pause: "pause request",
    approve: "approval",
    reject: "rejection",
  }

  /**
   * One attempt, never retried. Offline, nothing is sent. With no answer from Core (timeout,
   * lost connection, 5xx) the decision is kept as unconfirmed until Core's assignment list
   * settles it, and nothing here says it worked or failed.
   */
  const act = async (action: Action, target: { id: string; title: string }, fn: () => Promise<void>, ok: string) => {
    if (busy) return
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      toast(`You're offline, so the ${NOT_SENT[action]} for ${target.title} wasn't sent. Nothing changed.`, "error")
      return
    }
    setBusy(true)
    try {
      await fn()
      toast(ok)
      setRejecting(false)
      setReason("")
    } catch (err) {
      if (action === "pause") {
        toast(
          approvalOutcomeUnknown(err)
            ? `Gravitre couldn't confirm the pause for ${target.title}. Check this assignment before asking again.`
            : errorText(err, "That didn't work"),
          "error",
        )
      } else {
        if (approvalOutcomeUnknown(err)) jobDecisionUnconfirmed({ id: target.id, title: target.title })
        const receipt = approvalFailure(err, action === "approve" ? "That approval didn't go through" : "That rejection didn't go through")
        toast(receipt.text, receipt.tone)
      }
    } finally {
      // Core's list decides what the screen shows next, success or not.
      await refresh("assignments")
      setBusy(false)
    }
  }

  const k = sel ? (sel.status === "done" ? "done" : sel.status === "failed" ? "fail" : "pending") : "pending"
  const who = sel ? identityOf(agents, sel.agent, sel.agentId) : null

  return (
    <div className="body fade" style={{ minHeight: 0 }}>
      <section className="lpane" aria-label="Assignments" style={{ width: 296 }}>
        <div className="lhead">
          <h1>Assignments</h1>
          <button className="mlink" onClick={() => web("/assignments/new")}>
            New on web ↗
          </button>
        </div>
        <div style={{ padding: "0 12px 8px" }}>
          <div className="seg" role="tablist" aria-label="Status" style={{ flexWrap: "wrap" }}>
            {FILTERS.map((f) => {
              const n = all.filter((a) => matches(a, f.key)).length
              return (
                <button key={f.key} className={filter === f.key ? "on" : ""} role="tab" aria-selected={filter === f.key} onClick={() => setFilter(f.key)} style={{ padding: "0 7px" }}>
                  {f.label}
                  {n ? <span style={{ marginLeft: 4 }}>{n}</span> : null}
                </button>
              )
            })}
          </div>
        </div>
        <div className="scroll" style={{ flex: 1, padding: "0 8px 8px", display: "flex", flexDirection: "column", gap: 2 }}>
          {assignments.error && !assignments.at ? <ErrorLine message={assignments.error} onRetry={() => void refresh("assignments")} /> : null}
          {rows.length === 0 ? (
            <div className="sub" style={{ padding: 12 }}>
              {assignments.at ? (filter === "all" ? "No assignments yet. Give an agent some work on the web or in Ask." : "Nothing here right now.") : "Loading…"}
            </div>
          ) : null}
          {rows.map((a) => (
            <button
              key={a.id}
              className={`lr ${sel?.id === a.id ? "on" : ""}`}
              aria-current={sel?.id === a.id ? "true" : undefined}
              onClick={() => {
                setSelected(a.id)
                setRejecting(false)
              }}
            >
              <AgentAvatar id={identityOf(agents, a.agent, a.agentId)} size={26} />
              <span style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 4 }}>
                <span style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
                  <span className="wrap" style={{ fontSize: 13, fontWeight: 600, flex: 1 }}>
                    {a.title}
                  </span>
                  <span className="sub" style={{ whiteSpace: "nowrap" }}>{when(a.createdAt)}</span>
                </span>
                <span style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "4px 8px", minWidth: 0 }}>
                  <StatusPill status={a.status} />
                  <span className="sub wrap">{rowLine(a)}</span>
                </span>
              </span>
            </button>
          ))}
        </div>
      </section>
      {sel && who ? (
        <section className="dpane" aria-label="Assignment detail">
          <div className="scroll fade" key={sel.id} style={{ flex: 1 }}>
            <div className="dhead">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <StatusPill status={sel.status} />
                <span className="sub" style={{ flex: 1 }}>
                  Started {dayLabel(sel.createdAt) === "Today" ? clock(sel.createdAt) : `${dayLabel(sel.createdAt)} ${clock(sel.createdAt)}`}
                </span>
                {sel.status === "running" ? (
                  <button className="btn btn-sm" disabled={busy} onClick={() => void act("pause", sel, () => api.pauseJob(sel.id), "Pause requested")}>
                    <Icon name="pause" size={13} /> Pause
                  </button>
                ) : null}
                <button className="btn btn-sm" onClick={() => web(`/assignments/${encodeURIComponent(sel.id)}`)}>
                  Open on web ↗
                </button>
              </div>
              <h2>{sel.title}</h2>
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <span className="chip">
                  <AgentAvatar id={who} size={16} />
                  {sel.agent} · {who.dept.label}
                </span>
              </span>
            </div>
            <div style={{ padding: "16px 24px 24px", display: "flex", flexDirection: "column", gap: 16 }}>
              {/* "Agent task" is the stand-in when Core sent no readable objective: that is not one. */}
              {sel.objective !== "Agent task" && sel.objective !== sel.title ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>Goal</span>
                  <span className="wrap" style={{ fontSize: 14, lineHeight: 1.55, color: "var(--t2)" }}>{sel.objective}</span>
                </div>
              ) : null}
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div style={{ display: "flex" }}>
                  <span style={{ fontSize: 13, fontWeight: 600, flex: 1 }}>Steps</span>
                  <span className="sub">
                    {doneN} of {sel.steps.length} done
                  </span>
                </div>
                <div className="card" style={{ overflow: "hidden" }}>
                  {sel.steps.map((st, i) => (
                    <div key={i} style={{ borderTop: i ? "1px solid var(--bs)" : 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 12, minHeight: 50, padding: "6px 14px" }}>
                        <StepDot state={st.state} />
                        <span style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column" }}>
                          <span style={{ fontSize: 13, fontWeight: 500 }}>{st.title}</span>
                          <span className="sub">{st.detail}</span>
                        </span>
                        <Logo system={st.system} />
                      </div>
                      {st.state === "waiting" && sel.status === "waiting" ? (
                        <div style={{ margin: "0 14px 12px 48px", border: rejecting ? "1px solid var(--bd)" : 0, borderRadius: 10, overflow: "hidden" }}>
                          {rejecting ? (
                            <div className="fade" style={{ padding: "10px 12px", display: "flex", flexDirection: "column", gap: 8 }}>
                              <label htmlFor="arej" style={{ fontSize: 13, fontWeight: 600 }}>
                                Why are you rejecting this?
                              </label>
                              <textarea
                                id="arej"
                                rows={2}
                                autoFocus
                                className="field"
                                placeholder={`${sel.agent} sees your reason`}
                                value={reason}
                                onChange={(e) => setReason(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === "Escape") setRejecting(false)
                                }}
                                style={{ height: "auto", padding: "8px 10px", resize: "none" }}
                              />
                            </div>
                          ) : null}
                          <div style={{ padding: rejecting ? "8px 12px" : 0, display: "flex", gap: 8, alignItems: "center", borderTop: rejecting ? "1px solid var(--bs)" : 0 }}>
                            <span className="sub" style={{ flex: 1 }} role={jobUnconfirmed(sel.id) ? "status" : undefined}>
                              {!canApprove
                                ? "Your role can't approve changes. An admin can."
                                : jobUnconfirmed(sel.id)
                                  ? "Gravitre couldn't confirm your earlier decision. Check this assignment before deciding again."
                                  : ""}
                            </span>
                            {rejecting ? (
                              <>
                                <button className="btn btn-q btn-lg" onClick={() => setRejecting(false)}>
                                  Cancel
                                </button>
                                <button className="btn btn-dp btn-lg" disabled={busy} onClick={() => void act("reject", sel, () => api.rejectJob(sel.id, reason.trim()), `Rejected: ${sel.title}`)}>
                                  Reject
                                </button>
                              </>
                            ) : (
                              <>
                                <button className="btn btn-d btn-lg" disabled={!canApprove} onClick={() => setRejecting(true)}>
                                  Reject
                                </button>
                                <button className="btn btn-p btn-lg" disabled={busy || !canApprove} onClick={() => void act("approve", sel, () => api.approveJob(sel.id), `Approved: ${sel.title}`)}>
                                  Approve
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <span style={{ fontSize: 13, fontWeight: 600 }}>Result</span>
                <div
                  style={{
                    border: `1px ${k === "pending" ? "dashed" : "solid"} var(--bd)`,
                    borderRadius: 12,
                    padding: "12px 14px",
                    display: "flex",
                    alignItems: "flex-start",
                    gap: 10,
                    background: k === "done" ? "var(--brs)" : k === "fail" ? "var(--dgs)" : "transparent",
                  }}
                >
                  <Icon name={k === "done" ? "checkc" : k === "fail" ? "alert" : "clock"} style={{ color: k === "done" ? "var(--ok)" : k === "fail" ? "var(--dg)" : "var(--t3)", marginTop: 2 }} />
                  <span style={{ fontSize: 13, flex: 1, whiteSpace: "pre-wrap", color: "var(--t2)" }}>
                    {sel.outcome || "Not finished yet. The result shows here."}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </section>
      ) : (
        <section className="dpane">
          {assignments.at ? <Empty art={ART.workflows} title="Nothing selected" body="Pick an assignment to see its steps and result." /> : null}
        </section>
      )}
    </div>
  )
}
