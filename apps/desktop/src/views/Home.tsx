import { useState } from "react"
import { ART } from "../art"
import { useStore } from "../store"
import { AgentAvatar, ErrorLine, Icon, Logo, MOD, Section } from "../ui"
import { askedFor, rowMeta, waitingLine } from "../lib/decision"
import { clock, dayLabel, greeting, percentDone, progressLine } from "../lib/model"
import { identityOf, type AgentIdentity } from "../lib/identity"
import { AgentChip, ModeSwitch } from "../components/Composer"

export const STARTERS = [
  "What changed since yesterday?",
  "What needs approval?",
  "What's blocked right now?",
  "Summarize this week's results",
]

type Need = { who: AgentIdentity; title: string; meta: string; system: string; action: string; run: () => void }

/** One thing to look at: what it is, who asked, and the button that opens it. Nothing here is cut off. */
function NeedRow({ who, title, meta, system, action, run }: Need) {
  return (
    <div className="rw">
      <AgentAvatar id={who} />
      <div className="wrap" style={{ flex: 1, display: "flex", flexDirection: "column" }}>
        <span style={{ fontSize: 14, fontWeight: 500 }}>{title}</span>
        <span className="sub">{meta}</span>
      </div>
      <Logo system={system} />
      <button className="btn btn-sm" aria-label={`${action.replace(" ↗", "")}: ${title}`} onClick={run}>
        {action}
      </button>
    </div>
  )
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: "ok" | "wait" }) {
  return (
    <div className={`tile ${tone ?? ""}`}>
      <b>{value}</b>
      <span>{label}</span>
    </div>
  )
}

