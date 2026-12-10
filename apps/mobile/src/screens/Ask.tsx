import { useCallback, useEffect, useRef, useState } from "react"
import type { Api, Conversation, PendingTask } from "@companion/api"
import { approvalOutcomeUnknown, errorText } from "@companion/receipt"
import { onConnectivity, onResume } from "../lib/lifecycle"

export const ASK_OFFLINE = "You're offline. Nothing was sent."
/** No answer came back: the message may have reached Gravitre, and may have started work. */
export const ASK_UNCONFIRMED =
  "The answer didn't come through, and Gravitre may still have received your message. Check this conversation and Approvals before asking again."

type Msg = { id: string; role: "user" | "assistant"; text: string; thinking?: boolean; pending?: PendingTask | null; error?: string }

type Props = {
  api: Pick<Api, "conversations" | "messages" | "createConversation" | "chat">
  stillCurrent: () => boolean
  /** Opens the Approvals tab, for an answer that is waiting on someone's approval. */
  openApprovals: () => void
  initiallyOnline?: boolean
  /** Continues this conversation in Talk. */
  onTalk?: (conversation: { id: string; title: string }) => void
}

let seq = 0
const mid = () => `m${Date.now()}-${seq++}`

/**
 * Nexus on the phone: the signed-in workspace's conversations, and asking in them. A message is
 * sent once: nothing is resent on its own, and when no answer comes back the screen says it may
 * have arrived instead of offering to send it again. Answers for a workspace the phone has left
 * are dropped.
 */
export function Ask({ api, stillCurrent, openApprovals, initiallyOnline, onTalk }: Props) {
  const [convs, setConvs] = useState<Conversation[] | null>(null)
  const [listError, setListError] = useState<string | null>(null)
  const [convId, setConvId] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [draft, setDraft] = useState("")
  const [busy, setBusy] = useState(false)
  const [online, setOnline] = useState(initiallyOnline ?? navigator.onLine)
  const [notice, setNotice] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)

  const loadConvs = useCallback(async () => {
    try {
      const rows = await api.conversations()
      if (!stillCurrent()) return
      setConvs(rows)
      setListError(null)
    } catch (err) {
      if (stillCurrent()) setListError(errorText(err, "Couldn't load conversations"))
    }
  }, [api, stillCurrent])

  useEffect(() => { void loadConvs() }, [loadConvs])
  useEffect(() => onResume(() => void loadConvs()), [loadConvs])
  useEffect(() => onConnectivity(setOnline), [])
  useEffect(() => () => abort.current?.abort(), [])

  const openConv = async (id: string | null) => {
    abort.current?.abort()
    setConvId(id)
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

  const send = async () => {
    const text = draft.trim()
    if (!text || busy) return
    if (!online) {
      setNotice(ASK_OFFLINE)
      return
    }
    setNotice(null)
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
      if (!id) {
        // No surface yet: Core accepts "mobile" from 5a254420d, but the phone opts in only after its migration is applied and that API is released.
        const conv = await api.createConversation(text, null)
        if (!stillCurrent()) return
        id = conv.id
        setConvId(conv.id)
      }
      const result = await api.chat(
        { history, message: text, conversationId: id, agentId: null, surface: null },
        { onText: (sofar) => patch({ text: sofar, thinking: false }) },
        ctl.signal,
      )
      patch({ text: result.text || (result.pendingTask ? "" : "Done."), thinking: false, pending: result.pendingTask })
      if (stillCurrent()) void loadConvs()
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
      <main className="screen">
        <h1>Ask</h1>
        {offline}
        <button className="btn primary" onClick={() => void openConv(null)}>New conversation</button>
        {listError ? (
          <div role="alert" className="note error">
            <p>{listError}</p>
            <button className="btn secondary" onClick={() => void loadConvs()}>Try again</button>
          </div>
        ) : null}
        {convs === null && !listError ? <p className="muted">Loading…</p> : null}
        {convs && convs.length === 0 ? <p className="muted">No conversations yet. Ask Gravitre anything about this workspace.</p> : null}
        {convs && convs.length ? (
          <ul className="list" aria-label="Conversations">
            {convs.map((c) => (
              <li key={c.id}>
                <button className="conv" onClick={() => void openConv(c.id)}>
                  <span className="title">{c.title || "Conversation"}</span>
                  {c.preview ? <span className="muted">{c.preview}</span> : null}
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </main>
    )
  }

  const title = convs?.find((c) => c.id === convId)?.title || (convId ? "Conversation" : "New conversation")
  return (
    <main className="screen">
      <button className="btn secondary" onClick={() => { abort.current?.abort(); setOpen(false); void loadConvs() }}>Back</button>
      <h1>{title}</h1>
      {convId && onTalk ? (
        <button className="btn secondary" disabled={busy} onClick={() => { abort.current?.abort(); onTalk({ id: convId, title }) }}>
          Continue by talking
        </button>
      ) : null}
      {offline}
      {notice ? <p role="status" className="note">{notice}</p> : null}
      <ul className="list" aria-label="Messages" aria-live="polite">
        {msgs.map((m) => (
          <li key={m.id} className={m.role === "user" ? "msg user" : "msg"}>
            {m.thinking ? <p className="muted">Thinking…</p> : null}
            {m.text ? <p>{m.text}</p> : null}
            {m.pending ? (
              <div className="note">
                <p>Waiting for approval: {m.pending.title}</p>
                <button className="btn secondary" onClick={openApprovals}>Open Approvals</button>
              </div>
            ) : null}
            {m.error ? <p role="alert" className="note error">{m.error}</p> : null}
          </li>
        ))}
      </ul>
      <form className="composer" onSubmit={(e) => { e.preventDefault(); void send() }}>
        <label htmlFor="ask-draft" className="sr-only">Message</label>
        <textarea id="ask-draft" value={draft} onChange={(e) => setDraft(e.target.value)} rows={2} placeholder="Ask Gravitre…" />
        {busy ? (
          <button type="button" className="btn secondary" onClick={() => abort.current?.abort()}>Stop</button>
        ) : (
          <button type="submit" className="btn primary" disabled={!draft.trim()}>Send</button>
        )}
      </form>
    </main>
  )
}
