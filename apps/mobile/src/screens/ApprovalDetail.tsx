import { useEffect, useRef, useState } from "react"
import type { Approval } from "@web/components/approvals/decision-queue/model"
import { approvalDetail, REJECT_REASON_MAX } from "../lib/approval-detail"
import { HELD, type Decision } from "../lib/decide"
import { currentPlatform } from "../lib/platform"
import { Icon } from "../ui/icons"
import { appBadge, waitingFor } from "./Approvals"

type Props = {
  approval: Approval
  environment: string
  held: boolean
  online: boolean
  busy: boolean
  onBack: () => void
  onDecide: (decision: Decision, comment: string) => void
  openWeb: (path: string) => void
}

/**
 * One request before a decision, drawn to the founder's native design: a pushed page with the
 * decision bar at the bottom, and the reject reason in a sheet (iOS glass sheet, Material bottom
 * sheet). Everything shown comes from Core's approval; nothing is invented to fill the layout.
 */
export function ApprovalDetail({ approval, environment, held, online, busy, onBack, onDecide, openWeb }: Props) {
  const d = approvalDetail(approval, environment)
  const android = currentPlatform() === "android"
  const badge = appBadge(approval)
  const wait = waitingFor(approval)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState("")
  const heading = useRef<HTMLHeadingElement>(null)
  const rejectButton = useRef<HTMLButtonElement>(null)
  const reasonBox = useRef<HTMLTextAreaElement>(null)
  const reopenFocus = useRef(false)
  useEffect(() => heading.current?.focus(), [])
  useEffect(() => {
    if (rejecting) reasonBox.current?.focus()
    else if (reopenFocus.current) rejectButton.current?.focus()
  }, [rejecting])

  const blocked = held || Boolean(d.environmentMismatch)
  const canDecide = online && !busy && !blocked
  const closeSheet = () => {
    reopenFocus.current = true
    setRejecting(false)
  }
  const nothingRuns = badge ? `Nothing changes in ${badge.name}.` : "Nothing runs."

  const reasonField = (label: string) => (
    <>
      <label htmlFor="reject-reason" className="field-label">{label}</label>
      <textarea
        id="reject-reason"
        ref={reasonBox}
        maxLength={REJECT_REASON_MAX}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        rows={3}
        aria-describedby="reject-help"
      />
    </>
  )
  const summary = (
    <div className="sheet-sum">
      {badge ? <span className="app" title={badge.name}>{badge.short}</span> : null}
      <div>
        <p className="sheet-sum-t">{d.heading}</p>
        <p className="sheet-sum-s">{approval.requestedBy ? `${approval.requestedBy} · ${d.kind}` : d.kind}</p>
      </div>
    </div>
  )
  const reject = <button className="btn danger" disabled={!canDecide} onClick={() => onDecide("reject", reason.trim())}>Reject</button>

  return (
    <section className="detail" aria-labelledby="approval-heading" onKeyDown={(e) => { if (rejecting && e.key === "Escape") closeSheet() }}>
      <div className="detail-page" inert={rejecting}>
        <div className="dnav">
          <button className="nav-btn" aria-label="Back to approvals" onClick={onBack}><Icon name="back" /></button>
          <button className="nav-btn" aria-label="Open on gravitre.app" onClick={() => openWeb(`/approvals?id=${encodeURIComponent(approval.id)}`)}>
            <Icon name="ext" size={22} />
          </button>
        </div>

        <p className="pill wait"><i aria-hidden="true" />{wait ? `${d.waiting} · ${wait}` : d.waiting}</p>
        <h2 id="approval-heading" className="d-title" ref={heading} tabIndex={-1}>{d.heading}</h2>
        <p className="d-by">
          {approval.requestedBy ? <span className="av sm" aria-hidden="true">{approval.requestedBy.trim().charAt(0).toUpperCase()}</span> : null}
          <span>{approval.requestedBy ? `${approval.requestedBy} · ${d.kind}` : d.kind}</span>
        </p>
        {d.sla ? <p className={`note ${d.sla.breached ? "error" : ""}`}>{d.sla.text}</p> : null}
        {d.environmentMismatch ? <p role="status" className="note error">{d.environmentMismatch}</p> : null}

        <div className="d-card">
          <h3 className="sec-h d-card-h">
            {android && badge ? <span className="app" aria-hidden="true">{badge.short}</span> : null}
            What will happen
          </h3>
          <dl className="d-rows">
            {d.rows.map((row) => (
              <div key={`${row.term}:${row.value}`} className="d-row">
                <dt>{row.term}</dt>
                <dd className={row.mono ? "mono" : undefined}>
                  {row.href ? <button className="link" onClick={() => openWeb(row.href!)}>{row.value}</button> : row.value}
                </dd>
              </div>
            ))}
          </dl>
        </div>

        {d.policy || d.risk ? (
          <div className="d-card">
            <h3 className="sec-h d-card-h">{android ? "Why this needs approval" : "Why it's waiting"}</h3>
            <dl className="d-rows kv">
              {d.policy ? (
                <div className="d-row">
                  <dt>Policy</dt>
                  <dd><strong>{d.policy.title}</strong> {d.policy.body}</dd>
                </div>
              ) : null}
              {d.risk ? <div className="d-row"><dt>Risk</dt><dd>{d.risk}</dd></div> : null}
            </dl>
          </div>
        ) : null}

        {/* The sheet takes the bar's place while it is open, so there is one Reject at a time. */}
        {rejecting && !held ? null : (
        <div className="dbar">
          <p className="foot">{d.lock}</p>
          {held ? (
            <p className="note" role="status">{HELD}</p>
          ) : (
            <div className="row">
              <button ref={rejectButton} className="btn ghost-danger" disabled={!canDecide} onClick={() => setRejecting(true)}>Reject</button>
              <button className="btn primary wide" disabled={!canDecide} onClick={() => onDecide("approve", "")}>Approve</button>
            </div>
          )}
        </div>
        )}
      </div>

      {rejecting && !held ? (
        <>
          <div className="scrim" aria-hidden="true" onClick={closeSheet} />
          <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="reject-heading">
            <div className="grab" aria-hidden="true" />
            {android ? (
              <>
                <h2 id="reject-heading" className="sheet-title">Reject this change?</h2>
                <p className="sheet-body">{nothingRuns} The requester sees your reason.</p>
                {summary}
                <div className="tf">{reasonField("Reason (optional)")}</div>
                <p id="reject-help" className="helper">Shared with the requester and kept with the decision · {reason.length} of {REJECT_REASON_MAX} characters</p>
                <div className="sheet-actions">
                  <button className="btn text" disabled={busy} onClick={closeSheet}>Cancel</button>
                  {reject}
                </div>
              </>
            ) : (
              <>
                <div className="sheet-head">
                  <button className="nav-btn" aria-label="Cancel" disabled={busy} onClick={closeSheet}><Icon name="x" size={22} /></button>
                  <h2 id="reject-heading" className="sheet-title">Reject change</h2>
                  {reject}
                </div>
                {summary}
                <div className="tf">{reasonField("Why are you rejecting this?")}</div>
                <p id="reject-help" className="foot">
                  Optional. The requester sees your reason, and it's kept with the decision. {nothingRuns} {reason.length} of {REJECT_REASON_MAX} characters.
                </p>
              </>
            )}
          </div>
        </>
      ) : null}
    </section>
  )
}