export function Home() {
  const { me, agents, approvals, assignments, totals, go, web, setOverlay } = useStore()
  const [draft, setDraft] = useState("")

  const jobs = assignments.data
  const running = jobs.filter((a) => a.status === "running")
  const inProgress = jobs.filter((a) => a.status === "running" || a.status === "waiting").slice(0, 4)
  const blocked = jobs.filter((a) => a.status === "failed" || a.status === "unconfirmed").slice(0, 2)
  const results = jobs.filter((a) => a.status === "done").slice(0, 3)

  // Longest wait first, as in Approvals.
  const oldest = [...approvals.data].sort((a, b) => new Date(a.requestedAt || 0).getTime() - new Date(b.requestedAt || 0).getTime())
  const waiting = oldest.slice(0, 4).map((a) => ({
    key: a.id,
    who: identityOf(agents, a.requestedBy),
    title: askedFor(a),
    meta: rowMeta(a),
    system: a.context.integration || a.steps.find((s) => s.access === "write")?.app || "",
    action: "Review",
    run: () => go({ view: "appr", select: a.id }),
  }))
  const attention = blocked.map((a) => ({
    key: a.id,
    who: identityOf(agents, a.agent, a.agentId),
    title: a.title,
    meta: [a.agent, a.outcome].filter(Boolean).join(" · "),
    system: a.steps.find((s) => s.state === "failed")?.system || "",
    action: "Open on web ↗",
    run: () => web(`/assignments/${encodeURIComponent(a.id)}`),
  }))
  const nWaiting = approvals.data.length

  const ask = (text: string) => {
    const t = text.trim()
    if (!t) return
    setDraft("")
    go({ view: "ask", ask: t, select: null })
  }

  const num = (v: number | null) => (v == null ? "–" : String(v))

  return (
    <div className="scroll fade" style={{ flex: 1 }}>
      <div style={{ padding: "20px 24px 24px", display: "flex", flexDirection: "column", gap: 16 }}>
        <section className="card hero" aria-labelledby="home-h">
          <span className="hero-art">
            <img src={ART.hero} alt="" draggable={false} />
          </span>
          <div className="hero-main">
            <span className="eyebrow">Home</span>
            <h1 id="home-h">{greeting(me?.name)}</h1>
            <span className="hero-line">{approvals.at ? waitingLine(nWaiting) : approvals.error ? "Approvals couldn't be loaded." : "Loading…"}</span>
            <div className="hstats">
              <Stat label="Hours saved this week" value={num(totals.data.hoursSaved)} tone={totals.data.hoursSaved ? "ok" : undefined} />
              <Stat label="Tasks completed this week" value={num(totals.data.completed)} tone={totals.data.completed ? "ok" : undefined} />
              <Stat label="Running now" value={assignments.at ? String(running.length) : "–"} />
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 14 }}>
              <button className="btn btn-k btn-lg" onClick={() => go("appr")}>
                {nWaiting ? "Review approvals" : "All approvals"}
              </button>
              <button className="cmd" aria-label="Search or jump to" onClick={() => setOverlay("cmd")}>
                <Icon name="search" />
                <span className="cmdl" style={{ flex: 1, textAlign: "left" }}>Search or jump to</span>
                <span className="kbd">{MOD} K</span>
              </button>
            </div>
          </div>
        </section>
        {approvals.error && !approvals.at ? <ErrorLine message={approvals.error} /> : null}
        <div className="hcols" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.55fr) minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
            <Section
              title="Waiting for a decision"
              count={nWaiting}
              action={
                <button className="mlink" onClick={() => go("appr")}>
                  All approvals
                </button>
              }
            >
              {waiting.length === 0 ? (
                <div className="rw sub">{approvals.at ? "Nothing is waiting. New requests show here." : approvals.error ? "Approvals couldn't be loaded." : "Loading…"}</div>
              ) : (
                waiting.map(({ key, ...w }) => <NeedRow key={key} {...w} />)
              )}
            </Section>
            {attention.length ? <Section title="Needs attention">{attention.map(({ key, ...w }) => <NeedRow key={key} {...w} />)}</Section> : null}
            <Section
              title="In progress"
              action={
                <button className="mlink" onClick={() => go("assign")}>
                  All assignments
                </button>
              }
            >
              {inProgress.length === 0 ? (
                <div className="rw sub">{assignments.at ? "Nothing is running right now." : "Loading…"}</div>
              ) : (
                inProgress.map((a) => (
                  <button key={a.id} className="rw rwb" onClick={() => go({ view: "assign", select: a.id })}>
                    <AgentAvatar id={identityOf(agents, a.agent, a.agentId)} />
                    <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 6 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <span className="wrap" style={{ fontSize: 14, fontWeight: 500, flex: 1 }}>
                          {a.title}
                        </span>
                        <span className="sub" style={{ maxWidth: "45%", textAlign: "right" }}>{progressLine(a)}</span>
                      </div>
                      {percentDone(a) != null ? (
                        <div className="bar">
                          <i style={{ width: `${percentDone(a)}%` }} />
                        </div>
                      ) : null}
                    </div>
                  </button>
                ))
              )}
            </Section>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
            <section className="card" style={{ padding: 12, display: "flex", flexDirection: "column", gap: 10 }}>
              <h2 style={{ margin: 0, fontSize: 14, fontWeight: 600, padding: "0 2px" }}>Ask anything</h2>
              <div className="composer">
                <label htmlFor="home-ask" className="sr">
                  Ask anything
                </label>
                <textarea
                  id="home-ask"
                  className="ta"
                  rows={2}
                  placeholder="What changed in my pipeline since Monday?"
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault()
                      ask(draft)
                    }
                  }}
                />
                {/* At the window's minimum width this column is narrower than chip + mode + send: the
                    controls wrap under the chip instead of pushing Ask past the edge. */}
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6 }}>
                  <AgentChip />
                  <span style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 6 }}>
                    <ModeSwitch onVoice={() => go("voice")} />
                    <button className="ib send" aria-label="Ask" disabled={!draft.trim()} onClick={() => ask(draft)}>
                      <Icon name="up" size={15} strokeWidth={2} />
                    </button>
                  </span>
                </div>
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {STARTERS.slice(0, 2).map((t) => (
                  <button key={t} className="btn btn-sm" style={{ borderRadius: 14 }} onClick={() => ask(t)}>
                    {t}
                  </button>
                ))}
              </div>
            </section>
            <Section
              title="Recent results"
              action={
                <button className="mlink" onClick={() => web("/assignments")}>
                  Results on web ↗
                </button>
              }
            >
              {results.length === 0 ? (
                <div className="rw sub">{assignments.at ? "Finished assignments show here." : "Loading…"}</div>
              ) : (
                results.map((r) => (
                  <div key={r.id} className="rw" style={{ alignItems: "flex-start" }}>
                    <Icon name="checkc" style={{ color: "var(--ok)", marginTop: 2 }} />
                    <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column" }}>
                      <span className="wrap" style={{ fontSize: 13, fontWeight: 500 }}>
                        {r.outcome && r.outcome !== "Finished." ? r.outcome : r.title}
                      </span>
                      <span className="sub wrap">
                        {[r.agent, r.outcome && r.outcome !== "Finished." ? r.title : null, dayLabel(r.finishedAt || r.createdAt) === "Today" ? clock(r.finishedAt || r.createdAt) : dayLabel(r.finishedAt || r.createdAt)]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </div>
                    <button className="link" onClick={() => web(`/assignments/${encodeURIComponent(r.id)}`)}>
                      Open ↗
                    </button>
                  </div>
                ))
              )}
            </Section>
          </div>
        </div>
      </div>
    </div>
  )
}
