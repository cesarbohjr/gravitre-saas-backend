import { useEffect, useRef, useState } from "react"
import { exactRequest, type Approval } from "@web/components/approvals/decision-queue/model"
import { approvalDetail, REJECT_REASON_MAX } from "../lib/approval-detail"
import { HELD, type Decision } from "../lib/decide"
import { currentPlatform } from "../lib/platform"
import { Icon } from "../ui/icons"
import { RejectSheet } from "../ui/RejectSheet"
import { appBadge } from "./Approvals"

type Props = {
  approval: Approval
  environment: string
  held: boolean
  online: boolean
  busy: boolean
  onBack: () => void
  onDecide: (decision: Decision, comment: string) => void
  openWeb: (path: string) => void
  viewerId?: string | null
}

/**
 * One request before a decision, drawn to the founder's native design: a pushed page with the
 * decision bar at the bottom, and the reject reason in a sheet (iOS glass sheet, Material bottom
 * sheet). Everything shown comes from Core's approval; nothing is invented to fill the layout.
 */
export function ApprovalDetail({ approval, environment, held, online, busy, onBack, onDecide, openWeb, viewerId = null }: Props) {
  const d = approvalDetail(approval, environment, Date.now(), viewerId)
  const android = currentPlatform() === "android"
  const badge = appBadge(approval)
  const exact = exactRequest(approval)
  const [rejecting, setRejecting] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const rejectButton = useRef<HTMLButtonElement>(null)
  const reopenFocus = useRef(false)
  useEffect(() => heading.current?.focus(), [])
  useEffect(() => {
    if (!rejecting && reopenFocus.current) rejectButton.current?.focus()
  }, [rejecting])

  const blocked = held || Boolean(d.environmentMismatch)
  const canDecide = online && !busy && !blocked
  const closeSheet = () => {
    reopenFocus.current = true
    setRejecting(false)
  }
  const nothingRuns = badge ? `Nothing changes in ${badge.name}.` : "Nothing runs."

  return (
    <section className="detail" aria-labelledby="approval-heading">
      <div className="detail-page" inert={rejecting}>
        <div className="dnav">
          <button className="nav-btn" aria-label="Back to approvals" onClick={onBack}><Icon name="back" /></button>
          <button className="nav-btn" aria-label="Open on gravitre.app" onClick={() => openWeb(`/approvals?id=${encodeURIComponent(approval.id)}`)}>
            <Icon name="ext" size={22} />
          </button>
        </div>

        <p className={`pill wait ${d.due?.late ? "risk-high" : "risk-medium"}`}><i aria-hidden="true" />{d.due?.text ?? "Waiting for a decision"}</p>
        <h2 id="approval-heading" className="d-title" ref={heading} tabIndex={-1}>{d.heading}</h2>
        <p className="d-by">
          {approval.requestedBy ? <span className="av sm" aria-hidden="true">{approval.requestedBy.trim().charAt(0).toUpperCase()}</span> : null}
          <span>{d.asked}</span>
        </p>
        <p className="d-by">{d.who}{/ approvals$/.test(d.waiting) ? `. ${d.waiting.replace(/^.* · /, "")}` : ""}</p>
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
          {exact ? (
            <details className="exact">
              <summary>Exact values</summary>
              <pre tabIndex={0} aria-label="Exact values">{exact.split("\n").map((line, i) => <span key={i}>{line}</span>)}</pre>
            </details>
          ) : null}
        </div>

        {d.policy || d.risk ? (
          <div className="d-card">
            <h3 className="sec-h d-card-h">{android ? "Why this needs approval" : "Why it's waiting"}</h3>
            <dl className="d-rows kv">
              {d.policy ? (
                <div className="d-row">
                  <dt>Policy</dt>
                  <dd><strong>{d.policy.title.replace(/^Policy: (.)/, (_, c: string) => c.toUpperCase())}</strong> {d.policy.body}</dd>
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
              {d.canApprove ? <button className="btn primary wide" disabled={!canDecide} onClick={() => onDecide("approve", "")}>Approve</button> : null}
            </div>
          )}
        </div>
        )}
      </div>

      {rejecting && !held ? (
        <RejectSheet
          fieldId="reject-reason"
          summary={{ badge, title: d.heading, sub: d.asked }}
          nothingRuns={nothingRuns}
          reader="The requester"
          max={REJECT_REASON_MAX}
          busy={busy}
          canDecide={canDecide}
          onCancel={closeSheet}
          onReject={(reason) => onDecide("reject", reason)}
        />
      ) : null}
    </section>
  )
}
