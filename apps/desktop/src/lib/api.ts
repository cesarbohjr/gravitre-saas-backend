import { normalizeApprovals, type Approval } from "@web/components/approvals/decision-queue/model"
import type { BriefingSweep } from "@web/components/briefing/briefing-model"
import type { BriefingAnswer } from "@web/components/briefing/use-briefing"
import { personName } from "@web/lib/display-names"
import { safeLink, type LinkScope } from "./links"
import type { InboxRow } from "./inbox"
import { answerSources, SOURCE_TOOLS, type ContextSourcesSummary } from "@web/lib/context-sources"
import type { ToolInvocation } from "@web/lib/chat-steps"
import type { DesktopSession } from "./session"
import { BUILD_PROFILE } from "./profile"

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

/** Core started answering and then said why it stopped. */
export class StreamError extends ApiError {}

/** Thrown when the session can't be renewed; the app returns to sign-in. */
export class SignedOutError extends ApiError {}

export class DesktopSessionChangedError extends Error {
  constructor() { super("Your desktop session changed. Review the action again.") }
}

type SessionStore = {
  get: () => DesktopSession | null
  set: (session: DesktopSession | null) => void
}

async function detailOf(res: Response, fallback: string): Promise<string> {
  const body = (await res.json().catch(() => null)) as { detail?: unknown; message?: unknown } | null
  const detail = body?.detail ?? body?.message
  if (typeof detail === "string" && detail.trim()) return detail
  if (Array.isArray(detail) && detail.length) return fallback
  // Core's structured refusals, e.g. { code, reason, message } for an ineligible Objective reviewer.
  if (detail && typeof detail === "object") {
    const message = (detail as { message?: unknown }).message
    if (typeof message === "string" && message.trim()) return message
  }
  return fallback
}

export type Me = {
  userId: string
  email: string
  name: string
  role: string | null
  orgId: string | null
  organizations: { id: string; name: string; role: string | null }[]
}

/** Where a conversation started. Core accepts "mobile" from 5a254420d (API + migration); reading it is safe
 * everywhere, but the phone only starts sending it once that migration is applied and the API released. */
export type Surface = "web" | "desktop" | "extension" | "voice" | "mobile"

export type Conversation = {
  id: string
  title: string
  preview: string | null
  updatedAt: string
  createdAt: string
  messageCount: number
  /** Where the conversation was started; null for conversations from before this was recorded. */
  surface: Surface | null
}

export type StoredMessage = { id: string; role: "user" | "assistant"; content: string; createdAt: string }

export type AgentJob = {
  jobId: string
  kind: string
  status: string
  result: Record<string, unknown> | null
  error: string | null
  createdAt: string
  finishedAt: string | null
}

export type ActivityEvent = {
  id: string
  source: string | null
  event_type: string | null
  title: string | null
  body: string | null
  status: string | null
  entity_type: string | null
  entity_id: string | null
  url: string | null
  integration: string | null
  metadata: Record<string, unknown> | null
  created_at: string | null
}

export type Agent = { id: string; name: string; role: string | null; status: string | null; department: string | null }

export type PendingTask = {
  title: string
  status: string
  steps: string[]
}

/** One step behind an answer, as Core reported it. */
export type ChatStep = ToolInvocation

export type ChatEvents = {
  onText?: (text: string) => void
  onSteps?: (steps: ChatStep[]) => void
  onStatus?: (status: string) => void
}

export type ChatResult = {
  text: string
  sources: ContextSourcesSummary | null
  pendingTask: PendingTask | null
  steps: ChatStep[]
  /** What to ask next, as Gravitre suggested it. */
  suggestions: string[]
  /** Core's own id for the answer: what "Good answer" is saved against. */
  messageId: string | null
}

export type ChatTurn = { role: "user" | "assistant"; text: string }

function str(value: unknown): string {
  return typeof value === "string" ? value.trim() : ""
}

function surfaceOf(value: unknown): Surface | null {
  const s = str(value).toLowerCase()
  return s === "web" || s === "desktop" || s === "extension" || s === "voice" || s === "mobile" ? s : null
}

