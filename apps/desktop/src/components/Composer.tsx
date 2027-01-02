import { useLayoutEffect, useRef, type ReactNode } from "react"
import { useStore } from "../store"
import { identityOf } from "../lib/identity"
import { AgentAvatar, Icon, ChatMark } from "../ui"
import { ChatIcon } from "../lib/chat-parts"
import type { Attachment } from "../lib/clipboard"

/** The agent chip: who answers. Gravitre (no agent) routes to the right one. `chat` is how it looks in a message box. */
export function AgentChip({ chat = false }: { chat?: boolean }) {
  const { agents, agentId, setAgentId } = useStore()
  const id = identityOf(agents, null, agentId || null)
  return (
    <span className={chat ? "gc-tb gc-who" : "chip"} style={chat ? undefined : { position: "relative", paddingRight: 8 }}>
      {chat && !agentId ? <ChatMark size={18} /> : <AgentAvatar id={id} size={18} />}
      <span className="nm">{id.name}</span>
      {chat ? <ChatIcon name="down" /> : null}
      <label className="sr" htmlFor="agent-pick">
        Agent
      </label>
      <select
        id="agent-pick"
        value={agentId}
        onChange={(e) => setAgentId(e.target.value)}
        style={{ position: "absolute", inset: 0, opacity: 0, cursor: "pointer" }}
      >
        <option value="">Gravitre</option>
        {agents.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name}
            {a.department || a.role ? ` · ${a.department || a.role}` : ""}
          </option>
        ))}
      </select>
    </span>
  )
}

export function Composer({
  value,
  onChange,
  onSend,
  placeholder,
  busy,
  onStop,
  onVoice,
  attachments = [],
  onAttach,
  onRemove,
  leading,
  autoFocus,
  id = "composer",
}: {
  value: string
  onChange: (v: string) => void
  onSend: () => void
  placeholder: string
  busy?: boolean
  onStop?: () => void
  onVoice: () => void
  attachments?: Attachment[]
  onAttach?: () => void
  onRemove?: (id: string) => void
  leading?: ReactNode
  autoFocus?: boolean
  id?: string
}) {
  const ref = useRef<HTMLTextAreaElement>(null)
  // Grows with what is typed, up to the height the styles allow.
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = "auto"
    el.style.height = `${el.scrollHeight}px`
  }, [value])
  return (
    <div className="gc-cmp" onClick={() => ref.current?.focus()}>
      {attachments.length ? (
        <div className="gc-files">
          {attachments.map((a) => (
            <span key={a.id} className="gc-file">
              <Icon name={a.icon} size={13} />
              {a.label}
              {onRemove ? (
                <button type="button" aria-label={`Remove ${a.label}`} onClick={() => onRemove(a.id)}>
                  <Icon name="x" size={12} />
                </button>
              ) : null}
            </span>
          ))}
        </div>
      ) : null}
      <label htmlFor={id} className="sr">
        {placeholder}
      </label>
      <textarea
        id={id}
        ref={ref}
        rows={1}
        autoFocus={autoFocus}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault()
            if (!busy) onSend()
          }
          if (e.key === "Escape" && busy && onStop) {
            e.preventDefault()
            onStop()
          }
        }}
      />
      <div className="gc-cmp-r" onClick={(e) => e.stopPropagation()}>
        {onAttach ? (
          <button type="button" className="gc-tb" aria-label="Attach clipboard" title="Attach clipboard" onClick={onAttach}>
            <ChatIcon name="plus" />
          </button>
        ) : null}
        {leading}
        <span style={{ flex: 1 }} />
        <button type="button" className="gc-tb gc-wave" aria-label="Talk" title="Talk" onClick={onVoice}>
          <ChatIcon name="wave" />
        </button>
        {busy && onStop ? (
          <button type="button" className="gc-go" data-kind="stop" aria-label="Stop" title="Stop (Esc)" onClick={onStop}>
            <Icon name="stop" size={14} style={{ fill: "currentColor" }} />
          </button>
        ) : (
          <button type="button" className="gc-go" aria-label="Send" title="Send" disabled={busy || !value.trim()} onClick={onSend}>
            <ChatIcon name="up" strokeWidth={2.2} />
          </button>
        )}
      </div>
    </div>
  )
}
