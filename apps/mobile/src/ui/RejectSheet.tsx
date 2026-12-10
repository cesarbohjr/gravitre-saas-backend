import { useEffect, useRef, useState } from "react"
import { currentPlatform } from "../lib/platform"
import { Icon } from "./icons"

type Props = {
  /** The reason box's id, so pages and tests can find it. */
  fieldId: string
  summary: { badge?: { short: string; name: string } | null; title: string; sub: string }
  /** What rejecting leaves untouched, e.g. "Nothing changes in HubSpot." */
  nothingRuns: string
  /** Who reads the reason: "The requester", or the agent's name. */
  reader: string
  max: number
  busy: boolean
  canDecide: boolean
  onCancel: () => void
  onReject: (reason: string) => void
}

/**
 * The reject reason in a modal sheet, as in the founder's design: a glass sheet with the actions in
 * its header on iOS, a Material bottom sheet with an outlined field on Android. Escape cancels.
 */
export function RejectSheet({ fieldId, summary, nothingRuns, reader, max, busy, canDecide, onCancel, onReject }: Props) {
  const android = currentPlatform() === "android"
  const [reason, setReason] = useState("")
  const box = useRef<HTMLTextAreaElement>(null)
  useEffect(() => box.current?.focus(), [])
  const help = `${fieldId}-help`

  const field = (label: string) => (
    <div className="tf">
      <label htmlFor={fieldId} className="field-label">{label}</label>
      <textarea id={fieldId} ref={box} maxLength={max} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} aria-describedby={help} />
    </div>
  )
  const sum = (
    <div className="sheet-sum">
      {summary.badge ? <span className="app" title={summary.badge.name}>{summary.badge.short}</span> : null}
      <div>
        <p className="sheet-sum-t">{summary.title}</p>
        <p className="sheet-sum-s">{summary.sub}</p>
      </div>
    </div>
  )
  const reject = <button className="btn danger" disabled={!canDecide} onClick={() => onReject(reason.trim())}>Reject</button>

  return (
    <>
      <div className="scrim" aria-hidden="true" onClick={onCancel} />
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby={`${fieldId}-heading`} onKeyDown={(e) => { if (e.key === "Escape") onCancel() }}>
        <div className="grab" aria-hidden="true" />
        {android ? (
          <>
            <h2 id={`${fieldId}-heading`} className="sheet-title">Reject this change?</h2>
            <p className="sheet-body">{nothingRuns} {reader} sees your reason.</p>
            {sum}
            {field("Reason (optional)")}
            <p id={help} className="helper">Shared with {reader === "The requester" ? "the requester" : reader} and kept with the decision · {reason.length} of {max} characters</p>
            <div className="sheet-actions">
              <button className="btn text" disabled={busy} onClick={onCancel}>Cancel</button>
              {reject}
            </div>
          </>
        ) : (
          <>
            <div className="sheet-head">
              <button className="nav-btn" aria-label="Cancel" disabled={busy} onClick={onCancel}><Icon name="x" size={22} /></button>
              <h2 id={`${fieldId}-heading`} className="sheet-title">Reject change</h2>
              {reject}
            </div>
            {sum}
            {field("Why are you rejecting this?")}
            <p id={help} className="foot">
              Optional. {reader} sees your reason, and it's kept with the decision. {nothingRuns} {reason.length} of {max} characters.
            </p>
          </>
        )}
      </div>
    </>
  )
}
