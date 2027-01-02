import { Fragment, useState, type ReactNode } from "react"
import { getToolLabel, getToolOutcome, isInternalToolGateResult } from "@web/lib/chat-steps"
import { splitSources, type ContextSourcesSummary } from "@web/lib/context-sources"
import { AnswerSource } from "./answer-source"
import type { ChatStep } from "./api"

/** The pieces of an answer, the same in the desktop and phone apps. Styles: apps/web/app/ai-chat.css. */

const PATHS = {
  chev: "M9 6l6 6-6 6",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  alert: "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0 M12 8v4 M12 16h.01",
  copy: "M9 9h11v11H9z M5 15H4V4h11v1",
  check: "M20 6 9 17l-5-5",
  redo: "M20 11a8 8 0 1 0-.9 5 M20 5v6h-6",
  speak: "M11 5 6 9H2v6h4l5 4z M15.5 8.5a5 5 0 0 1 0 7 M18.5 5.5a9 9 0 0 1 0 13",
  stop: "M6 6h12v12H6z",
  good: "M7 11v9H4v-9z M7 11l4-8a2.5 2.5 0 0 1 2.5 2.5V9H19a2 2 0 0 1 2 2.3l-1.2 7A2 2 0 0 1 17.8 20H7",
  plus: "M5 12h14 M12 5v14",
  wave: "M4 10v4 M8 7v10 M12 4v16 M16 7v10 M20 10v4",
  up: "M12 19V5 M5 12l7-7 7 7",
  more: "M5 12h.01 M12 12h.01 M19 12h.01",
  side: "M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M9 3v18",
  down: "M6 9l6 6 6-6",
  compose: "M11 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-6 M18.4 3.6a2 2 0 0 1 2.9 2.9L12.5 15.3 9 16l.7-3.5z",
  back: "M15 5l-7 7 7 7",
  arrowBack: "M19 12H5 M11 6l-6 6 6 6",
  doc: "M14 2H6v20h12V6z M14 2v4h4 M9 13h6 M9 17h6",
} as const

export function ChatIcon({ name, strokeWidth = 1.7 }: { name: keyof typeof PATHS; strokeWidth?: number }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth={name === "more" ? 3 : strokeWidth} strokeLinecap="round" strokeLinejoin="round">
      <path d={PATHS[name]} />
    </svg>
  )
}

/** What Gravitre is doing right now, in Core's own words. */
export function Thinking({ label }: { label: string }) {
  return (
    <div className="gc-think" role="status" aria-live="polite" aria-label={label}>
      <span className="gc-orb" aria-hidden="true"><b /><b /></span>
      <span className="gc-shim">{label}</span>
    </div>
  )
}

/** The work behind an answer: step by step while it runs, then one line that opens. */
export function AnswerSteps({ steps, now, waiting = false }: { steps: ChatStep[]; now?: string; waiting?: boolean }) {
  const [open, setOpen] = useState(false)
  // A step that only asked for approval is the approval card, not a step that failed.
  const shown = steps.filter((s) => !(s.state === "result" && isInternalToolGateResult(s.result)))
  if (!shown.length) return now ? <div className="gc-steps"><Thinking label={now} /></div> : null
  const failed = shown.filter((s) => s.state === "result" && getToolOutcome(s.toolName, s.result) === "error").length
  const count = (n: number) => `${n} ${n === 1 ? "step" : "steps"}`
  return (
    <div className="gc-steps">
      {now ? (
        <Thinking label={now} />
      ) : (
        <button type="button" className="gc-steps-h" aria-expanded={open} onClick={() => setOpen(!open)}>
          <ChatIcon name="chev" />
          {failed ? `${count(failed)} didn’t finish` : `Used ${count(shown.length)}`}
        </button>
      )}
      {open || now ? (
        <div className="gc-steps-b">
          {shown.map((s) => {
            const outcome = s.state === "result" ? getToolOutcome(s.toolName, s.result) : "success"
            // A step still open when the answer ended was stopped: it isn't shown as done.
            const state = s.state === "result" ? (outcome === "error" ? "stop" : "done") : now ? "run" : "stop"
            return (
              <div key={s.toolCallId} className="gc-step">
                <i data-state={state} aria-hidden="true" />
                {getToolLabel(s.toolName, s.result, outcome)}
                {state === "run" ? "…" : s.state === "call" ? " (didn’t finish)" : ""}
              </div>
            )
          })}
          {waiting && !now ? <div className="gc-step"><i data-state="run" aria-hidden="true" />Stopped for approval</div> : null}
        </div>
      ) : null}
    </div>
  )
}

