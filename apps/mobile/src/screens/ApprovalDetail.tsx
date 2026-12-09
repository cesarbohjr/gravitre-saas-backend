import { useEffect, useRef, useState } from "react"
import type { Approval } from "@web/components/approvals/decision-queue/model"
import { approvalDetail, REJECT_REASON_MAX } from "../lib/approval-detail"
import { HELD, type Decision } from "../lib/decide"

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

export function ApprovalDetail({ approval, environment, held, online, busy, onBack, onDecide, openWeb }: Props) {
  const d = approvalDetail(approval, environment)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState("")
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])

  const blocked = held || Boolean(d.environmentMismatch)
  return (
    <section className="detail" aria-labelledby="approval-heading">
      <button className="btn secondary back" onClick={onBack}>Back to approvals</button>
      <h2 id="approval-heading" ref={heading} tabIndex={-1}>{d.heading}</h2>
      <p className="muted">{d.kind} · {d.waiting}</p>
      {d.sla ? <p className={`note ${d.sla.breached ? "error" : ""}`}>{d.sla.text}</p> : null}
      {d.environmentMismatch ? <p role="status" className="note error">{d.environmentMismatch}</p> : null}

      <h3>What will happen</h3>
      <dl className="rows">
        {d.rows.map((row) => (
          <div key={`${row.term}:${row.value}`} className="row-item">
            <dt>{row.term}</dt>
            <dd className={row.mono ? "mono" : undefined}>
              {row.href ? <button className="link" onClick={() => openWeb(row.href!)}>{row.value}</button> : row.value}
            </dd>
          </div>
        ))}
        {d.risk ? <div className="row-item"><dt>Risk</dt><dd>{d.risk}</dd></div> : null}
      </dl>

      {d.policy ? (
        <>
          <h3>Why it's waiting</h3>
          <p><strong>{d.policy.title}</strong> {d.policy.body}</p>
        </>
      ) : null}
      <p className="muted">{d.lock}</p>

      {held ? (
        <p className="note">{HELD}</p>
      ) : rejecting ? (
        <div className="reject">
          <label htmlFor="reject-reason">Reason for rejecting (optional)</label>
          <textarea
            id="reject-reason"
            maxLength={REJECT_REASON_MAX}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
          />
          <p className="muted">{reason.length} of {REJECT_REASON_MAX} characters. The requester sees this.</p>
          <div className="row">
            <button className="btn secondary" disabled={busy} onClick={() => setRejecting(false)}>Cancel</button>
            <button className="btn danger" disabled={!online || busy || blocked} onClick={() => onDecide("reject", reason.trim())}>Reject</button>
          </div>
        </div>
      ) : (
        <div className="row">
          <button className="btn primary" disabled={!online || busy || blocked} onClick={() => onDecide("approve", "")}>Approve</button>
          <button className="btn secondary" disabled={!online || busy || blocked} onClick={() => setRejecting(true)}>Reject…</button>
        </div>
      )}
    </section>
  )
}
