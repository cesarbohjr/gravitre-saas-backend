import { useCallback, useEffect, useRef, useState } from "react"
import { formatDuration, matchesQuery, parseTime, riskLabel, slaLine, sourcePhrase, typeLabel, type Approval } from "@web/components/approvals/decision-queue/model"
import { providerMark } from "@companion/brands"
import type { Api } from "@companion/api"
import { errorText } from "@companion/receipt"
import { isUnconfirmed, reconcile, reconciledText, releaseUnconfirmed } from "@companion/recovery"
import { decide, HELD, OFFLINE_DECISIONS, type Decision } from "../lib/decide"
import { onConnectivity, onResume } from "../lib/lifecycle"
import { ApprovalDetail } from "./ApprovalDetail"
import { currentPlatform } from "../lib/platform"
import { Icon } from "../ui/icons"
import type { ConfirmApprove } from "../lib/approval-lock"
import { LINK_APPROVAL_GONE } from "../lib/open-link"

type Risk = "all" | "high" | "medium" | "low"
const RISKS: Risk[] = ["all", "high", "medium", "low"]
const RISK_NAME: Record<Risk, string> = { all: "All", high: "High", medium: "Medium", low: "Low" }

/** How long ago it was asked for, as the list shows it ("2 min", "3 h"). */
export function waitingFor(a: Approval, now = Date.now()): string | null {
  const t = parseTime(a.requestedAt)
  return t == null ? null : formatDuration(now - t)
}

/**
 * The row's second line: who asked and why it waits. The time already shows at the right, so only a
 * deadline or a breach is added.
 */
export function rowLine(a: Approval, now = Date.now()): string {
  const why = a.context.approvalReason || `${typeLabel(a)}${sourcePhrase(a)}`
  const sla = slaLine(a, now)
  const due = sla && (sla.breached || parseTime(a.slaDeadline) != null) ? sla.text.replace(/ · waiting .*$/, "") : null
  return [a.requestedBy, why, due].filter(Boolean).join(" · ")
}

/** A short label for the connector the request writes to ("GM" for Gmail), or null when unknown. */
export function appBadge(a: Approval): { short: string; name: string } | null {
  const mark = providerMark(a.context.integration ?? a.context.tool)
  if (!mark) return null
  // "HubSpot" → HS, "Google Sheets" → GS, "Gmail" → GM.
  const words = mark.name.split(/\s+/).filter(Boolean)
  const caps = mark.name.match(/[A-Z]/g) ?? []
  const short = (words.length > 1 ? words[0][0] + words[1][0] : caps.length > 1 ? caps[0] + caps[1] : mark.name.slice(0, 2)).toUpperCase()
  return { short, name: mark.name }
}

type Props = {
  /** Told how many approvals wait, for the tab's badge. */
  onCount?: (count: number) => void
  api: Pick<Api, "approvals" | "approvalHistory" | "approve" | "reject">
  scope: string
  environment?: string
  stillCurrent: () => boolean
  /** Face ID / screen lock before an approve (approval-lock.ts). */
  confirmApprove: ConfirmApprove
  initiallyOnline?: boolean
  openWeb?: (path: string) => void
  /** An approval a link pointed at: opened once the list is read, or the screen says it isn't waiting. */
  openFirst?: string | null
  onOpened?: () => void
}

/**
 * Waiting approvals. A decision is made from the request's detail, after the person has seen what
 * it will do; the list itself never approves.
 */
