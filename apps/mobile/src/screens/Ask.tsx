import { useCallback, useEffect, useRef, useState } from "react"
import type { Api, Conversation, PendingTask, Surface } from "@companion/api"
import { approvalOutcomeUnknown, errorText } from "@companion/receipt"
import { readAloud } from "@companion/read-aloud"
import { AnswerSource } from "@companion/answer-source"
import { splitSources, type ContextSourcesSummary, type ContextSourceUsed } from "@web/lib/context-sources"
import { onConnectivity, onResume } from "../lib/lifecycle"
import { currentPlatform } from "../lib/platform"
import { Icon, Mark, type IconName } from "../ui/icons"

export const ASK_OFFLINE = "You're offline. Nothing was sent."
/** No answer came back: the message may have reached Gravitre, and may have started work. */
export const ASK_UNCONFIRMED =
  "The answer didn't come through, and Gravitre may still have received your message. Check this conversation and Approvals before asking again."

type Msg = { id: string; role: "user" | "assistant"; text: string; thinking?: boolean; sources?: ContextSourcesSummary | null; pending?: PendingTask | null; error?: string }

type Props = {
  api: Pick<Api, "conversations" | "messages" | "createConversation" | "chat" | "passage"> & Partial<Pick<Api, "voiceStatus" | "speak">>
  stillCurrent: () => boolean
  /** Opens the Approvals tab, for an answer that is waiting on someone's approval. */
  openApprovals: () => void
  /** Opens a page an answer used, in the browser. */
  openPage?: (url: string) => void
  initiallyOnline?: boolean
  /** Opens Talk: continuing this conversation, or a new one when null. */
  onTalk?: (conversation: { id: string; title: string } | null) => void
  /** A conversation to open straight away, such as the one Talk was in when the person chose Type. */
  openAt?: { id: string | null; title: string } | null
  /** A question to ask straight away in a new conversation, with the answer read aloud where Voice is available. */
  askFirst?: string | null
  /** Called once that question is sent, so coming back to this screen never sends it again. */
  onAsked?: () => void
}

/** Where Core says a conversation was started. Core doesn't say which phone, so none is named. */
export function startedOn(surface: Surface | null): { text: string; icon: IconName } | null {
  switch (surface) {
    case "web": return { text: "Started on Web", icon: "globe" }
    case "desktop": return { text: "Started on Desktop", icon: "desktop" }
    case "extension": return { text: "Started on Extension", icon: "puzzle" }
    case "voice": return { text: "Started by voice", icon: "mic" }
    case "mobile": return { text: "Started on phone", icon: "phone" }
    default: return null
  }
}

/** The time on today's conversations, then "Yesterday", the weekday within a week, else the date. */
export function whenLabel(iso: string, now = new Date()): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ""
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const days = Math.round((day(now) - day(d)) / 86_400_000)
  if (days <= 0) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
  if (days === 1) return "Yesterday"
  if (days < 7) return d.toLocaleDateString([], { weekday: "short" })
  return d.toLocaleDateString([], { month: "short", day: "numeric" })
}

let seq = 0
const mid = () => `m${Date.now()}-${seq++}`

/**
 * Nexus on the phone: the signed-in workspace's conversations, and asking in them. A message is
 * sent once: nothing is resent on its own, and when no answer comes back the screen says it may
 * have arrived instead of offering to send it again. Answers for a workspace the phone has left
 * are dropped.
 */
