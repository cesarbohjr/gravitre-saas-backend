import { useEffect, useRef, useState } from "react"
import { Icon } from "../ui/icons"
import {
  DRIVING_POLICY_MISSING,
  hasDrivingConsent,
  phoneLines,
  policyLines,
  recordDrivingConsent,
  type ConsentScope,
  type DrivingPolicy,
} from "../lib/driving-consent"

/*
 * Shown before the first drive, while parked (lib/driving-consent.ts). Behind the gate: nothing in the
 * app opens it yet. It never starts the microphone. Turning Driving mode on takes an explicit tap,
 * which is offered only once Core has said what is kept and how to delete or export it.
 */

export interface DrivingConsentProps {
  workspace: string
  /** Core's answer; null until Core has published one. */
  policy: DrivingPolicy | null
  onAgree: () => void
  onDecline: () => void
}

export function DrivingConsent({ workspace, policy, onAgree, onDecline }: DrivingConsentProps) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  const kept = policyLines(policy, workspace)
  return (
    <main className="screen">
      <section className="detail drive-consent" aria-labelledby="drive-consent-heading">
        <p className="drive-pill">
          <Icon name="car" size={22} />
          <span>{`Driving · ${workspace}`}</span>
        </p>
        <h2 id="drive-consent-heading" className="d-title" ref={heading} tabIndex={-1}>Before you drive</h2>
        <h3 className="sec-h" id="drive-phone">On this phone</h3>
        <ul className="grp" aria-labelledby="drive-phone">
          {phoneLines().map((l) => <li key={l} className="srow"><span className="srow-t">{l}</span></li>)}
        </ul>
        <h3 className="sec-h" id="drive-kept">What Gravitre keeps</h3>
        {policy ? (
          <ul className="grp" aria-labelledby="drive-kept">
            {kept.map((l) => <li key={l} className="srow"><span className="srow-t">{l}</span></li>)}
          </ul>
        ) : (
          <p className="note" role="status">{DRIVING_POLICY_MISSING}</p>
        )}
        <div className="drive-consent-bar">
          {policy ? <button type="button" className="btn primary" onClick={onAgree}>Turn on Driving mode</button> : null}
          <button type="button" className={policy ? "btn secondary" : "btn"} onClick={onDecline}>Not now</button>
        </div>
      </section>
    </main>
  )
}

/**
 * The gated way into Driving mode: the disclosure until this account agreed to the current wording and
 * Core's current answer in this workspace, then whatever the caller drives with. Nothing renders the
 * drive without that consent, and a changed answer asks again.
 */
export function DrivingEntry(props: {
  scope: ConsentScope | null
  workspace: string
  policy: DrivingPolicy | null
  storage?: Pick<Storage, "getItem" | "setItem"> | null
  onDecline: () => void
  children: React.ReactNode
}) {
  const { scope, policy, storage } = props
  const [, recheck] = useState(0)
  const agreed = hasDrivingConsent(scope, policy, storage)
  if (agreed) return <>{props.children}</>
  return (
    <DrivingConsent
      workspace={props.workspace}
      policy={scope ? policy : null}
      onAgree={() => { if (recordDrivingConsent(scope, policy, storage)) recheck((n) => n + 1) }}
      onDecline={props.onDecline}
    />
  )
}
