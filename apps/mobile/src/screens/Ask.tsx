import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react"
import type { Api, ChatStep, Conversation, PendingTask, Surface } from "@companion/api"
import { askFailure } from "@companion/ask-failure"
import { AnswerActions, AnswerError, AnswerSources, AnswerSteps, ChatIcon, FollowUps } from "@companion/chat-parts"
import { providerMark } from "@companion/brands"
import { clipboardAttachment, withAttachments, type Attachment } from "@companion/clipboard"
import { errorText } from "@companion/receipt"
import { readAloud } from "@companion/read-aloud"
import { RichText } from "@companion/rich-text"
import type { ContextSourcesSummary } from "@web/lib/context-sources"
import { onConnectivity, onResume } from "../lib/lifecycle"
import { currentPlatform } from "../lib/platform"
import { darkNow, onDark } from "../lib/theme"
import { AppLogo } from "../ui/app-logo"
import { Icon, Mark, type IconName } from "../ui/icons"

export const ASK_OFFLINE = "You're offline. Nothing was sent."
export const CLIPBOARD_BLOCKED = "Couldn't read the clipboard. Press and hold in the message box to paste instead."
/** What to start with. Choosing one sends it. */
export const ASK_STARTERS = [["What changed today?", "clock"], ["What needs me?", "shield"]] as const

type Msg = {
  id: string
  role: "user" | "assistant"
  text: string
  files?: Attachment[]
  thinking?: boolean
  /** Stopped by the person. Its work may have run, so asking again isn't offered. */
  stopped?: boolean
  status?: string
  steps?: ChatStep[]
  suggestions?: string[]
  /** Core's id for the answer. */
  saved?: string | null
  sources?: ContextSourcesSummary | null
  pending?: PendingTask | null
  error?: { title: string; message: string; again: boolean }
}