export function Ask({ api, stillCurrent, openApprovals, openPage = () => {}, initiallyOnline, onTalk, openAt, askFirst, onAsked }: Props) {
  const android = currentPlatform() === "android"
  const [convs, setConvs] = useState<Conversation[] | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [query, setQuery] = useState("")
  const [convId, setConvId] = useState<string | null>(null)
  const [convTitle, setConvTitle] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [draft, setDraft] = useState("")
  const [busy, setBusy] = useState(false)
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const [notice, setNotice] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)
  const heading = useRef<HTMLHeadingElement | null>(null)
  // Only the answer to the latest search is shown.
  const asked = useRef(0)

  const loadConvs = useCallback(async (search = "") => {
    const mine = ++asked.current
    try {
      const rows = await api.conversations(search)
      if (!stillCurrent() || mine !== asked.current) return
      setConvs(rows)
      setListError(null)
    } catch (err) {
      if (stillCurrent() && mine === asked.current) setListError(errorText(err, "Couldn't load conversations"))
    }
  }, [api, stillCurrent])

  useEffect(() => {
    const t = setTimeout(() => void loadConvs(query), query ? 300 : 0)
    return () => clearTimeout(t)
  }, [loadConvs, query])
  useEffect(() => onResume(() => void loadConvs(query)), [loadConvs, query])
  useEffect(() => onConnectivity(setOnline), [])
  const aloud = useRef<(() => void) | null>(null)
  useEffect(() => () => { abort.current?.abort(); aloud.current?.() }, [])
  useEffect(() => { if (open) heading.current?.focus() }, [open, convId === null])

  const openConv = async (id: string | null, title: string | null = null) => {
    abort.current?.abort()
    setConvId(id)
    setConvTitle(title)
    setOpen(true)
    setNotice(null)
    setMsgs([])
    if (!id) return
    try {
      const rows = await api.messages(id)
      if (!stillCurrent()) return
      setMsgs(rows.map((m) => ({ id: m.id || mid(), role: m.role, text: m.content })))
    } catch (err) {
      if (stillCurrent()) setNotice(errorText(err, "Couldn't load the conversation"))
    }
  }

  const opened = useRef(false)
  useEffect(() => {
    if (opened.current || (!openAt && !askFirst)) return
    opened.current = true
    if (askFirst) {
      void openConv(null)
      void send(askFirst, true)
      onAsked?.()
      return
    }
    if (!openAt) return
    void openConv(openAt.id, openAt.title)
    // Only on arrival: later changes to openAt don't reopen anything.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const send = async (said?: string, read = false) => {
    const text = (said ?? draft).trim()
    if (!text || busy) return
    if (!online) {
      setNotice(ASK_OFFLINE)
      return
    }
    setNotice(null)
    aloud.current?.()
    setDraft("")
    setBusy(true)
    const history = msgs.filter((m) => !m.thinking && !m.error && m.text).map((m) => ({ role: m.role, text: m.text }))
    const botId = mid()
    setMsgs((prev) => [...prev, { id: mid(), role: "user", text }, { id: botId, role: "assistant", text: "", thinking: true }])
    const patch = (p: Partial<Msg>) => {
      if (stillCurrent()) setMsgs((prev) => prev.map((m) => (m.id === botId ? { ...m, ...p } : m)))
    }
    const ctl = new AbortController()
    abort.current = ctl
    let id = convId
    try {
      const spoken = read && Boolean(api.speak) && (await api.voiceStatus?.().catch(() => null))?.enabled === true
      if (!stillCurrent()) return
      if (!id) {
        // No surface yet: Core accepts "mobile" from 5a254420d, but the phone opts in only after its migration is applied and that API is released.
        const conv = await api.createConversation(text, null)
        if (!stillCurrent()) return
        id = conv.id
        setConvId(conv.id)
        setConvTitle(conv.title)
      }
      const result = await api.chat(
        { history, message: text, conversationId: id, agentId: null, surface: null, spoken },
        { onText: (sofar) => patch({ text: sofar, thinking: false }) },
        ctl.signal,
      )
      patch({ text: result.text || (result.pendingTask ? "" : "Done."), thinking: false, sources: result.sources, pending: result.pendingTask })
      if (spoken && stillCurrent() && !ctl.signal.aborted) aloud.current = readAloud(api as Pick<Api, "speak">, result.text)
      if (stillCurrent()) void loadConvs(query)
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        patch({ thinking: false, text: "Stopped." })
      } else {
        patch({ thinking: false, error: approvalOutcomeUnknown(err) ? ASK_UNCONFIRMED : errorText(err, "Gravitre didn't take that message.") })
      }
    } finally {
      if (abort.current === ctl) abort.current = null
      setBusy(false)
    }
  }

  const offline = online ? null : <p role="status" className="note">You're offline. Conversations may be out of date, and nothing can be sent.</p>

  if (!open) {
    return (
      <main className="screen ask">
        {!android ? (
          <div className="glass-acts">
            {onTalk ? <button className="nav-btn" onClick={() => onTalk(null)}><Icon name="wave" size={22} /><span className="sr-only">Talk</span></button> : null}
            <button className="nav-btn" onClick={() => void openConv(null)}><Icon name="compose" size={22} /><span className="sr-only">New conversation</span></button>
          </div>
        ) : null}
        {offline}
        {android ? (
          <div className="search">
            <Icon name="search" size={22} />
            <label htmlFor="conversation-search" className="sr-only">Search conversations</label>
            <input id="conversation-search" type="search" placeholder="Search conversations" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
        ) : null}
        {listError ? (
          <div role="alert" className="note error">
            <p>{listError}</p>
            <button className="btn secondary" onClick={() => void loadConvs(query)}>Try again</button>
          </div>
        ) : null}
        {convs === null && !listError ? <p className="muted">Loading…</p> : null}
        {convs && convs.length === 0 ? (
          <p className="muted">{query ? "No conversations match that search." : "No conversations yet. Ask Gravitre anything about this workspace."}</p>
        ) : null}
        {convs && convs.length ? (
          <ul className="grp conv-list" aria-label="Conversations">
            {convs.map((c) => {
              const from = startedOn(c.surface)
              return (
                <li key={c.id}>
                  <button className="conv" onClick={() => void openConv(c.id, c.title)}>
                    {android ? <span className="conv-ic" aria-hidden="true"><Icon name={from?.icon ?? "bubble"} size={22} /></span> : null}
                    <span className="conv-main">
                      <span className="conv-top">
                        <span className="title">{c.title || "Conversation"}</span>
                        <span className="conv-when">{whenLabel(c.updatedAt)}</span>
                      </span>
                      {c.preview ? <span className="conv-prev">{c.preview}</span> : null}
                      {from ? (
                        <span className="conv-from">{android ? null : <Icon name={from.icon} size={16} />}{from.text}</span>
                      ) : null}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        ) : null}
        {!android && convs && convs.length ? <p className="foot-note">Conversations sync across web, desktop and the extension.</p> : null}
        {android ? (
          <div className="fabs">
            <button className="fab ext" onClick={() => void openConv(null)}><Icon name="compose" size={22} />New chat</button>
            {onTalk ? <button className="fab" onClick={() => onTalk(null)}><Icon name="wave" size={24} /><span className="sr-only">Talk</span></button> : null}
          </div>
        ) : null}
      </main>
    )
  }

  const listed = convs?.find((c) => c.id === convId)
  const title = listed?.title || convTitle || (convId ? "Conversation" : "New conversation")
  const from = startedOn(listed?.surface ?? null)
  const back = () => { abort.current?.abort(); aloud.current?.(); setOpen(false); void loadConvs(query) }
  return (
    <main className="screen">
    <section className="detail convo" aria-labelledby="conversation-heading">
      <div className="detail-page">
        <div className="dnav cnav">
          <button className="nav-btn" onClick={back}><Icon name="back" size={24} /><span className="sr-only">Back to conversations</span></button>
          <div className="cnav-t">
            <h2 id="conversation-heading" tabIndex={-1} ref={heading}>{title}</h2>
            {from ? <p className="cnav-s">{from.text}</p> : null}
          </div>
          {convId && onTalk ? (
            <button className="nav-btn" disabled={busy} onClick={() => { abort.current?.abort(); onTalk({ id: convId, title }) }}>
              <Icon name="wave" size={22} /><span className="sr-only">Continue by talking</span>
            </button>
          ) : <span className="nav-sp" aria-hidden="true" />}
        </div>
        {offline}
        {notice ? <p role="status" className="note">{notice}</p> : null}
        <ul className="chat" aria-label="Messages" aria-live="polite">
          {msgs.map((m) => (
            <li key={m.id} className={m.role === "user" ? "msg user" : "msg ai"}>
              {m.role === "user" ? (
                <p className="bub"><span className="sr-only">You: </span>{m.text}</p>
              ) : (
                <>
                  <span className="ai-av" aria-hidden="true"><Mark size={16} /></span>
                  <div className="ai-body">
                    <span className="sr-only">Gravitre: </span>
                    {m.thinking ? <p className="dots" role="status"><i /><i /><i /><span className="sr-only">Thinking…</span></p> : null}
                    {m.text ? <p className="bub">{plainAnswer(m.text)}</p> : null}
                    {m.sources?.used.length ? <Sources used={m.sources.used} passage={api.passage} openPage={openPage} /> : null}
                    {m.pending ? <PendingCard task={m.pending} openApprovals={openApprovals} /> : null}
                    {m.error ? <p role="alert" className="note error">{m.error}</p> : null}
                  </div>
                </>
              )}
            </li>
          ))}
        </ul>
        <form className="composer" onSubmit={(e) => { e.preventDefault(); void send() }}>
          <label htmlFor="ask-draft" className="sr-only">Message</label>
          <textarea id="ask-draft" value={draft} onChange={(e) => setDraft(e.target.value)} rows={1} placeholder={android ? "Message Gravitre" : "Ask Gravitre"} />
          {busy ? (
            <button type="button" className="send stop" onClick={() => abort.current?.abort()}><Icon name="stop" size={20} /><span className="sr-only">Stop</span></button>
          ) : (
            <button type="submit" className="send" disabled={!draft.trim()}><Icon name="send" size={22} /><span className="sr-only">Send</span></button>
          )}
        </form>
      </div>
    </section>
    </main>
  )
}

/** What an answer used, each source opening at the text it read. */
function Sources({ used, passage, openPage }: { used: ContextSourceUsed[]; passage: Api["passage"]; openPage: (url: string) => void }) {
  const { sources, alsoUsed } = splitSources(used)
  return (
    <details className="src">
      <summary>{sources.length ? `Sources (${sources.length})` : `Also used (${alsoUsed.length})`}</summary>
      {sources.map((s, i) => <AnswerSource key={`${s.name}:${s.url ?? i}`} source={s} passage={passage} openPage={openPage} />)}
      {sources.length && alsoUsed.length ? <p className="muted">Also used</p> : null}
      {alsoUsed.map((s) => <AnswerSource key={`${s.kind}:${s.name}`} source={s} passage={passage} openPage={openPage} />)}
    </details>
  )
}

/** An answer without its formatting marks. The words, list items and web addresses all stay. */
export function plainAnswer(text: string): string {
  return text
    .replace(/\r\n/g, "\n")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^(\s*)[-*]\s+/gm, "$1• ")
    .replace(/\*\*([^*\n]+)\*\*/g, "$1")
    .replace(/`([^`\n]+)`/g, "$1")
    .replace(/\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g, "$1 ($2)")
}

/** Core's pending task: its title, status and steps, and the way to Approvals. Nothing here decides it. */
function PendingCard({ task, openApprovals }: { task: PendingTask; openApprovals: () => void }) {
  const shown = task.steps.slice(0, 2)
  const more = task.steps.length - shown.length
  return (
    <div className="d-card pend">
      <div className="pend-h">
        <p className="pend-t"><span className="sr-only">Waiting for approval: </span>{task.title}</p>
        <span className="pill wait risk-medium">Waiting</span>
      </div>
      {shown.length ? (
        <ul className="pend-steps">
          {shown.map((s, i) => <li key={i}>{s}</li>)}
          {more > 0 ? <li className="muted">+{more} more {more === 1 ? "step" : "steps"}</li> : null}
        </ul>
      ) : null}
      <button className="btn primary ink wide pend-go" onClick={openApprovals}>Review in Approvals</button>
    </div>
  )
}