function toConversation(c: Record<string, unknown>, fallbackTitle = "New conversation"): Conversation {
  return {
    id: str(c.id),
    title: str(c.title) || fallbackTitle,
    preview: str(c.preview) || null,
    updatedAt: str(c.updated_at) || str(c.created_at),
    createdAt: str(c.created_at) || str(c.updated_at),
    messageCount: Number(c.message_count) || 0,
    surface: surfaceOf(c.surface),
  }
}

function pendingTaskOf(value: unknown): PendingTask | null {
  if (!value || typeof value !== "object") return null
  const row = value as Record<string, unknown>
  const status = str(row.status).toLowerCase()
  if (status && !["pending", "pending_approval", "awaiting_approval", "awaiting_confirmation", "staged"].includes(status)) {
    return null
  }
  const params = (row.params && typeof row.params === "object" ? row.params : {}) as Record<string, unknown>
  const steps = Array.isArray(params.steps)
    ? params.steps
        .map((step) => {
          if (typeof step === "string") return step.trim()
          if (step && typeof step === "object") {
            const s = step as Record<string, unknown>
            return str(s.description) || str(s.title) || str(s.text) || str(s.action)
          }
          return ""
        })
        .filter(Boolean)
    : []
  const title = str(row.title) || str(row.summary) || str(row.description) || str(params.title) || "Action waiting for approval"
  return { title, status: status || "pending", steps }
}

/** Reads the assistant's AI SDK stream: text deltas plus the data-intelligence record. */
async function readChatStream(res: Response, events: ChatEvents): Promise<ChatResult> {
  const out: ChatResult = { text: "", sources: null, pendingTask: null, steps: [], suggestions: [], messageId: null }
  if (!res.body) return out
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ""
  let record: unknown = null
  const handle = (block: string) => {
    const data = block
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trim())
      .join("")
    if (!data || data === "[DONE]") return
    let event: Record<string, unknown>
    try {
      event = JSON.parse(data) as Record<string, unknown>
    } catch {
      return
    }
    if (event.type === "text-delta" && typeof event.delta === "string") {
      out.text += event.delta
      events.onText?.(out.text)
    } else if (event.type === "data-intelligence" && event.data && typeof event.data === "object") {
      const intel = event.data as Record<string, unknown>
      if (intel.contextSources) record = intel.contextSources
      if (str(intel.messageId)) out.messageId = str(intel.messageId)
      const pending = pendingTaskOf(intel.pendingTask)
      if (pending) out.pendingTask = pending
      const status = str(intel.answerExplanation)
      if (status) events.onStatus?.(status)
    } else if (event.type === "tool-input-available" && str(event.toolCallId) && str(event.toolName)) {
      const step: ChatStep = { toolCallId: str(event.toolCallId), toolName: str(event.toolName), state: "call" }
      out.steps = [...out.steps.filter((s) => s.toolCallId !== step.toolCallId), step]
      events.onSteps?.(out.steps)
    } else if (event.type === "tool-output-available") {
      out.steps = out.steps.map((s) => (s.toolCallId === str(event.toolCallId) ? { ...s, state: "result", result: event.output } : s))
      events.onSteps?.(out.steps)
    } else if (event.type === "data-suggestions" && event.data && typeof event.data === "object") {
      const list = (event.data as { suggestions?: unknown }).suggestions
      if (Array.isArray(list)) out.suggestions = list.map(str).filter(Boolean)
    } else if (event.type === "error") {
      const message = str(event.errorText) || str(event.error) || "The answer stopped early."
      throw new StreamError(message, 500)
    }
  }
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n")
    let split = buffer.indexOf("\n\n")
    while (split >= 0) {
      handle(buffer.slice(0, split))
      buffer = buffer.slice(split + 2)
      split = buffer.indexOf("\n\n")
    }
  }
  if (buffer.trim()) handle(buffer)
  out.text = out.text.trim()
  out.sources = answerSources(record, out.steps.filter((s) => s.state === "result" && SOURCE_TOOLS.includes(s.toolName)).map((s) => s.result))
  return out
}

