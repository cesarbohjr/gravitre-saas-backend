import { useCallback, useEffect, useMemo, useState } from "react"
import { ART } from "../art"
import { approveOffered, cannotApproveNote, exactRequest, isWorkflowGate, lockNote, policyLine, titleCase, whatWillHappen, whoDecides, type Approval, type DetailRow } from "@web/components/approvals/decision-queue/model"
import { useStore } from "../store"
import { AgentAvatar, Empty, ErrorLine, Logo } from "../ui"
import { askedFor, askedLine, dueLine, rowMeta } from "../lib/decision"
import { age, systemName } from "../lib/model"
import { identityOf } from "../lib/identity"
import { approvalFailure, approvalOutcomeUnknown } from "../lib/receipt"
import { missingApproval } from "../lib/open-links"

type Priority = "all" | "high" | "medium" | "low"

/** Rows that describe the request rather than a value it writes. */
const META_TERMS = new Set(["Action", "App", "Workflow", "Environment", "Approvals needed", "Proposed on", "Impact", "Run"])

/** The roles that may decide, and whether that includes the person here: only when Core said so for this request. */
function approvers(a: Approval): string {
  const roles = a.policy?.approverRoles
  const who = roles && roles.length ? roles.map((r, i) => (i ? `${r.replace(/_/g, " ").toLowerCase()}s` : `${titleCase(r)}s`)).join(roles.length === 2 ? " and " : ", ") : a.policy?.source === "extension_confirm" ? "The person who proposed it, or admins" : "Admins"
  return a.viewerCanApprove === true ? `${who} (including you)` : who
}

function oldestFirst(a: Approval, b: Approval) {
  return new Date(a.requestedAt || 0).getTime() - new Date(b.requestedAt || 0).getTime()
}