type Props = {
  api: Pick<Api, "conversations" | "messages" | "createConversation" | "chat" | "passage"> & Partial<Pick<Api, "voiceStatus" | "speak" | "goodAnswer">>
  stillCurrent: () => boolean
  /** Opens the Approvals tab, for an answer that is waiting on someone's approval. */
  openApprovals: () => void
  /** Opens a page an answer used, in the browser. */
  openPage?: (url: string) => void
  initiallyOnline?: boolean
  /** How many approvals wait in this workspace, when known. */
  waiting?: number | null
  /** Where app logos are served from. */
  appBase?: string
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
export function Ask({ api, stillCurrent, openApprovals, openPage = () => {}, initiallyOnline, waiting, appBase = "https://gravitre.app", onTalk, openAt, askFirst, onAsked }: Props) {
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
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [menu, setMenu] = useState(false)
  const [canSpeak, setCanSpeak] = useState(false)
  const [playing, setPlaying] = useState<string | null>(null)
  const [dark, setDark] = useState(darkNow)
  useEffect(() => onDark(() => setDark(darkNow())), [])
  const box = useRef<HTMLTextAreaElement | null>(null)
  const end = useRef<HTMLDivElement | null>(null)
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
  // Asked once there is an answer to read.
  const answered = msgs.some((m) => m.role === "assistant" && m.text)
  useEffect(() => {
    if (!answered || !api.speak) return
    let alive = true
    void api.voiceStatus?.().then((v) => alive && setCanSpeak(v.enabled)).catch(() => {})
    return () => { alive = false }
  }, [api, answered])
  // The box grows with what is typed, up to the height the styles allow.
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = "auto"
    el.style.height = `${el.scrollHeight}px`
  }, [draft, open])
  useEffect(() => { if (msgs.length) end.current?.scrollIntoView?.({ block: "end" }) }, [msgs])
  useEffect(() => { if (open) heading.current?.focus() }, [open, convId === null])

  const openConv = async (id: string | null, title: string | null = null) => {
    abort.current?.abort()
    aloud.current?.()
    setMenu(false)
    setAttachments([])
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

  const listen = (id: string, text: string) => {
    aloud.current?.()
    setPlaying(id)
    aloud.current = readAloud(api as Pick<Api, "speak">, text, () => setPlaying((p) => (p === id ? null : p)))
  }

  const attach = async () => {
    const found = await clipboardAttachment()
    if (found === "denied") setNotice(CLIPBOARD_BLOCKED)
    else if (!found) setNotice("The clipboard is empty.")
    else { setNotice(null); setAttachments((prev) => [...prev, found]) }
  }

  /** `again` asks a question once more; `instead` is the failed answer it takes the place of. */
  const send = async (said?: string, read = false, again?: { files: Attachment[]; instead?: string }) => {
    const text = (said ?? draft).trim()
    if (!text || busy) return
    if (!online) {
      setNotice(ASK_OFFLINE)
      return
    }
    setNotice(null)
    aloud.current?.()
    const files = again?.files ?? attachments
    if (!again) { setDraft(""); setAttachments([]) }
    setBusy(true)
    const failedAt = again?.instead ? msgs.findIndex((m) => m.id === again.instead) : -1
    const before = failedAt > 0 ? msgs.slice(0, failedAt - 1) : msgs
    const history = before.filter((m) => !m.thinking && !m.error && m.text).map((m) => ({ role: m.role, text: m.text }))
    const botId = mid()
    setMsgs([...before, { id: mid(), role: "user", text, files }, { id: botId, role: "assistant", text: "", thinking: true }])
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
        { history, message: withAttachments(text, files), conversationId: id, agentId: null, surface: null, spoken },
        { onText: (sofar) => patch({ text: sofar, thinking: false }), onStatus: (status) => patch({ status }), onSteps: (steps) => patch({ steps }) },
        ctl.signal,
      )
      patch({ text: result.text || (result.pendingTask ? "" : "Done."), thinking: false, sources: result.sources, pending: result.pendingTask, steps: result.steps, suggestions: result.suggestions, saved: result.messageId })
      if (spoken && stillCurrent() && !ctl.signal.aborted) listen(botId, result.text)
      if (stillCurrent()) void loadConvs(query)
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        if (stillCurrent()) setMsgs((prev) => prev.map((m) => (m.id === botId ? { ...m, thinking: false, text: m.text || "Stopped.", stopped: true } : m)))
      } else {
        patch({ thinking: false, error: askFailure(err, "Gravitre didn't take that message.") })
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
  const title = listed?.title || convTitle || (convId ? "Conversation" : "New chat")
  const from = startedOn(listed?.surface ?? null)
  const back = () => { abort.current?.abort(); aloud.current?.(); setOpen(false); void loadConvs(query) }
  const start = !msgs.length && !convId
  const talkHere = onTalk ? () => { abort.current?.abort(); onTalk(convId ? { id: convId, title } : null) } : null
  const talkLabel = convId ? "Continue by talking" : "Talk"
  const bar = (label: string, icon: Parameters<typeof ChatIcon>[0]["name"], run: () => void, extra = {}) => (
    <button type="button" className="gcm-nav-b" aria-label={label} onClick={run} {...extra}><ChatIcon name={icon} /></button>
  )
  return (
    <main className={`screen${dark ? " dark" : ""}`}>
    <section className="detail convo gc gcm" aria-labelledby="conversation-heading" data-android={android ? "" : undefined}>
      <div className="detail-page">
        <div className="gcm-nav">
          {bar("Back to conversations", android ? "arrowBack" : "back", back)}
          <h2 id="conversation-heading" tabIndex={-1} ref={heading}>{title}</h2>
          {start ? (talkHere ? bar("Talk", "wave", talkHere) : <span className="nav-sp" aria-hidden="true" />) : bar("New chat", "compose", () => void openConv(null))}
          {android ? bar("More", "more", () => setMenu(!menu), { "aria-haspopup": "menu", "aria-expanded": menu, "data-turn": "" }) : null}
          {menu ? (
            <>
              <div className="gcm-veil" onClick={() => setMenu(false)} />
              <div className="gcm-menu" role="menu" aria-label="More" onKeyDown={(e) => { if (e.key === "Escape") setMenu(false) }}>
                <button role="menuitem" onClick={() => void openConv(null)}>New chat</button>
                {talkHere ? <button role="menuitem" disabled={busy} onClick={talkHere}>{talkLabel}</button> : null}
                <button role="menuitem" onClick={() => { setMenu(false); back() }}>Search conversations</button>
              </div>
            </>
          ) : null}
        </div>
        {offline}
        {notice ? <p role="status" className="note">{notice}</p> : null}
        {start ? (
          <div className="gc-start">
            <span className="gc-mark"><Mark size={32} /></span>
            <h3>What can I do for you?</h3>
            {waiting ? <p className="ctx"><button type="button" onClick={openApprovals}>{waiting} {waiting === 1 ? "approval" : "approvals"} waiting</button></p> : null}
          </div>
        ) : (
          <ul className="gc-thread" aria-label="Messages" aria-live="polite">
            {from ? <li className="gc-day">{from.text}</li> : null}
            {msgs.map((m, i) => {
              if (m.role === "user")
                return (
                  <li key={m.id} className="gc-turn" data-role="user">
                    {m.files?.length ? <div className="gc-files">{m.files.map((f) => <span key={f.id} className="gc-file">{f.label}</span>)}</div> : null}
                    <p className="gc-u"><span className="sr-only">You: </span>{m.text}</p>
                  </li>
                )
              const last = i === msgs.length - 1
              const working = busy && last
              const question = msgs[i - 1]
              const again = last && !busy && question?.role === "user" ? question : null
              const now = m.thinking ? m.status || "Thinking…" : working && m.steps?.some((s) => s.state === "call") ? m.status || "Working…" : undefined
              const saved = m.saved
              return (
                <li key={m.id} className="gc-turn" data-role="assistant">
                  <span className="sr-only">Gravitre: </span>
                  <AnswerSteps steps={m.steps ?? []} now={now} waiting={Boolean(m.pending)} />
                  {m.text ? (
                    <div className="gc-a" onClick={(e) => {
                      // A link leaves the app through the phone's browser.
                      const link = (e.target as HTMLElement).closest("a")
                      if (!link) return
                      e.preventDefault()
                      openPage(link.href)
                    }}><RichText text={m.text} size={16.5} /></div>
                  ) : null}
                  {m.pending ? <PendingCard task={m.pending} openApprovals={openApprovals} /> : null}
                  {m.error ? <AnswerError title={m.error.title} message={m.error.message} retry={again && m.error.again ? () => void send(again.text, false, { files: again.files ?? [], instead: m.id }) : undefined} /> : null}
                  {m.text && !working ? (
                    <div className="gc-meta">
                      {m.sources ? <AnswerSources sources={m.sources} passage={api.passage} openPage={openPage} logo={(k, onWhite) => (providerMark(k) ? <AppLogo app={k} size={18} dark={dark && !onWhite} base={appBase} /> : <span className="gcm-doc"><ChatIcon name="doc" /></span>)} /> : null}
                      <AnswerActions
                        copy={() => navigator.clipboard.writeText(m.text)}
                        retry={again && !m.error && !m.stopped ? () => void send(again.text, false, { files: again.files ?? [] }) : undefined}
                        aloud={canSpeak ? { playing: playing === m.id, toggle: () => (playing === m.id ? aloud.current?.() : listen(m.id, m.text)) } : undefined}
                        good={saved && api.goodAnswer ? () => api.goodAnswer!(saved).then(() => undefined, (err) => { setNotice(errorText(err, "Couldn't save that")); throw err }) : undefined}
                      />
                    </div>
                  ) : null}
                  {last && !working && m.suggestions ? <FollowUps items={m.suggestions} ask={(t) => void send(t)} /> : null}
                </li>
              )
            })}
          </ul>
        )}
        <div className="gcm-dock">
          {start ? (
            <div className="gcm-chips">
              {ASK_STARTERS.map(([t, icon]) => <button key={t} type="button" className="gc-chip" onClick={() => void send(t)}><Icon name={icon} size={18} />{t}</button>)}
            </div>
          ) : null}
          <form className="gc-cmp" onSubmit={(e) => { e.preventDefault(); void send() }}>
            {attachments.length ? (
              <div className="gc-files">
                {attachments.map((a) => (
                  <span key={a.id} className="gc-file">{a.label}
                    <button type="button" aria-label={`Remove ${a.label}`} onClick={() => setAttachments((prev) => prev.filter((x) => x.id !== a.id))}><Icon name="x" size={16} /></button>
                  </span>
                ))}
              </div>
            ) : null}
            <div className="gcm-row">
              <button type="button" className="gc-tb" aria-label="Add from clipboard" onClick={() => void attach()}><ChatIcon name="plus" /></button>
              <label htmlFor="ask-draft" className="sr-only">Message</label>
              <textarea id="ask-draft" ref={box} value={draft} onChange={(e) => setDraft(e.target.value)} rows={1} placeholder={busy ? "Add to the request…" : "Ask Gravitre"} />
              {!start && !busy && !draft.trim() && talkHere ? <button type="button" className="gc-tb" onClick={talkHere}><ChatIcon name="wave" /><span className="sr-only">{talkLabel}</span></button> : null}
              {busy ? (
                <button type="button" className="gc-go" data-kind="stop" onClick={() => abort.current?.abort()}><Icon name="stop" size={18} /><span className="sr-only">Stop</span></button>
              ) : (
                <button type="submit" className="gc-go" disabled={!draft.trim()}><ChatIcon name="up" strokeWidth={2.2} /><span className="sr-only">Send</span></button>
              )}
            </div>
          </form>
        </div>
        <div ref={end} />
      </div>
    </section>
    </main>
  )
}

/** Core's pending task: its title, status and steps, and the way to Approvals. Nothing here decides it: approving on a phone asks for its lock first. */
function PendingCard({ task, openApprovals }: { task: PendingTask; openApprovals: () => void }) {
  const shown = task.steps.slice(0, 2)
  const more = task.steps.length - shown.length
  return (
    <div className="gc-ok">
      <div className="gc-ok-h">
        <span className="ic"><Icon name="shield" size={18} /></span>
        <div><p><span className="sr-only">Waiting for approval: </span>{task.title}</p></div>
        <span className="gc-pill">Needs approval</span>
      </div>
      <div className="gc-ok-b">
        {shown.length ? (
          <ul>
            {shown.map((s, i) => <li key={i}>{s}</li>)}
            {more > 0 ? <li>+{more} more {more === 1 ? "step" : "steps"}</li> : null}
          </ul>
        ) : null}
      </div>
      <div className="gc-ok-f">
        <button type="button" className="gc-btn" data-kind="main" onClick={openApprovals}>Review in Approvals</button>
        <span className="note">Nothing changes until it’s approved</span>
      </div>
    </div>
  )
}