export function createApi(store: SessionStore) {
  let refreshing: { source: DesktopSession; pending: Promise<DesktopSession> } | null = null
  const assertSession = (source: DesktopSession) => {
    if (store.get() !== source) throw new DesktopSessionChangedError()
  }

  const refresh = (session: DesktopSession): Promise<DesktopSession> => {
    if (store.get() !== session) return Promise.reject(new DesktopSessionChangedError())
    if (!session.refreshToken) {
      store.set(null)
      return Promise.reject(new SignedOutError("Your desktop session ended. Sign in again.", 401))
    }
    if (refreshing?.source === session) return refreshing.pending
    const pending = (async () => {
      try {
        const res = await fetch(`${session.apiBase}/api/auth/companion-refresh`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ refresh_token: session.refreshToken }),
        })
        if (res.status === 401) {
          // A rejected refresh token only signs out the session it belonged to.
          assertSession(session)
          store.set(null)
          throw new SignedOutError("Your desktop session ended. Sign in again.", 401)
        }
        if (!res.ok) throw new ApiError(await detailOf(res, "Couldn't reach Gravitre"), res.status)
        const body = (await res.json()) as { access_token: string; refresh_token: string; expires_at?: number }
        const tokens = {
          accessToken: body.access_token,
          refreshToken: body.refresh_token,
          expiresAt: typeof body.expires_at === "number" ? body.expires_at : null,
        }
        const latest = store.get()
        if (latest !== session) {
          // Refresh tokens are single-use: the old one is spent now. If the same sign-in only
          // switched workspace meanwhile, keep the new tokens on the current session, or the
          // next refresh would fail and sign the person out. The stale caller is still refused.
          if (latest && latest.refreshToken === session.refreshToken) store.set({ ...latest, ...tokens })
          throw new DesktopSessionChangedError()
        }
        const next: DesktopSession = { ...session, ...tokens }
        store.set(next)
        return next
      } finally {
        if (refreshing?.source === session) refreshing = null
      }
    })()
    refreshing = { source: session, pending }
    return pending
  }

  const current = async (): Promise<DesktopSession> => {
    const session = store.get()
    if (!session) throw new SignedOutError("Signed out", 401)
    const soon = session.expiresAt != null && session.expiresAt * 1000 - Date.now() < 90_000
    return soon && session.refreshToken ? refresh(session) : session
  }

  const send = (session: DesktopSession, path: string, init: RequestInit) => {
    const headers = new Headers(init.headers)
    headers.set("Authorization", `Bearer ${session.accessToken}`)
    headers.set("x-org-id", session.orgId)
    headers.set("x-environment", session.environment || "production")
    if (init.body && !(init.body instanceof FormData) && !headers.has("content-type")) {
      headers.set("content-type", "application/json")
    }
    return fetch(`${session.apiBase}${path}`, { ...init, headers })
  }

  const request = async (path: string, init: RequestInit = {}, stillCurrent?: () => boolean): Promise<Response> => {
    const assertAllowed = () => {
      if (stillCurrent && !stillCurrent()) throw new DesktopSessionChangedError()
    }
    assertAllowed()
    let session = await current()
    assertAllowed()
    let res = await send(session, path, init)
    assertAllowed()
    if (res.status === 401) {
      session = await refresh(session)
      assertAllowed()
      res = await send(session, path, init)
      assertAllowed()
      if (res.status === 401) {
        assertSession(session)
        store.set(null)
        throw new SignedOutError("Your desktop session ended. Sign in again.", 401)
      }
    }
    return res
  }

  const json = async <T>(path: string, init: RequestInit = {}, fallback = "Request failed", stillCurrent?: () => boolean): Promise<T> => {
    const res = await request(path, init, stillCurrent)
    if (!res.ok) throw new ApiError(await detailOf(res, `${fallback} (${res.status})`), res.status)
    return (await res.json()) as T
  }

  const post = <T>(path: string, body: unknown = {}, fallback?: string) =>
    json<T>(path, { method: "POST", body: JSON.stringify(body) }, fallback)

  return {
    async me(): Promise<Me> {
      const body = await json<Record<string, unknown>>("/api/auth/me", {}, "Couldn't load your account")
      const user = (body.user || {}) as Record<string, unknown>
      const email = str(body.email) || str(user.email)
      const orgs = Array.isArray(body.organizations) ? (body.organizations as Record<string, unknown>[]) : []
      return {
        userId: str(body.user_id),
        email,
        name: personName(str(user.full_name) || str(user.display_name), email, "You"),
        role: str(body.role) || null,
        orgId: str(body.org_id) || null,
        organizations: orgs
          .map((o) => ({ id: str(o.id), name: str(o.name) || "Workspace", role: str(o.role) || null }))
          .filter((o) => o.id),
      }
    },

    async conversations(search = ""): Promise<Conversation[]> {
      const q = new URLSearchParams({ limit: "60" })
      if (search.trim()) q.set("search", search.trim())
      const body = await json<{ conversations?: Record<string, unknown>[] }>(`/api/conversations?${q}`, {}, "Couldn't load conversations")
      return (body.conversations || []).map((c) => toConversation(c))
    },

    /** `surface: null` sends none: for an app Core has no surface name for yet (the phone). */
    async createConversation(title: string, surface: Surface | null = "desktop"): Promise<Conversation> {
      const c = await post<Record<string, unknown>>(
        "/api/conversations",
        surface ? { title: title.slice(0, 80), surface } : { title: title.slice(0, 80) },
        "Couldn't start a conversation",
      )
      return { ...toConversation(c, title), surface: surfaceOf(c.surface) ?? surface }
    },

    async messages(conversationId: string): Promise<StoredMessage[]> {
      const body = await json<{ messages?: Record<string, unknown>[] }>(
        `/api/conversations/${encodeURIComponent(conversationId)}/messages?limit=80`,
        {},
        "Couldn't load the conversation",
      )
      return (body.messages || [])
        .filter((m) => m.role === "user" || m.role === "assistant")
        .map((m) => ({
          id: str(m.id),
          role: m.role as "user" | "assistant",
          content: typeof m.content === "string" ? m.content : "",
          createdAt: str(m.created_at),
        }))
    },

    async chat(
      args: { history: ChatTurn[]; message: string; conversationId: string | null; agentId: string | null; spoken?: boolean; surface?: Surface | null },
      events: ChatEvents = {},
      signal?: AbortSignal,
    ): Promise<ChatResult> {
      const messages = [...args.history.slice(-30), { role: "user" as const, text: args.message }]
        .filter((turn) => turn.text.trim())
        .map((turn, i) => ({ id: `d${i}`, role: turn.role, parts: [{ type: "text", text: turn.text }] }))
      // Spoken turns are "voice"; otherwise the caller's surface, "desktop" unless it says
      // otherwise. null sends none (the phone has no surface name in Core yet).
      const surface = args.spoken ? "voice" : args.surface === undefined ? "desktop" : args.surface
      const res = await request("/api/assistant/chat", {
        method: "POST",
        signal,
        headers: { Accept: "text/event-stream" },
        body: JSON.stringify({
          messages,
          conversation_id: args.conversationId,
          agent_id: args.agentId,
          spoken_mode: Boolean(args.spoken),
          ...(surface ? { surface } : {}),
        }),
      })
      if (!res.ok) throw new ApiError(await detailOf(res, `The answer didn't come through (${res.status})`), res.status)
      if ((res.headers.get("content-type") || "").includes("text/event-stream")) return readChatStream(res, events)
      const body = (await res.json().catch(() => ({}))) as Record<string, unknown>
      const text = str(body.reply) || str(body.message) || str(body.content) || str(body.text)
      events.onText?.(text)
      return { text, sources: null, pendingTask: null, steps: [], suggestions: [], messageId: null }
    },

    /** "Good answer". Core decides whether anything is learned from it. */
    async goodAnswer(messageId: string): Promise<void> {
      await post("/api/assistant/feedback", { message_id: messageId, helpful: true }, "Couldn't save that")
    },

    async agents(): Promise<Agent[]> {
      const body = await json<{ agents?: Record<string, unknown>[] } | Record<string, unknown>[]>("/api/agents", {}, "Couldn't load agents")
      const rows = Array.isArray(body) ? body : body.agents || []
      return rows
        .map((a) => {
          const config = (a.config && typeof a.config === "object" ? a.config : {}) as Record<string, unknown>
          return {
            id: str(a.id),
            name: str(a.name) || "Agent",
            role: str(a.role) || null,
            status: str(a.status) || null,
            department: str(a.department) || str(config.department) || null,
          }
        })
        .filter((a) => a.id)
    },

    /**
     * The connectors an agent may use, as Core grants them (GET /api/agents/{id}/tool-permissions).
     * Core shows these to admins only: anyone else gets a refusal, which callers treat as "not shown".
     */
    async agentTools(agentId: string): Promise<string[]> {
      const rows = await json<Record<string, unknown>[]>(`/api/agents/${encodeURIComponent(agentId)}/tool-permissions`, {}, "Couldn't load this agent's connectors")
      const names = (Array.isArray(rows) ? rows : []).map((r) => str(r.connectorType) || str(r.connector_type)).filter(Boolean)
      return [...new Set(names)]
    },

    /** What the signed-in role may do in this workspace (approve_writes and so on). */
    async capabilities(): Promise<{ role: string | null; capabilities: string[] } | null> {
      try {
        const body = await json<{ my_role?: string | null; my_capabilities?: unknown }>("/api/org/role-permissions")
        const caps = Array.isArray(body.my_capabilities) ? body.my_capabilities.map(String) : null
        return caps ? { role: str(body.my_role) || null, capabilities: caps } : null
      } catch (err) {
        if (err instanceof SignedOutError) throw err
        return null
      }
    },

    async approvals(): Promise<Approval[]> {
      return normalizeApprovals(await json<unknown>("/api/approvals", {}, "Couldn't load approvals"))
    },

    async approvalHistory(): Promise<Approval[]> {
      return normalizeApprovals(await json<unknown>("/api/approvals?status=history", {}, "Couldn't load past decisions"))
    },

    async approve(id: string, stillCurrent: () => boolean): Promise<Record<string, unknown>> {
      return json(`/api/approvals/${encodeURIComponent(id)}/approve`, { method: "POST", body: "{}" }, "Couldn't approve", stillCurrent)
    },

    async reject(id: string, comment: string): Promise<void> {
      await post(`/api/approvals/${encodeURIComponent(id)}/reject`, { comment: comment || null }, "Couldn't reject")
    },

    async jobs(): Promise<AgentJob[]> {
      const body = await json<{ jobs?: AgentJob[] }>("/api/agent-jobs?limit=50", {}, "Couldn't load assignments")
      return body.jobs || []
    },

    async pauseJob(id: string): Promise<void> {
      await post(`/api/agent-jobs/${encodeURIComponent(id)}/pause`, {}, "Couldn't pause")
    },

    async approveJob(id: string): Promise<void> {
      await post(`/api/agent-jobs/${encodeURIComponent(id)}/approve`, {}, "Couldn't approve")
    },

    async rejectJob(id: string, reason: string): Promise<void> {
      await post(`/api/agent-jobs/${encodeURIComponent(id)}/reject`, { reason: reason || null }, "Couldn't reject")
    },

    async activity(limit = 50): Promise<ActivityEvent[]> {
      const body = await json<{ events?: ActivityEvent[] }>(`/api/activity/recent?limit=${limit}`, {}, "Couldn't load activity")
      return body.events || []
    },

    /** The shared notifications, newest first: what the website's bell lists. `unread` counts all of them, not only these. */
    async notifications(limit = 50): Promise<{ rows: InboxRow[]; unread: number }> {
      const body = await json<{ notifications?: InboxRow[]; unread_count?: number }>(`/api/notifications?limit=${limit}`, {}, "Couldn't load notifications")
      return { rows: body.notifications || [], unread: body.unread_count || 0 }
    },

    /** The passage of a document an answer used, if the person may still read it. */
    async passage(id: string): Promise<string> {
      return (await json<{ text: string }>(`/api/rag/passages/${encodeURIComponent(id)}`, {}, "The passage couldn't be opened")).text
    },

    /** Marks these as read on every device; without ids, all of them. */
    async readNotifications(ids?: string[]): Promise<void> {
      if (!ids) return void (await post("/api/notifications/read-all", {}, "Couldn't mark them as read"))
      await Promise.all(ids.map((id) => post(`/api/notifications/${encodeURIComponent(id)}/read`, {}, "Couldn't mark it as read")))
    },

    /** The business briefing. Core gives it to owners and admins only. */
    briefing(): Promise<BriefingAnswer> {
      return json<BriefingAnswer>("/api/intelligence/overview", {}, "Couldn't load the briefing")
    },

    /** Reads the connected apps again. One already under way is returned as it is. */
    readBusiness(): Promise<{ sweep: BriefingSweep }> {
      return post<{ sweep: BriefingSweep }>("/api/intelligence/overview/sweeps", {}, "Couldn't start reading")
    },

    async weekTotals(): Promise<{ hoursSaved: number | null; completed: number | null }> {
      const tz = -new Date().getTimezoneOffset()
      const body = await json<{ totals?: Record<string, unknown> }>(`/api/metrics/home-reports?range=7d&tz=${tz}`, {}, "Couldn't load results")
      const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null)
      return { hoursSaved: num(body.totals?.hoursSaved), completed: num(body.totals?.completed) }
    },

    async voiceStatus(): Promise<{ enabled: boolean; reason: string | null }> {
      const res = await request("/api/voice/status")
      if (res.status === 403) return { enabled: false, reason: "Voice is turned off for this workspace or your seat." }
      if (!res.ok) return { enabled: false, reason: "Voice isn't reachable right now." }
      const body = (await res.json().catch(() => ({}))) as { tts_enabled?: boolean; stt_enabled?: boolean }
      const enabled = body.tts_enabled !== false && body.stt_enabled !== false
      return { enabled, reason: enabled ? null : "Voice isn't set up for this workspace yet." }
    },

    async transcribe(audio: Blob, conversationId: string | null): Promise<string> {
      const form = new FormData()
      const ext = audio.type.includes("mp4") ? "m4a" : audio.type.includes("ogg") ? "ogg" : "webm"
      form.append("file", audio, `speech.${ext}`)
      const q = conversationId ? `?conversation_id=${encodeURIComponent(conversationId)}` : ""
      const body = await json<{ transcript?: string }>(`/api/voice/stt${q}`, { method: "POST", body: form }, "Couldn't hear that")
      return str(body.transcript)
    },

    async speak(text: string): Promise<Blob> {
      const res = await request("/api/voice/tts", {
        method: "POST",
        headers: { Accept: "audio/mpeg" },
        body: JSON.stringify({ text }),
      })
      if (!res.ok) throw new ApiError(await detailOf(res, "Couldn't play the answer"), res.status)
      return res.blob()
    },
  }
}

