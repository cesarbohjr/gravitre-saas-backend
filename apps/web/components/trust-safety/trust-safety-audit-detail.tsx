"use client"

import { useEffect, useRef } from "react"
import Link from "next/link"
import { toast } from "./overlays/toast"
import type { AuditEvent } from "@/lib/settings-api/audit"
import { eventActor, eventDescription, eventEntity, eventLinks, eventMeta, eventTitle, isErrorEvent } from "@/components/settings/audit-model"
import { looksLikeCode, plainLabel } from "@/lib/display-names"
import { withoutIds } from "@/lib/plain-english"
import { Icon, Pill, TONE } from "./ts-ui"

export function auditErrorText(log: AuditEvent): string {
  const details = (log.details ?? {}) as Record<string, unknown>
  for (const raw of [log.error_message, details.error, details.error_message, details.errorMessage, details.failure_reason, details.failureReason]) {
    if (typeof raw !== "string" || !raw.trim()) continue
    const said = looksLikeCode(raw) && !/\s/.test(raw.trim()) ? plainLabel(raw) : withoutIds(raw)
    if (said && !/^[[{]/.test(said)) return said
  }
  return "Failed"
}

function fullTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

/** Right side panel with everything one audit event recorded. Escape or Hide closes it. */
export function AuditEventPanel({ log, onClose }: { log: AuditEvent; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    closeRef.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [onClose])

  const err = isErrorEvent(log)
  const cfg = !err && log.category === "setting"
  const tone = err ? TONE.bad : cfg ? TONE.warn : TONE.ok
  const description = eventDescription(log)
  // Values with something to read. Ids stay out of sight; "Copy event" has all of them for support.
  const meta = eventMeta(log, 24).flatMap(({ k, v }) => {
    const text = looksLikeCode(v) ? plainLabel(v) : v
    return /\bids?$/i.test(k) || !text ? [] : [{ k, v: text }]
  })
  const links = eventLinks(log)
  const entity = eventEntity(log)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(log, null, 2))
      toast.success("Event copied")
    } catch {
      toast.error("Could not copy the event")
    }
  }

  return (
      <aside className="ts-panel" role="dialog" aria-modal="false" aria-labelledby="ts-event-title">
        <div className="ts-panelhead">
          <span className={tone.ico} style={{ width: 36, height: 36, borderRadius: 10, flex: "0 0 auto" }}><Icon name="events" size={16} /></span>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div id="ts-event-title" style={{ fontWeight: 600, fontSize: 16 }}>{eventTitle(log)}</div>
          </div>
          <button ref={closeRef} type="button" className="ts-btn line sm" onClick={onClose} aria-label="Hide event details">
            <Icon name="x" size={14} />Hide
          </button>
        </div>
        <div className="ts-panelbody">
          <div>
            <Pill bg={tone.bg} fg={tone.fg} dot={tone.dot}>{err ? "Failed" : cfg ? "Settings change" : "Succeeded"}</Pill>
          </div>
          {err ? (
            <div className="ts-panelerr" role="alert">
              <div style={{ fontWeight: 600, marginBottom: 4 }}>What failed</div>
              <div style={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{auditErrorText(log)}</div>
            </div>
          ) : null}
          {description && !/^[[{]/.test(description) ? <p style={{ margin: 0, fontSize: 14, lineHeight: 1.5, color: "#33342F" }}>{withoutIds(description)}</p> : null}
          <dl className="ts-kv">
            <dt>When</dt><dd>{fullTime(log.created_at)}</dd>
            <dt>Who</dt><dd>{eventActor(log)}</dd>
            {log.user_email && log.user_email !== eventActor(log) ? (<><dt>Email</dt><dd>{log.user_email}</dd></>) : null}
            {entity ? (<><dt>Record</dt><dd>{entity}</dd></>) : null}
            {meta.map((tile) => (
              <div key={tile.k} style={{ display: "contents" }}><dt>{tile.k}</dt><dd>{tile.v}</dd></div>
            ))}
            {log.user_agent && /\s/.test(log.user_agent) ? (<><dt>Browser</dt><dd>{log.user_agent}</dd></>) : null}
          </dl>
          {links.length > 0 ? (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              {links.map((link) => <Link key={link.href} href={link.href} className="ts-btn line sm">{link.label}</Link>)}
            </div>
          ) : null}
        </div>
        <div className="ts-panelfoot">
          <button type="button" className="ts-btn line sm" onClick={() => void copy()}><Icon name="copy" size={14} />Copy event</button>
        </div>
      </aside>
  )
}
