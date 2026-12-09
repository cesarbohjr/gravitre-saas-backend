import { useCallback, useEffect, useRef, useState } from "react"
import { slaLine, sourcePhrase, typeLabel, type Approval } from "@web/components/approvals/decision-queue/model"
import type { Api } from "@companion/api"
import { errorText } from "@companion/receipt"
import { isUnconfirmed, reconcile, reconciledText, releaseUnconfirmed } from "@companion/recovery"
import { decide, HELD, OFFLINE_DECISIONS, type Decision } from "../lib/decide"
import { onConnectivity, onResume } from "../lib/lifecycle"
import { ApprovalDetail } from "./ApprovalDetail"

type Props = {
  api: Pick<Api, "approvals" | "approvalHistory" | "approve" | "reject">
  scope: string
  environment?: string
  stillCurrent: () => boolean
  initiallyOnline?: boolean
  openWeb?: (path: string) => void
}

/**
 * Waiting approvals. A decision is made from the request's detail, after the person has seen what
 * it will do; the list itself never approves.
 */
export function Approvals({ api, scope, environment = "production", stillCurrent, initiallyOnline, openWeb = () => {} }: Props) {
  const [items, setItems] = useState<Approval[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const [busy, setBusy] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null)
  const [settled, setSettled] = useState<string[]>([])
  const [, setTick] = useState(0)
  const status = useRef<HTMLParagraphElement>(null)

  const load = useCallback(async () => {
    try {
      const [pending, history] = await Promise.all([api.approvals(), api.approvalHistory()])
      if (!stillCurrent()) return
      setItems(pending)
      setLoadError(null)
      setSettled(reconciledText(reconcile(scope, pending, history)))
    } catch (err) {
      if (stillCurrent()) setLoadError(errorText(err, "Couldn't load approvals"))
    }
  }, [api, scope, stillCurrent])

  useEffect(() => { void load() }, [load])
  useEffect(() => onResume(() => void load()), [load])
  useEffect(() => onConnectivity(setOnline), [])
  useEffect(() => { if (message) status.current?.focus() }, [message])

  const open = items?.find((a) => a.id === openId) ?? null

  const act = async (approval: Approval, decision: Decision, comment: string) => {
    if (busy) return
    setBusy(true)
    const result = await decide({ api, scope, approval, decision, comment, online, stillCurrent })
    setBusy(false)
    setMessage(result)
    if (!result.held) setOpenId(null)
    if (!result.held && result.tone === "ok") void load()
  }

  const banner = (
    <>
      {!online ? <p role="status" className="note">{OFFLINE_DECISIONS}</p> : null}
      {message ? <p ref={status} tabIndex={-1} role="status" className={`note ${message.tone}`}>{message.text}</p> : null}
    </>
  )

  if (open) {
    const held = isUnconfirmed(scope, open.id)
    return (
      <main className="screen">
        {banner}
        <ApprovalDetail
          approval={open}
          environment={environment}
          held={held}
          online={online}
          busy={busy}
          onBack={() => { setOpenId(null); setMessage(null) }}
          onDecide={(decision, comment) => void act(open, decision, comment)}
          openWeb={openWeb}
        />
        {held ? (
          <button className="btn secondary" onClick={() => { releaseUnconfirmed(scope, open.id); setMessage(null); setTick((t) => t + 1) }}>
            I checked, let me decide again
          </button>
        ) : null}
      </main>
    )
  }

  return (
    <main className="screen">
      <h1>Approvals</h1>
      {banner}
      {settled.map((line) => <p key={line} className="note">{line}</p>)}
      {loadError ? <p role="alert" className="note error">{loadError}</p> : null}
      {items === null && !loadError ? <p>Loading approvals…</p> : null}
      {items?.length === 0 ? <p>Nothing is waiting for you.</p> : null}
      <ul className="list">
        {items?.map((a) => {
          const sla = slaLine(a)
          const held = isUnconfirmed(scope, a.id)
          return (
            <li key={a.id} className="card">
              <button className="card-open" onClick={() => { setMessage(null); setOpenId(a.id) }}>
                <h2>{a.title}</h2>
                <p className="muted">{typeLabel(a)}{sourcePhrase(a)}{sla ? ` · ${sla.text}` : ""}</p>
                {held ? <p className="note">{HELD}</p> : null}
              </button>
            </li>
          )
        })}
      </ul>
    </main>
  )
}