export type Api = ReturnType<typeof createApi>

/**
 * Opens a Gravitre page or an https link in the default browser, only after `safeLink` accepts it.
 * Returns false, opening nothing, for a link it refuses. Pass the signed-in workspace so Gravitre's
 * own pages know which workspace the link is for.
 */
export async function openWeb(appBase: string, path = "/", scope?: LinkScope | null): Promise<boolean> {
  const link = safeLink(appBase, path, scope)
  if (!link) return false
  try {
    const { invoke } = await import("@tauri-apps/api/core")
    await invoke("open_web_deep_link", { path: link.url })
  } catch {
    window.open(link.url, "_blank", "noopener,noreferrer")
  }
  return true
}

export type DesktopRelease = {
  version: string
  /** Release notes page. */
  notes: string | null
  /** Oldest version that may keep running; older builds must update. */
  minimum: string | null
}

/** The published desktop release, from the same file the /download page reads (this build's own feed). */
export async function desktopRelease(feed: string = releaseFeed()): Promise<DesktopRelease | null> {
  try {
    const res = await fetch(feed, { cache: "no-store" })
    if (!res.ok) return null
    const body = (await res.json()) as { version?: unknown; releaseUrl?: unknown; minimumSupported?: unknown }
    const version = str(body.version)
    if (!version) return null
    return { version, notes: str(body.releaseUrl) || null, minimum: str(body.minimumSupported) || null }
  } catch {
    return null
  }
}

export function isNewer(latest: string, current: string): boolean {
  const a = latest.split(".").map((n) => Number.parseInt(n, 10) || 0)
  const b = current.split(".").map((n) => Number.parseInt(n, 10) || 0)
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    if ((a[i] ?? 0) !== (b[i] ?? 0)) return (a[i] ?? 0) > (b[i] ?? 0)
  }
  return false
}

function releaseFeed(): string {
  return "error" in BUILD_PROFILE ? "about:blank" : BUILD_PROFILE.releaseFeed
}