export function Approvals() {
  const { approvals, history, holding, nav, api, toast, refresh, go, web, agents, approveWithUndo, canApprove, decisionUnconfirmed, me } = useStore()
  const [priority, setPriority] = useState<Priority>("all")
  const [selected, setSelected] = useState<string | null>(nav.select ?? null)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [convTitle, setConvTitle] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!nav.select) return
    setSelected(nav.select)
    // A link or notification target must not be hidden by a priority filter.
    setPriority("all")
    // A rejection being written was for the approval that was open, not the one the link points at.
    setRejecting(false)
    setReason("")
  }, [nav.select])

  const all = useMemo(() => [...approvals.data].sort(oldestFirst), [approvals.data])
  const rows = all.filter((a) => priority === "all" || a.priority === priority)
  // The approval a link or notification pointed at, when it is no longer waiting. Never replaced
  // by another approval: the person would be deciding something they didn't open.
  const asked = nav.select && selected === nav.select && approvals.at ? missingApproval(nav.select, all, holding, history.data) : null
  const sel = asked ? null : rows.find((a) => a.id === selected) || rows[0] || null

  // The conversation an approval came from, by title.
  const convId = sel?.context.conversationId || null
  useEffect(() => {
    if (!convId || convTitle[convId]) return
    api
      .conversations()
      .then((list) => setConvTitle((m) => ({ ...m, ...Object.fromEntries(list.map((c) => [c.id, c.title])) })))
      .catch(() => {})
  }, [api, convId, convTitle])

  const move = useCallback(
    (by: number) => {
      if (!rows.length) return
      const i = Math.max(0, rows.findIndex((a) => a.id === sel?.id))
      const next = rows[Math.min(rows.length - 1, Math.max(0, i + by))]
      setSelected(next.id)
      setRejecting(false)
    },
    [rows, sel?.id],
  )

  const approve = useCallback(
    (a: Approval) => {
      if (!canApprove || !approveOffered(a)) return
      move(1)
      if (rows.length === 1 || rows[rows.length - 1].id === a.id) move(-1)
      approveWithUndo(a)
    },
    [approveWithUndo, canApprove, move, rows],
  )

  const reject = useCallback(
    async (a: Approval) => {
      if (busy) return
      if (typeof navigator !== "undefined" && navigator.onLine === false) {
        toast(`You're offline, so the rejection for ${askedFor(a)} wasn't sent. It's still waiting.`, "error")
        return
      }
      setBusy(true)
      try {
        await api.reject(a.id, reason.trim())
        toast(`Rejected: ${askedFor(a)}`)
        setRejecting(false)
        setReason("")
        move(1)
        await refresh("approvals")
      } catch (err) {
        if (approvalOutcomeUnknown(err)) decisionUnconfirmed(a)
        const receipt = approvalFailure(err, "That rejection didn't go through")
        toast(receipt.text, receipt.tone)
        await refresh("approvals")
      } finally {
        setBusy(false)
      }
    },
    [api, busy, decisionUnconfirmed, move, reason, refresh, toast],
  )

  // J and K move, A approves, R rejects, E expands the change table: like the web queue.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null
      if (rejecting || e.metaKey || e.ctrlKey || e.altKey) return
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return
      const k = e.key.toLowerCase()
      if (k === "j") move(1)
      else if (k === "k") move(-1)
      else if (k === "e") setExpanded((x) => !x)
      else if (!sel) return
      else if (k === "a") approve(sel)
      else if (k === "r" && canApprove) setRejecting(true)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [approve, canApprove, move, rejecting, sel])

  const detail: DetailRow[] = sel ? whatWillHappen(sel) : []
  const fields = detail.filter((r) => !META_TERMS.has(r.term))
  // Kept only when it tells the approver something: the run has its own button, and production is the normal place.
  const meta = detail.filter((r) => META_TERMS.has(r.term) && r.term !== "Run" && !(r.term === "Approvals needed" && r.value === "1"))
  const heading = sel ? askedFor(sel) : ""
  const exact = sel ? exactRequest(sel) : null
  const due = sel ? dueLine(sel) : null
  const run = sel ? isWorkflowGate(sel) : false
  const app = sel ? sel.context.integration || sel.steps.find((s) => s.access === "write")?.app || null : null
  const offered = sel ? approveOffered(sel) : false
  const who = sel ? identityOf(agents, sel.requestedBy) : null
  const shownFields = expanded ? fields : fields.slice(0, 6)
  const convName = convId ? convTitle[convId] || "Open the conversation" : null

  return (
    <div className="body fade" style={{ minHeight: 0 }}>
      <section className="lpane" aria-label="Waiting for approval" style={{ width: 296 }}>
        <div className="lhead">
          <h1>Approvals</h1>
          <span className="sub">Oldest first</span>
        </div>
        <div style={{ padding: "0 12px 8px" }}>
          <div className="seg" role="tablist" aria-label="Priority">
            {(["all", "high", "medium", "low"] as Priority[]).map((p) => (
              <button key={p} className={priority === p ? "on" : ""} role="tab" aria-selected={priority === p} onClick={() => setPriority(p)}>
                {p === "all" ? `All ${all.length || ""}`.trim() : titleCase(p)}
              </button>
            ))}
          </div>
        </div>
        <div className="scroll" style={{ flex: 1, padding: "0 8px 8px", display: "flex", flexDirection: "column", gap: 2 }}>
          {approvals.error && !approvals.at ? <ErrorLine message={approvals.error} onRetry={() => void refresh("approvals")} /> : null}
          {rows.length === 0 ? <div className="sub" style={{ padding: 12 }}>{approvals.at ? (all.length ? "Nothing at this priority." : "Nothing is waiting.") : "Loading…"}</div> : null}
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
              <AgentAvatar id={identityOf(agents, a.requestedBy)} size={26} />
              <span style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 1 }}>
                <span style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
                  <span className="wrap" style={{ fontSize: 13, fontWeight: 600, flex: 1 }}>
                    {askedFor(a)}
                  </span>
                  <span className="sub" style={{ whiteSpace: "nowrap" }}>{age(a.requestedAt)}</span>
                </span>
                <span className="sub wrap">{rowMeta(a)}</span>
              </span>
              <Logo system={a.context.integration || a.steps.find((s) => s.access === "write")?.app || null} />
            </button>
          ))}
        </div>
        <div style={{ display: "flex", gap: 6, alignItems: "center", padding: "10px 14px", borderTop: "1px solid var(--bs)" }} className="sub">
          <span className="kbd">J</span>
          <span className="kbd">K</span> move <span style={{ width: 6 }} />
          <span className="kbd">E</span> show all changes
        </div>
      </section>
      {sel && who ? (
        <section className="dpane" aria-label="Approval detail">
          <div className="scroll fade" key={sel.id} style={{ flex: 1 }}>
            <div className="dhead">
              <span className="eyebrow">Approval</span>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className={`pill ${due?.late ? "st-fail" : "st-wait"}`}>
                  <span className="dot" />
                  {due?.text ?? "Waiting for a decision"}
                </span>
                {canApprove ? <span className="sub">{whoDecides(sel)}</span> : null}
                <span style={{ flex: 1 }} />
                <button className="mlink" onClick={() => web(`/trust-safety?tab=approvals&id=${encodeURIComponent(sel.id)}`)}>
                  Open on web ↗
                </button>
              </div>
              <h2>{heading}</h2>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13, color: "var(--t2)" }}>
                <AgentAvatar id={who} size={18} />
                <span>{askedLine(sel)}</span>
              </span>
              {/* What the person wrote with it. Core's own "Workflow execution approval" says nothing. */}
              {sel.description && sel.description !== heading && !/^workflow execution approval$/i.test(sel.description) ? <span style={{ fontSize: 13, color: "var(--t2)" }}>{sel.description}</span> : null}
            </div>
            <div style={{ padding: "16px 24px 24px", display: "flex", flexDirection: "column", gap: 14 }}>
              <div className="card" style={{ overflow: "hidden" }}>
                <div className="sech">
                  {app ? <Logo system={app} style={{ width: 28, height: 28, fontSize: 10 }} /> : null}
                  <div className="wrap" style={{ flex: 1, display: "flex", flexDirection: "column" }}>
                    <h3 style={{ fontSize: 14, color: "var(--t1)" }}>What will happen</h3>
                    <span className="sub">
                      {[app ? systemName(app) : null, run ? (sel.steps.length ? `${sel.steps.length} ${sel.steps.length === 1 ? "step" : "steps"}` : null) : meta.find((m) => m.term === "Action")?.value].filter(Boolean).join(" · ") || "The details weren't reported"}
                    </span>
                  </div>
                  {sel.context.runId ? (
                    <button className="link" onClick={() => web(`/runs/${encodeURIComponent(sel.context.runId!)}`)}>
                      Open the run ↗
                    </button>
                  ) : null}
                </div>
                {/* A run's one change is already the heading; only what the heading leaves out is listed. */}
                {fields.length && !(fields.length === 1 && fields[0].value === heading) ? (
                  <table className="difft">
                    <thead>
                      <tr>
                        <th style={{ width: "36%" }}>{run ? "Kind" : "Field"}</th>
                        <th>{run ? "Change" : "After approval"}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {shownFields.map((r, i) => (
                        <tr key={i}>
                          <td>{r.term}</td>
                          <td>
                            <span className={`newp ${r.mono ? "mono" : ""}`}>{r.value}</span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : null}
                {fields.length > shownFields.length ? (
                  <button className="link" style={{ padding: "8px 14px", borderTop: "1px solid var(--bs)", width: "100%", textAlign: "left" }} onClick={() => setExpanded(true)}>
                    Show {fields.length - shownFields.length} more
                  </button>
                ) : null}
                {sel.steps.length ? (
                  <div style={{ borderTop: "1px solid var(--bs)", padding: "8px 14px", display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
                    {sel.steps.map((s, i) => (
                      <span key={i} style={{ display: "flex", gap: 8, alignItems: "center" }}>
                        <span className="sub mono">{i + 1}</span>
                        <span style={{ flex: 1 }}>{s.text}</span>
                        {s.app ? <Logo system={s.app} /> : null}
                        {s.access === "write" ? <span className="pill st-wait" style={{ height: 18, fontSize: 11 }}>Makes a change</span> : null}
                      </span>
                    ))}
                  </div>
                ) : null}
                {exact ? (
                  <details className="exact">
                    <summary>Exact values</summary>
                    <pre tabIndex={0} aria-label="Exact values">{exact.split("\n").map((line, i) => <span key={i}>{line}</span>)}</pre>
                  </details>
                ) : null}
              </div>
              <div className="card" style={{ overflow: "hidden" }}>
                <div className="sech">
                  <h2>Why this needs approval</h2>
                </div>
                <div className="kv">
                  <span>Rule</span>
                  <span>{policyLine(sel)}</span>
                </div>
                <div className="kv">
                  <span>Who can approve</span>
                  <span>{approvers(sel)}</span>
                </div>
                {sel.context.riskLevel ? (
                  <div className="kv">
                    <span>Risk</span>
                    <span>{titleCase(sel.context.riskLevel)}</span>
                  </div>
                ) : null}
                {meta
                  .filter((m) => m.term !== "Action")
                  .map((m) => (
                    <div key={m.term} className="kv">
                      <span>{m.term}</span>
                      {m.href ? (
                        <button className="link" style={{ justifySelf: "start", fontSize: 13 }} onClick={() => web(m.href!)}>
                          {m.value} ↗
                        </button>
                      ) : (
                        <span>{m.value}</span>
                      )}
                    </div>
                  ))}
                {convId ? (
                  <div className="kv">
                    <span>Conversation</span>
                    <button className="link" style={{ justifySelf: "start", fontSize: 13 }} onClick={() => go({ view: "ask", select: convId })}>
                      {convName}
                    </button>
                  </div>
                ) : null}
              </div>
              {rejecting ? (
                <div className="card fade" style={{ padding: "12px 14px", display: "flex", flexDirection: "column", gap: 8 }}>
                  <label htmlFor="rej" style={{ fontSize: 13, fontWeight: 600 }}>
                    Why are you rejecting this?
                  </label>
                  <textarea
                    id="rej"
                    rows={2}
                    autoFocus
                    className="field"
                    placeholder={`${sel.requestedBy} sees your reason`}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") setRejecting(false)
                      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void reject(sel)
                    }}
                    style={{ height: "auto", padding: "8px 10px", resize: "none" }}
                  />
                  <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                    <button className="btn btn-q btn-lg" onClick={() => setRejecting(false)}>
                      Cancel
                    </button>
                    <button className="btn btn-dp btn-lg" disabled={busy} onClick={() => void reject(sel)}>
                      Reject
                    </button>
                  </div>
                </div>
              ) : null}
            </div>
          </div>
          <div className="dfoot">
            <span className="sub" style={{ flex: 1 }}>
              {!canApprove ? "Your role can't approve changes in this workspace. An admin can." : offered ? lockNote(sel) : cannotApproveNote(sel, me?.userId ?? null)}
            </span>
            <button className="btn btn-d btn-lg" disabled={busy || !canApprove} onClick={() => setRejecting(true)}>
              Reject <span className="kbd">R</span>
            </button>
            {offered ? (
              <button className="btn btn-p btn-lg" disabled={busy || !canApprove} onClick={() => approve(sel)}>
                Approve <span className="kbd">A</span>
              </button>
            ) : null}
          </div>
        </section>
      ) : asked ? (
        <section className="dpane" aria-label="Approval detail">
          <div role="status" style={{ padding: 32, display: "flex", flexDirection: "column", gap: 10, maxWidth: 520 }}>
            <h2 style={{ margin: 0 }}>
              {asked.kind === "holding" ? "You just approved this" : asked.kind === "decided" ? `This approval was already ${asked.status}` : "This approval isn’t waiting any more"}
            </h2>
            <p className="sub" style={{ margin: 0, fontSize: 14 }}>
              {asked.kind === "holding"
                ? "It runs when the undo window closes. Use Undo in the message at the bottom to stop it."
                : asked.kind === "decided"
                  ? "Nothing was decided from this link. See the decision on the web."
                  : "It may have been decided by someone else, withdrawn or expired. Nothing was decided from this link."}
            </p>
            <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
              {all.length ? (
                <button className="btn btn-sm" onClick={() => setSelected(all[0].id)}>
                  Review what&rsquo;s waiting ({all.length})
                </button>
              ) : null}
              <button className="mlink" onClick={() => web(`/trust-safety?tab=approvals&id=${encodeURIComponent(nav.select || "")}`)}>
                Open on web ↗
              </button>
            </div>
          </div>
        </section>
      ) : (
        <section className="dpane">
          {approvals.at ? <Empty art={ART.checklist} title="All clear" body="Nothing is waiting for a decision. New requests show here." /> : null}
        </section>
      )}
    </div>
  )
}
