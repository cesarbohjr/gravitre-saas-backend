import { useCallback, useEffect, useRef, useState } from "react"
import { firstName, greeting } from "@web/lib/chat-steps"
import type { ContextSourcesSummary } from "@web/lib/context-sources"
import { useStore } from "../store"
import { Icon, ChatMark, SourceLogo } from "../ui"
import { clock, dayLabel } from "../lib/model"
import { identityOf } from "../lib/identity"
import type { ChatStep, Conversation, PendingTask } from "../lib/api"
import { AnswerActions, AnswerError, AnswerSources, AnswerSteps, ChatIcon, FollowUps } from "../lib/chat-parts"
import { RichText } from "../lib/rich-text"
import { AgentChip, Composer } from "../components/Composer"
import { clipboardAttachment, withAttachments, type Attachment } from "../lib/clipboard"
import { ChatApproval, PendingCard } from "../components/ChatApproval"
import { ChatSidebar, SURFACE } from "../components/ChatSidebar"
import { Rail, useTight } from "../components/Rail"
import { STARTERS } from "./Home"
import { useAgentName, VoiceStage } from "./Voice"
import { askFailure } from "../lib/ask-failure"
import { readAloud } from "../lib/read-aloud"
import { errorText } from "../lib/receipt"

type Msg = {
  id: string
  role: "user" | "assistant"
  text: string
  at?: string
  /** What went with the question. */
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

let seq = 0
const mid = () => `m${Date.now()}-${seq++}`

function startedLine(c: Conversation | undefined): string {
  if (!c) return ""
  const where = c.surface ? SURFACE[c.surface].started : "Started"
  const d = dayLabel(c.createdAt)
  return `${where} · ${d === "Today" ? "today" : d === "Yesterday" ? "yesterday" : d} ${clock(c.createdAt)}`
}

export function Ask() {
  const { api, nav, go, agents, agentId: chosenAgentId, toast, web, refresh, approvals, holding, scopeCheck, me, session } = useStore()
  const agent = useAgentName()
  const agentId = identityOf(agents, agent, chosenAgentId || null)
  const [convs, setConvs] = useState<Conversation[]>([])
  const [convsError, setConvsError] = useState<string | null>(null)
  const [q, setQ] = useState("")
  const [convId, setConvId] = useState<string | null>(nav.select ?? null)
  const [msgs, setMsgs] = useState<Msg[]>([])
  // Read by Voice at the moment it sends, so it always gets the latest messages.
  const msgsRef = useRef(msgs)
  msgsRef.current = msgs
  const [loadingMsgs, setLoadingMsgs] = useState(false)
  const [draft, setDraft] = useState("")
  const [busy, setBusy] = useState(false)
  const tight = useTight()
  // In a narrow window the sidebar starts hidden and opens over the conversation.
  const [side, setSide] = useState(!tight)
  useEffect(() => setSide(!tight), [tight])
  const [searching, setSearching] = useState(false)
  const [menu, setMenu] = useState(false)
  const [voice, setVoice] = useState(false)
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [playing, setPlaying] = useState<string | null>(null)
  const [canSpeak, setCanSpeak] = useState(false)
  const scroller = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const abort = useRef<AbortController | null>(null)
  const sentInitial = useRef<string | null>(null)
  const aloud = useRef<(() => void) | null>(null)
  useEffect(() => () => aloud.current?.(), [])
  useEffect(() => {
    let alive = true
    api.voiceStatus().then((v) => alive && setCanSpeak(v.enabled)).catch(() => {})
    return () => {
      alive = false
    }
  }, [api])

  const loadConvs = useCallback(
    async (term = q) => {
      try {
        setConvs(await api.conversations(term))
        setConvsError(null)
      } catch (err) {
        setConvsError(errorText(err, "Couldn't load conversations"))
      }
    },
    [api, q],
  )

  useEffect(() => {
    const t = window.setTimeout(() => void loadConvs(q), q ? 250 : 0)
    return () => window.clearTimeout(t)
  }, [q, loadConvs])

  // ⌘F searches conversations.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "f") {
        e.preventDefault()
        setSide(true)
        setSearching(true)
        search.current?.focus()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])

  // Opening a stored conversation loads its history; a new one starts empty.
  const openConv = useCallback(
    async (id: string | null) => {
      abort.current?.abort()
      aloud.current?.()
      setConvId(id)
      setVoice(false)
      setMenu(false)
      if (!id) {
        setMsgs([])
        return
      }
      setLoadingMsgs(true)
      try {
        const rows = await api.messages(id)
        setMsgs(rows.map((m) => ({ id: m.id || mid(), role: m.role, text: m.content, at: m.createdAt })))
      } catch (err) {
        toast(errorText(err, "Couldn't load the conversation"), "error")
      } finally {
        setLoadingMsgs(false)
      }
    },
    [api, toast],
  )

  useEffect(() => {
    if (nav.select) void openConv(nav.select)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nav.select])

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight })
  }, [msgs])

  const listen = useCallback(
    (id: string, text: string) => {
      aloud.current?.()
      setPlaying(id)
      aloud.current = readAloud(api, text, () => setPlaying((p) => (p === id ? null : p)))
    },
    [api],
  )

  const send = useCallback(
    async (text: string, opts: { fresh?: boolean; aloud?: boolean; files?: Attachment[]; instead?: string } = {}) => {
      const t = text.trim()
      if (!t || busy) return
      const files = opts.files ?? (opts.fresh ? [] : attachments)
      const message = withAttachments(t, files)
      aloud.current?.()
      if (!opts.files) {
        setDraft("")
        setAttachments([])
      }
      setBusy(true)
      let id = opts.fresh ? null : convId
      // Trying a failed question again takes the place of the failed one.
      const failedAt = opts.instead ? msgs.findIndex((m) => m.id === opts.instead) : -1
      const before = opts.fresh ? [] : failedAt > 0 ? msgs.slice(0, failedAt - 1) : msgs
      const history = before.filter((m) => !m.thinking && !m.error && m.text).map((m) => ({ role: m.role, text: m.text }))
      const botId = mid()
      const now = new Date().toISOString()
      setMsgs([...before, { id: mid(), role: "user", text: t, at: now, files }, { id: botId, role: "assistant", text: "", thinking: true, at: now }])
      const patch = (p: Partial<Msg>) => setMsgs((prev) => prev.map((m) => (m.id === botId ? { ...m, ...p } : m)))
      const ctl = new AbortController()
      abort.current = ctl
      // Requests go out with the session current when sent: after a switch, a message whose
      // conversation was still being started stays unsent rather than being asked in the next workspace.
      const inScope = scopeCheck()
      try {
        const spoken = Boolean(opts.aloud) && (await api.voiceStatus().catch(() => null))?.enabled === true
        if (!inScope()) return
        if (!id) {
          const conv = await api.createConversation(t)
          if (!inScope()) return
          id = conv.id
          setConvId(conv.id)
          setConvs((prev) => [conv, ...prev.filter((c) => c.id !== conv.id)])
        }
        const result = await api.chat(
          { history, message, conversationId: id, agentId: chosenAgentId || null, spoken },
          {
            onText: (sofar) => patch({ text: sofar, thinking: false }),
            onStatus: (status) => patch({ status }),
            onSteps: (steps) => patch({ steps }),
          },
          ctl.signal,
        )
        patch({ text: result.text || (result.pendingTask ? "" : "Done."), thinking: false, sources: result.sources, pending: result.pendingTask, steps: result.steps, suggestions: result.suggestions, saved: result.messageId })
        if (spoken && inScope() && !ctl.signal.aborted) listen(botId, result.text)
        if (result.pendingTask) void refresh("approvals")
        void loadConvs()
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          setMsgs((prev) => prev.map((m) => (m.id === botId ? { ...m, thinking: false, text: m.text || "Stopped.", stopped: true } : m)))
        } else {
          patch({ thinking: false, error: askFailure(err, "The answer didn't come through.") })
        }
      } finally {
        if (abort.current === ctl) abort.current = null
        setBusy(false)
      }
    },
    [api, attachments, busy, convId, listen, loadConvs, msgs, chosenAgentId, refresh, scopeCheck],
  )

  // Asked from Home, the command bar or Quick Ask: start a new conversation with it.
  useEffect(() => {
    if (nav.ask && sentInitial.current !== nav.ask) {
      sentInitial.current = nav.ask
      void send(nav.ask, { fresh: true, aloud: nav.aloud })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nav.ask])

  const attach = async () => {
    const a = await clipboardAttachment()
    if (a === "denied") toast("Gravitre couldn't read the clipboard.", "error")
    else if (!a) toast("The clipboard is empty.", "error")
    else setAttachments((prev) => [...prev, a])
  }

  const conv = convs.find((c) => c.id === convId)
  const title = conv?.title || (convId ? "Conversation" : "New chat")
  const lastText = [...msgs].reverse().find((m) => m.text && !m.thinking)?.text || ""
  const related = convId ? approvals.data.filter((a) => a.context.conversationId === convId && !holding.has(a.id)) : []
  const lastPending = [...msgs].reverse().find((m) => m.pending)?.id ?? null
  // Once the request itself was here, it is what says whether anything still waits.
  const [arrived, setArrived] = useState<string | null>(null)
  useEffect(() => {
    if (related.length && lastPending) setArrived(lastPending)
  }, [related.length, lastPending])
  const empty = !loadingMsgs && msgs.length === 0 && !related.length
  const name = firstName(me?.name || "", me?.email)
  const workspace = me?.organizations.find((o) => o.id === session.orgId)?.name
  const hello = chosenAgentId ? `What should ${agent} work on?` : `${greeting(new Date().getHours())}${name ? `, ${name}` : ""}. What can I do for you?`
  const startNew = () => void openConv(null)
  const closeMenu = (run: () => void) => () => {
    setMenu(false)
    run()
  }

  const composer = (
    <Composer
      id="ask-in"
      autoFocus
      value={draft}
      onChange={setDraft}
      onSend={() => void send(draft)}
      placeholder={busy ? "Add to the request, or press Esc to stop" : chosenAgentId ? `Ask ${agent}` : "Ask Gravitre anything"}
      busy={busy}
      onStop={() => abort.current?.abort()}
      onVoice={() => setVoice(true)}
      attachments={attachments}
      onAttach={() => void attach()}
      onRemove={(id) => setAttachments((prev) => prev.filter((a) => a.id !== id))}
      leading={<AgentChip chat />}
    />
  )

  return (
    <div className="gcd gc fade">
      {side && tight ? <div className="gcd-veil" onClick={() => setSide(false)} /> : null}
      {side ? (
        <ChatSidebar
          list={convs}
          error={convsError}
          current={convId}
          open={(id) => {
            if (tight) setSide(false)
            void openConv(id)
          }}
          onNew={() => {
            if (tight) setSide(false)
            startNew()
          }}
          onHide={() => setSide(false)}
          query={q}
          onQuery={setQ}
          searching={searching}
          onSearching={(on) => {
            setSearching(on)
            if (!on) setQ("")
          }}
          searchRef={search}
        />
      ) : null}
      {side && !tight ? null : <Rail onExpand={() => setSide(true)} />}
      <section className="gcd-main" aria-label="Conversation">
        <header className="gcd-head">
          <h1 className="ell">{title}</h1>
          <div className="gc-acts">
            <button type="button" className="gc-ico" aria-label="Continue on web" title="Continue on web" onClick={() => web(convId ? `/ai?c=${encodeURIComponent(convId)}` : "/ai")}>
              <ChatIcon name="arrow" />
            </button>
            <button type="button" className="gc-ico" aria-label="More" title="More" aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>
              <ChatIcon name="more" />
            </button>
          </div>
          {menu ? (
            <>
              <div style={{ position: "fixed", inset: 0, zIndex: 40 }} onClick={() => setMenu(false)} />
              <div className="pop gcd-menu" role="menu" aria-label="More" onKeyDown={(e) => e.key === "Escape" && setMenu(false)}>
                {conv ? <p className="gc-note">{startedLine(conv)}</p> : null}
                <p className="gc-note">Answered by {agent} · {agentId.dept.label}</p>
                <button type="button" className="mi" role="menuitem" onClick={closeMenu(startNew)}>New chat</button>
                <button type="button" className="mi" role="menuitem" onClick={closeMenu(() => { setSide(true); setSearching(true) })}>Search conversations</button>
                <button type="button" className="mi" role="menuitem" onClick={closeMenu(() => setVoice(true))}>Continue by talking</button>
                <button type="button" className="mi" role="menuitem" onClick={closeMenu(() => web("/ai/help/context"))}>How Gravitre uses your context ↗</button>
              </div>
            </>
          ) : null}
        </header>
        {voice ? (
          <VoiceStage
            conversationId={convId}
            history={() => msgsRef.current.filter((m) => !m.thinking && !m.error && m.text).map((m) => ({ role: m.role, text: m.text }))}
            lastLine={lastText}
            onConversation={(id) => {
              setConvId(id)
              void loadConvs()
            }}
            onTurn={(turn) => setMsgs((prev) => [...prev, { id: mid(), role: turn.who === "you" ? "user" : "assistant", text: turn.text, at: turn.at }])}
            onClose={() => setVoice(false)}
          />
        ) : empty ? (
          <div ref={scroller} className="gcd-start">
            <div className="gc-start">
              <ChatMark />
              <h2>{hello}</h2>
              <p className="ctx">
                {workspace ? `In ${workspace}` : null}
                {approvals.data.length ? (
                  <>
                    {workspace ? " · " : null}
                    <button type="button" onClick={() => go("appr")}>{approvals.data.length} {approvals.data.length === 1 ? "approval" : "approvals"} waiting</button>
                  </>
                ) : null}
              </p>
            </div>
            <div className="gc-col" style={{ marginTop: 26 }}>
              {composer}
              <div className="gc-chips">
                {STARTERS.slice(0, 3).map((t, i) => (
                  <button key={t} type="button" className="gc-chip" onClick={() => void send(t)}>
                    <Icon name={(["clock", "appr", "alert"] as const)[i]} />
                    {t}
                  </button>
                ))}
              </div>
              <p className="gc-fine">{agent} asks before changing anything.</p>
            </div>
          </div>
        ) : (
          <>
            <div ref={scroller} aria-live="polite" className="gc-scroll gcd-scroll">
              <div className="gc-col gc-thread">
                {loadingMsgs ? <span className="gc-note">Loading the conversation…</span> : null}
                {msgs.map((m, i) => {
                  if (m.role === "user")
                    return (
                      <div key={m.id} className="gc-turn" data-role="user">
                        {m.files?.length ? <div className="gc-files">{m.files.map((f) => <span key={f.id} className="gc-file"><Icon name={f.icon} size={13} />{f.label}</span>)}</div> : null}
                        <div className="gc-u" title={m.at ? clock(m.at) : undefined} style={{ whiteSpace: "pre-wrap" }}>{m.text}</div>
                      </div>
                    )
                  const last = i === msgs.length - 1
                  const working = busy && last
                  const question = msgs[i - 1]
                  const again = last && !busy && question?.role === "user" ? question : null
                  const now = m.thinking ? m.status || "Checking your sources" : working && m.steps?.some((s) => s.state === "call") ? m.status || "Working" : undefined
                  const answerId = m.saved
                  return (
                    <div key={m.id} className="gc-turn fade" data-role="assistant">
                      <AnswerSteps steps={m.steps ?? []} now={now} waiting={Boolean(m.pending)} />
                      {m.text ? <div className="gc-a"><RichText text={m.text} /></div> : null}
                      {m.pending && !(m.id === lastPending && (related.length || arrived === m.id)) ? <PendingCard task={m.pending} /> : null}
                      {m.error ? <AnswerError title={m.error.title} message={m.error.message} retry={again && m.error.again ? () => void send(again.text, { files: again.files ?? [], instead: m.id }) : undefined} /> : null}
                      {m.text && !working ? (
                        <div className="gc-meta">
                          {m.sources ? <AnswerSources sources={m.sources} passage={api.passage} openPage={web} logo={(k, onWhite) => <SourceLogo kind={k} onWhite={onWhite} />} /> : null}
                          <AnswerActions
                            copy={() => navigator.clipboard.writeText(m.text)}
                            retry={again && !m.error && !m.stopped ? () => void send(again.text, { files: again.files ?? [] }) : undefined}
                            aloud={canSpeak ? { playing: playing === m.id, toggle: () => (playing === m.id ? aloud.current?.() : listen(m.id, m.text)) } : undefined}
                            good={answerId ? () => api.goodAnswer(answerId).catch((err) => { toast(errorText(err, "Couldn't save that"), "error"); throw err }) : undefined}
                          />
                          <span className="gc-when">{agent}{m.at ? ` · ${clock(m.at)}` : ""}</span>
                        </div>
                      ) : null}
                      {last && !working && m.suggestions ? <FollowUps items={m.suggestions} ask={(t) => void send(t)} /> : null}
                    </div>
                  )
                })}
                {related.map((a) => <ChatApproval key={a.id} request={a} />)}
              </div>
            </div>
            <div className="gc-dock">
              <div className="gc-col">
                {composer}
                <p className="gc-fine">{agent} asks before changing anything.</p>
              </div>
            </div>
          </>
        )}
      </section>
    </div>
  )
}