export function Approvals({ api, scope, environment = "production", stillCurrent, confirmApprove, initiallyOnline, openWeb = () => {}, onCount, openFirst = null, onOpened }: Props) {
  const [items, setItems] = useState<Approval[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const [busy, setBusy] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null)
  const [settled, setSettled] = useState<string[]>([])
  const [, setTick] = useState(0)
  const [risk, setRisk] = useState<Risk>("all")
  const [query, setQuery] = useState("")
  const android = currentPlatform() === "android"
  // Read through a ref: a new callback from the app on every render must not reload the list.
  const countTo = useRef(onCount)
  countTo.current = onCount
  const status = useRef<HTMLParagraphElement>(null)

  const load = useCallback(async () => {
    try {
      const [pending, history] = await Promise.all([api.approvals(), api.approvalHistory()])
      if (!stillCurrent()) return
      setItems(pending)
      countTo.current?.(pending.length)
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

  // A link opens only the approval it names, and only from Core's own list: nothing else in its place.
  const opened = useRef(onOpened)
  opened.current = onOpened
  useEffect(() => {
    if (!openFirst || items === null) return
    if (items.some((a) => a.id === openFirst)) {
      setMessage(null)
      setOpenId(openFirst)
    } else setMessage({ tone: "error", text: LINK_APPROVAL_GONE })
    opened.current?.()
  }, [openFirst, items])

  const open = items?.find((a) => a.id === openId) ?? null

  const act = async (approval: Approval, decision: Decision, comment: string) => {
    if (busy) return
    setBusy(true)
    const result = await decide({ api, scope, approval, decision, comment, online, stillCurrent, confirmApprove })
    setBusy(false)
    setMessage(result)
    if (!result.held && !result.stay) setOpenId(null)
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

  const shown = (items ?? []).filter((a) => (risk === "all" || a.context.riskLevel === risk) && matchesQuery(a, query))
  // Oldest first: what has waited longest is at the top.
  shown.sort((x, y) => (parseTime(x.requestedAt) ?? 0) - (parseTime(y.requestedAt) ?? 0))
  const count = (r: Risk) => (items ?? []).filter((a) => r === "all" || a.context.riskLevel === r).length

  return (
    <main className="screen">
      {android ? (
        <div className="search">
          <Icon name="search" size={22} />
          <label htmlFor="approval-search" className="sr-only">Search approvals</label>
          <input id="approval-search" type="search" placeholder="Search approvals" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      ) : null}
      {items?.length ? (
        <div className="seg" role="group" aria-label="Filter by risk">
          {RISKS.map((r) => (
            <button key={r} aria-pressed={risk === r} onClick={() => setRisk(r)}>
              {android && risk === r ? <Icon name="check" size={18} /> : null}
              {RISK_NAME[r]}{r === "all" ? ` ${count(r)}` : ""}
            </button>
          ))}
        </div>
      ) : null}
      {!online ? <p role="status" className="note">{OFFLINE_DECISIONS}</p> : null}
      {/* A decision's result floats above the tab bar: a glass toast on iOS, a snackbar on Android. */}
      {message ? <p ref={status} tabIndex={-1} role="status" className={`toast ${message.tone}`}>{message.text}</p> : null}
      {settled.map((line) => <p key={line} className="note">{line}</p>)}
      {loadError ? <p role="alert" className="note error">{loadError}</p> : null}
      {items === null && !loadError ? <p className="muted">Loading approvals…</p> : null}
      {items?.length === 0 ? <p className="muted">Nothing is waiting for you.</p> : null}
      {items?.length && !shown.length ? <p className="muted">Nothing matches.</p> : null}
      {shown.length ? (
        <>
          <h2 className="sec-h">{android ? `Waiting on you · ${shown.length}` : "Waiting on you"}{android ? null : <span>Oldest first</span>}</h2>
          <ul className="grp">
            {shown.map((a) => {
              const held = isUnconfirmed(scope, a.id)
              const ago = waitingFor(a)
              const badge = appBadge(a)
              const level = a.context.riskLevel
              return (
                <li key={a.id}>
                  <button className="ap-row" onClick={() => { setMessage(null); setOpenId(a.id) }}>
                    <span className="av" aria-hidden="true">{a.requestedBy.trim().charAt(0).toUpperCase() || "?"}</span>
                    <span className="ap-main">
                      <span className="ap-top">
                        <span className="ap-title">{a.title}</span>
                        {ago ? <span className="ap-time"><span className="sr-only">, waiting </span>{ago}</span> : null}
                      </span>
                      <span className="ap-sub" style={{ display: "block" }}>
                        {rowLine(a)}
                      </span>
                      <span className="ap-meta">
                        {badge ? <span className="app" title={badge.name}><span aria-hidden="true">{badge.short}</span><span className="sr-only">{badge.name}</span></span> : null}
                        <span className={`pill${level ? ` risk-${level}` : ""}`}>{riskLabel(level)}</span>
                      </span>
                      {held ? <span className="held" style={{ display: "block" }}>{HELD}</span> : null}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </>
      ) : null}
    </main>
  )
}