/** "2 sources": opens the list, and each source opens at the text the answer used. */
export function AnswerSources({ sources, passage, openPage, logo }: {
  sources: ContextSourcesSummary
  passage: (id: string) => Promise<string>
  openPage: (url: string) => void
  /** `onWhite` in the small round badges, which stay white in both themes. */
  logo: (system: string, onWhite?: boolean) => ReactNode
}) {
  const { sources: main, alsoUsed } = splitSources(sources.used)
  const n = main.length
  if (!sources.used.length && !sources.skipped.length) return null
  const label = n ? `${n} ${n === 1 ? "source" : "sources"}` : sources.used.length ? `${sources.used.length} also used` : "Nothing used"
  const faces = [...new Set(main.map((s) => s.kind))].slice(0, 3)
  return (
    <details className="gc-srcs">
      <summary aria-label={`What the answer used: ${label}`} data-plain={faces.length ? undefined : ""}>
        {faces.length ? <span className="lg" aria-hidden="true">{faces.map((k) => <b key={k}>{logo(k, true)}</b>)}</span> : null}
        {label}
      </summary>
      <div className="gc-why">
        {sources.summary ? <p className="gc-note">{sources.summary}</p> : null}
        {[{ label: "Sources", rows: main }, { label: "Also used", rows: alsoUsed }].filter((g) => g.rows.length).map((g) => (
          <Fragment key={g.label}>
            <p className="gc-why-h">{g.label}</p>
            {g.rows.map((s, i) => (
              <div key={`${s.name}:${s.url ?? i}`} className="gc-src">
                {logo(s.kind)}
                <AnswerSource source={s} passage={passage} openPage={openPage} />
              </div>
            ))}
          </Fragment>
        ))}
        {sources.skipped.map((s, i) => (
          <div key={i} className="gc-src">
            {logo(s.label)}
            <span>Left out: {s.label} ({s.count})</span>
          </div>
        ))}
        {sources.skipped.length ? <button type="button" className="link" onClick={() => openPage("/connectors")}>Connect apps on web ↗</button> : null}
      </div>
    </details>
  )
}

/** What to ask next. Choosing one sends it. */
export function FollowUps({ items, ask }: { items: string[]; ask: (text: string) => void }) {
  if (!items.length) return null
  return (
    <div className="gc-follow">
      {items.slice(0, 3).map((t) => (
        <button key={t} type="button" onClick={() => ask(t)}>
          <ChatIcon name="arrow" />
          {t}
        </button>
      ))}
    </div>
  )
}

/** Copy, retry, read aloud and "Good answer". Each is shown only when it can work here. */
export function AnswerActions({ copy, retry, aloud, good }: {
  copy: () => Promise<void>
  retry?: () => void
  aloud?: { playing: boolean; toggle: () => void }
  good?: () => Promise<void>
}) {
  const [copied, setCopied] = useState(false)
  const [liked, setLiked] = useState(false)
  const act = (name: keyof typeof PATHS, label: string, run: () => void, pressed?: boolean) => (
    <button type="button" className="gc-ico" aria-label={label} title={label} aria-pressed={pressed} onClick={run}>
      <ChatIcon name={name} />
    </button>
  )
  return (
    <>
      {act(copied ? "check" : "copy", copied ? "Copied" : "Copy", () => void copy().then(() => { setCopied(true); window.setTimeout(() => setCopied(false), 1500) }).catch(() => {}))}
      {retry ? act("redo", "Ask again", retry) : null}
      {aloud ? act(aloud.playing ? "stop" : "speak", aloud.playing ? "Stop reading" : "Read aloud", aloud.toggle) : null}
      {good ? act("good", liked ? "Marked as a good answer" : "Good answer", () => { if (!liked) void good().then(() => setLiked(true)).catch(() => {}) }, liked) : null}
    </>
  )
}

export function AnswerError({ title = "This didn’t finish.", message, retry }: { title?: string; message: string; retry?: () => void }) {
  return (
    <div className="gc-err" role="alert">
      <ChatIcon name="alert" />
      <div><b>{title}</b> {message}</div>
      {retry ? <button type="button" className="gc-btn" onClick={retry}><ChatIcon name="redo" />Try again</button> : null}
    </div>
  )
}
