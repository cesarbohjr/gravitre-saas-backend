import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react"
import type { Approval } from "@web/components/approvals/decision-queue/model"
import { createApi, openWeb, SignedOutError, type ActivityEvent, type Agent, type Api, type Me } from "./lib/api"
import { toAssignment, type Assignment } from "./lib/model"
import { inboxItems, inboxTarget, type InboxRow } from "./lib/inbox"
import { loadPrefs, notificationsHeld, savePrefs, type Prefs } from "./lib/prefs"
import { applyZoom, nextZoom, zoomKeyOf, zoomLabel } from "./lib/zoom"
import { askedFor } from "./lib/decision"
import { approvalFailure, approvalOutcomeUnknown, approvalReceipt, errorText } from "./lib/receipt"
import { agentChoiceKey, clearAllAgentChoices, effectiveAgentChoice, readAgentChoice, saveAgentChoice } from "./lib/agent-choice"
import { clearAllUnconfirmed, isUnconfirmed, jobScopeKey, markUnconfirmed, reconcile, reconcileJobs, reconciledText, scopeKey } from "./lib/recovery"
import { clearSession, revokeOnCore, saveSession, type DesktopSession } from "./lib/session"
import { createApprovalWindow, APPROVAL_UNDO_MS } from "./lib/approval-window"
import { decideOpenLink, parseOpenLink, takeNativeTarget, type NativeTarget } from "./lib/open-links"
import { BUILD_PROFILE } from "./lib/profile"

export type View = "home" | "brief" | "ask" | "voice" | "assign" | "appr" | "act" | "inbox" | "settings"
export type Overlay = null | "ws" | "user" | "cmd" | "quick"

export type Nav = {
  view: View
  /** Selected item on the target view (approval id, assignment id, activity id, conversation id). */
  select?: string | null
  /** Text to send as soon as Ask opens (home ask bar, chips, command bar). */
  ask?: string | null
  /** Read the answer to `ask` aloud where Voice is available. */
  aloud?: boolean
  /** Voice view starts listening right away (push-to-talk shortcut). */
  listen?: boolean
}

export type Toast = {
  id: number
  text: string
  tone: "ok" | "error"
  /** Undo window: the action runs when it closes unless Undo is pressed. */
  undo?: { until: number; cancel: () => void }
}

/** `orgId` is the workspace the notice came from: it never acts in another one. */
export type Notice = { id: number; title: string; body: string; time: string; open: Nav; approval?: Approval; orgId: string }

/** A gravitre://open link for another workspace, waiting for the person to choose. */
export type LinkPrompt = { orgId: string; name: string; nav: Nav }

type Feed<T> = { data: T; at: number | null; error: string | null }

const empty = <T,>(data: T): Feed<T> => ({ data, at: null, error: null })

type Store = {
  api: Api
  session: DesktopSession
  me: Me | null
  prefs: Prefs
  setPrefs: (patch: Partial<Prefs>) => void
  dark: boolean
  nav: Nav
  go: (next: Nav | View) => void
  overlay: Overlay
  setOverlay: (o: Overlay) => void
  approvals: Feed<Approval[]>
  history: Feed<Approval[]>
  assignments: Feed<Assignment[]>
  activity: Feed<ActivityEvent[]>
  /** The shared notifications, the same as the website's bell. */
  inbox: Feed<{ rows: InboxRow[]; unread: number }>
  /** Marks these as read on every device; without ids, all of them. */
  readInbox: (ids?: string[]) => Promise<void>
  totals: Feed<{ hoursSaved: number | null; completed: number | null }>
  agents: Agent[]
  /** The agent chosen for Ask and Voice in this workspace and environment; "" is the default agent. */
  agentId: string
  setAgentId: (agentId: string) => void
  refresh: (which?: "approvals" | "assignments" | "activity" | "inbox" | "all") => Promise<void>
  toast: (text: string, tone?: "ok" | "error") => void
  toasts: Toast[]
  /** Approves after a 4 second undo window; the item leaves the queue at once. */
  approveWithUndo: (a: Approval) => void
  notices: Notice[]
  dismissNotice: (id: number) => void
  /** Approval ids approved but still inside their undo window. */
  holding: Set<string>
  /** The signed-in role's capabilities; null until known or when the workspace didn't say. */
  caps: string[] | null
  canApprove: boolean
  /** Last successful sync, or null while offline / never loaded. */
  synced: { at: number | null; offline: boolean }
  web: (path?: string) => void
  /** Keep an approval or rejection Core didn't confirm, so the next load can say what Core recorded. */
  decisionUnconfirmed: (a: Approval) => void
  /** Same, for a decision on an assignment waiting for a person. */
  jobDecisionUnconfirmed: (a: { id: string; title: string }) => void
  /** True while a decision on this assignment is unconfirmed and Core hasn't settled it. */
  jobUnconfirmed: (id: string) => boolean
  switchWorkspace: (orgId: string, then?: Nav) => void
  /** Set when a link asks to open something in another workspace. */
  linkPrompt: LinkPrompt | null
  answerLinkPrompt: (switchTo: boolean) => void
  signOut: () => void
  /** Call when a multi-step action starts; the returned check turns false after a workspace switch or sign-out. */
  scopeCheck: () => () => boolean
}

const Ctx = createContext<Store | null>(null)

export function useStore(): Store {
  const value = useContext(Ctx)
  if (!value) throw new Error("useStore outside StoreProvider")
  return value
}

const message = errorText

/** The view of this app a notification leads to, or null when it opens on the website. */
export function inboxNav(row: InboxRow): Nav | null {
  const to = inboxTarget(row)
  if (to?.kind === "approvals") return { view: "appr", select: to.select }
  if (to?.kind === "assignments") return { view: "assign", select: to.select }
  return to?.kind === "briefing" ? { view: "brief" } : null
}

/** Whether a new notification also pops up here. Approvals and assignments have their own, from their lists. */
function announced(row: InboxRow, p: Prefs): boolean {
  if (["approvals", "assignments"].includes(inboxTarget(row)?.kind ?? "") || row.type === "approval_needed" || row.type === "run_started") return false
  if (row.type.endsWith("run_failed")) return p.notifyFailed // Failures still show during quiet hours. A stopped schedule is one.
  if (notificationsHeld(p)) return false
  return row.type.endsWith("_completed") ? p.notifyDone : p.notifyNews
}

async function nativeNotify(title: string, body: string, stillCurrent: () => boolean) {
  try {
    const n = await import("@tauri-apps/plugin-notification")
    let granted = await n.isPermissionGranted()
    if (!granted) granted = (await n.requestPermission()) === "granted"
    // The permission prompt can outlast a workspace switch or sign-out: never post the old one's news.
    if (granted && stillCurrent()) n.sendNotification({ title, body })
  } catch {
    /* browser preview */
  }
}

export function StoreProvider({
  session,
  onSession,
  children,
}: {
  session: DesktopSession
  onSession: (next: DesktopSession | null) => void
  children: ReactNode
}) {
  const sessionRef = useRef(session)
  const lastSessionProp = useRef(session)
  const scopeGeneration = useRef(0)
  const signedOut = useRef(false)
  const mounted = useRef(true)
  const [approvalWindow] = useState(createApprovalWindow)
  if (lastSessionProp.current !== session) {
    lastSessionProp.current = session
    if (sessionRef.current !== session) {
      // A replacement sign-in was not a refresh initiated by this store.
      scopeGeneration.current++
      sessionRef.current = session
    }
    signedOut.current = false
  }
  const api = useMemo(
    () =>
      createApi({
        get: () => signedOut.current || !mounted.current ? null : sessionRef.current,
        set: (next) => {
          if (next) {
            saveSession(next)
            sessionRef.current = next
          } else {
            signedOut.current = true
            scopeGeneration.current++
            approvalWindow.cancelAll()
            clearSession()
          }
          onSession(next)
        },
      }),
    [approvalWindow, onSession],
  )

  const [prefs, setPrefsState] = useState<Prefs>(loadPrefs)
  const setPrefs = useCallback((patch: Partial<Prefs>) => {
    setPrefsState((prev) => {
      const next = { ...prev, ...patch }
      savePrefs(next)
      return next
    })
  }, [])
  const [systemDark, setSystemDark] = useState(() => window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false)
  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)")
    if (!mq) return
    const on = (e: MediaQueryListEvent) => setSystemDark(e.matches)
    mq.addEventListener("change", on)
    return () => mq.removeEventListener("change", on)
  }, [])
  const dark = prefs.theme === "dark" || (prefs.theme === "system" && systemDark)

  const [nav, setNav] = useState<Nav>({ view: "home" })
  const [overlay, setOverlay] = useState<Overlay>(null)
  const go = useCallback((next: Nav | View) => {
    setNav(typeof next === "string" ? { view: next } : next)
    setOverlay(null)
  }, [])

  const [toasts, setToasts] = useState<Toast[]>([])
  const toast = useCallback((text: string, tone: "ok" | "error" = "ok") => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t.slice(-2), { id, text, tone }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4200)
  }, [])

  // App zoom, on every screen: applied on start and on each change. Ctrl/Cmd + and − step it
  // (80% to 200%), Ctrl/Cmd 0 resets it; the new level is announced.
  const zoom = prefs.zoom
  useEffect(() => {
    void applyZoom(zoom)
  }, [zoom])
  const zoomRef = useRef(zoom)
  zoomRef.current = zoom
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const key = zoomKeyOf(e)
      if (!key) return
      e.preventDefault()
      const next = nextZoom(zoomRef.current, key)
      if (next !== zoomRef.current) setPrefs({ zoom: next })
      toast(`Zoom ${zoomLabel(next)}`)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [setPrefs, toast])
  const [holding, setHolding] = useState<Set<string>>(() => new Set())
  useLayoutEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      scopeGeneration.current++
      approvalWindow.cancelAll()
    }
  }, [approvalWindow])
  const [notices, setNotices] = useState<Notice[]>([])
  const dismissNotice = useCallback((id: number) => setNotices((n) => n.filter((x) => x.id !== id)), [])
  /** Native notification when Gravitre is in the background; an in-app card (with its buttons) when it is in front. */
  const meRef = useRef<Me | null>(null)
  /** Where the last OS notification pointed: opened if Gravitre is brought forward soon after. */
  const nativeTarget = useRef<NativeTarget | null>(null)
  const notify = useCallback((n: Omit<Notice, "id" | "time" | "orgId">, stillCurrent: () => boolean) => {
    if (!stillCurrent()) return
    const orgId = sessionRef.current.orgId
    if (document.visibilityState === "visible" && document.hasFocus()) {
      const id = Date.now() + Math.random()
      const time = new Date().toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
      setNotices((prev) => [...prev.slice(-2), { ...n, id, time, orgId }])
      window.setTimeout(() => setNotices((prev) => prev.filter((x) => x.id !== id)), 12_000)
    } else {
      // Outside the app, name the workspace when there is more than one, so news is never read as another's.
      const orgs = meRef.current?.organizations ?? []
      const here = orgs.length > 1 ? orgs.find((o) => o.id === sessionRef.current.orgId)?.name : null
      nativeTarget.current = { nav: n.open, orgId, at: Date.now() }
      void nativeNotify(here ? `${n.title} · ${here}` : n.title, n.body, stillCurrent)
    }
  }, [])
  const [caps, setCaps] = useState<string[] | null>(null)
  const [offline, setOffline] = useState(() => typeof navigator !== "undefined" && navigator.onLine === false)

  const [me, setMe] = useState<Me | null>(null)
  const [approvals, setApprovals] = useState<Feed<Approval[]>>(empty([]))
  const [history, setHistory] = useState<Feed<Approval[]>>(empty([]))
  const [assignments, setAssignments] = useState<Feed<Assignment[]>>(empty([]))
  const [activity, setActivity] = useState<Feed<ActivityEvent[]>>(empty([]))
  const [inbox, setInbox] = useState<Feed<{ rows: InboxRow[]; unread: number }>>(empty({ rows: [], unread: 0 }))
  const [totals, setTotals] = useState<Feed<{ hoursSaved: number | null; completed: number | null }>>(
    empty({ hoursSaved: null, completed: null }),
  )
  // Agents as Core listed them for one scope generation; another generation's list is never shown.
  const [agentsFeed, setAgentsFeed] = useState<{ generation: number; rows: Agent[] } | null>(null)

  const generation = scopeGeneration.current
  useLayoutEffect(() => {
    setHolding(new Set())
    setToasts([])
    setNotices([])
    setApprovals(empty([]))
    setHistory(empty([]))
    return () => approvalWindow.cancelAll()
  }, [approvalWindow, generation])

  // Notifications compare each poll with the previous one; the first load only sets the baseline.
  const seenApprovals = useRef<Set<string> | null>(null)
  const seenJobs = useRef<Map<string, string> | null>(null)
  const newestInbox = useRef<number | null>(null)
  const inboxTurn = useRef(0)
  const prefsRef = useRef(prefs)
  prefsRef.current = prefs

  const handleError = useCallback(
    (err: unknown) => {
      if (err instanceof SignedOutError) return true
      return false
    },
    [],
  )

  /** A check bound to the current scope: false once the workspace, sign-in or mount it started in is gone. */
  const scopeCheck = useCallback(() => {
    const generation = scopeGeneration.current
    return () => mounted.current && !signedOut.current && generation === scopeGeneration.current
  }, [])

  const loadApprovals = useCallback(async () => {
    const generation = scopeGeneration.current
    const activeScope = () => mounted.current && !signedOut.current && generation === scopeGeneration.current
    let pending: Approval[] | null = null
    try {
      const rows = await api.approvals()
      if (!activeScope()) return
      pending = rows
      setApprovals({ data: rows, at: Date.now(), error: null })
      const ids = new Set(rows.map((a) => a.id))
      const seen = seenApprovals.current
      if (seen && prefsRef.current.notifyApprovals && !notificationsHeld(prefsRef.current)) {
        const fresh = rows.filter((a) => !seen.has(a.id))
        if (fresh.length === 1) {
          notify({ title: "Approval needed", body: `${askedFor(fresh[0])} · ${fresh[0].requestedBy}`, open: { view: "appr", select: fresh[0].id }, approval: fresh[0] }, activeScope)
        } else if (fresh.length > 1) {
          notify({ title: "Approvals needed", body: `${fresh.length} new requests need a decision`, open: { view: "appr" } }, activeScope)
        }
      }
      seenApprovals.current = ids
    } catch (err) {
      if (activeScope() && !handleError(err)) setApprovals((f) => ({ ...f, error: message(err, "Couldn't load approvals") }))
    }
    if (!activeScope()) return
    const recoveryKey = scopeKey(sessionRef.current.orgId, sessionRef.current.environment)
    api
      .approvalHistory()
      .then((rows) => {
        if (!activeScope()) return
        setHistory({ data: rows, at: Date.now(), error: null })
        // Decisions this computer couldn't confirm are settled only by Core's own two lists.
        if (pending) for (const line of reconciledText(reconcile(recoveryKey, pending, rows))) toast(line)
      })
      .catch((err) => activeScope() && !handleError(err) && setHistory((f) => ({ ...f, error: message(err, "Couldn't load past decisions") })))
  }, [api, handleError, notify, toast])

  const loadAssignments = useCallback(async () => {
    const activeScope = scopeCheck()
    try {
      const rows = (await api.jobs()).map(toAssignment)
      if (!activeScope()) return
      setAssignments({ data: rows, at: Date.now(), error: null })
      // Assignment decisions this computer couldn't confirm are settled only by Core's list.
      for (const line of reconcileJobs(jobScopeKey(sessionRef.current.orgId, sessionRef.current.environment), rows)) toast(line)
      const seen = seenJobs.current
      if (seen) {
        const p = prefsRef.current
        for (const a of rows) {
          const before = seen.get(a.id)
          if (!before || before === a.status) continue
          if (a.status === "done" && p.notifyDone && !notificationsHeld(p)) {
            notify({ title: "Assignment finished", body: a.outcome && a.outcome !== "Finished." ? `${a.title} · ${a.outcome.slice(0, 120)}` : a.title, open: { view: "assign", select: a.id } }, activeScope)
          }
          // Failures still show during quiet hours.
          if (a.status === "failed" && p.notifyFailed) {
            notify({ title: `Run failed: ${a.title}`, body: a.outcome || "Open Gravitre to see why.", open: { view: "assign", select: a.id } }, activeScope)
          }
          if (a.status === "waiting" && p.notifyApprovals && !notificationsHeld(p)) {
            notify({ title: "Approval needed", body: `${a.title} · ${a.agent}`, open: { view: "assign", select: a.id } }, activeScope)
          }
        }
      }
      seenJobs.current = new Map(rows.map((a) => [a.id, a.status]))
    } catch (err) {
      if (activeScope() && !handleError(err)) setAssignments((f) => ({ ...f, error: message(err, "Couldn't load assignments") }))
    }
  }, [api, handleError, notify, scopeCheck, toast])

  const loadActivity = useCallback(async () => {
    const activeScope = scopeCheck()
    try {
      const rows = await api.activity(50)
      if (activeScope()) setActivity({ data: rows, at: Date.now(), error: null })
    } catch (err) {
      if (activeScope() && !handleError(err)) setActivity((f) => ({ ...f, error: message(err, "Couldn't load activity") }))
    }
  }, [api, handleError, scopeCheck])

  const loadInbox = useCallback(async () => {
    const activeScope = scopeCheck()
    const turn = ++inboxTurn.current
    try {
      const data = await api.notifications()
      if (!activeScope() || turn !== inboxTurn.current) return // A later read has already answered.
      setInbox({ data, at: Date.now(), error: null })
      const p = prefsRef.current
      // New is later than anything seen before: an older one can move into the list when others are deleted.
      const since = newestInbox.current
      const at = (r: InboxRow) => Date.parse(r.created_at) || 0
      const fresh = since === null ? [] : data.rows.filter((r) => at(r) > since && !r.is_read && announced(r, p))
      newestInbox.current = Math.max(since ?? 0, ...data.rows.map(at))
      const items = inboxItems(fresh)
      if (items.length === 1) notify({ title: items[0].title, body: items[0].body, open: inboxNav(items[0].row) ?? { view: "inbox" } }, activeScope)
      else if (items.length > 1) notify({ title: `${items.length} new notifications`, body: items.map((i) => i.title).slice(0, 2).join(" · "), open: { view: "inbox" } }, activeScope)
    } catch (err) {
      if (activeScope() && !handleError(err)) setInbox((f) => ({ ...f, error: message(err, "Couldn't load notifications") }))
    }
  }, [api, handleError, notify, scopeCheck])

  const readInbox = useCallback(async (ids?: string[]) => {
    const activeScope = scopeCheck()
    try {
      await api.readNotifications(ids)
    } catch (err) {
      if (activeScope() && !handleError(err)) toast(message(err, "Couldn't mark it as read"), "error")
    }
    if (activeScope()) await loadInbox()
  }, [api, handleError, loadInbox, scopeCheck, toast])

  const loadTotals = useCallback(async () => {
    const activeScope = scopeCheck()
    try {
      const data = await api.weekTotals()
      if (activeScope()) setTotals({ data, at: Date.now(), error: null })
    } catch (err) {
      if (activeScope() && !handleError(err)) setTotals((f) => ({ ...f, error: message(err, "Couldn't load results") }))
    }
  }, [api, handleError, scopeCheck])

  const refresh = useCallback(
    async (which: "approvals" | "assignments" | "activity" | "inbox" | "all" = "all") => {
      const jobs: Promise<void>[] = []
      if (which === "approvals" || which === "all") jobs.push(loadApprovals())
      if (which === "assignments" || which === "all") jobs.push(loadAssignments())
      if (which === "activity" || which === "all") jobs.push(loadActivity())
      if (which === "inbox" || which === "all") jobs.push(loadInbox())
      if (which === "all") jobs.push(loadTotals())
      await Promise.all(jobs)
    },
    [loadActivity, loadApprovals, loadAssignments, loadInbox, loadTotals],
  )

  // Workspace switches re-scope every request, so start every feed over.
  useEffect(() => {
    seenApprovals.current = null
    seenJobs.current = null
    newestInbox.current = null
    setApprovals(empty([]))
    setHistory(empty([]))
    setAssignments(empty([]))
    setActivity(empty([]))
    setInbox(empty({ rows: [], unread: 0 }))
    setTotals(empty({ hoursSaved: null, completed: null }))
    // Answers that arrive after a switch or sign-out belong to the previous scope: drop them.
    const activeScope = scopeCheck()
    const loadedFor = scopeGeneration.current
    api
      .me()
      .then((m) => {
        if (!activeScope()) return
        meRef.current = m
        setMe(m)
      })
      .catch((err) => activeScope() && !handleError(err) && toast(message(err, "Couldn't load your account"), "error"))
    api
      .agents()
      .then((rows) => activeScope() && setAgentsFeed({ generation: loadedFor, rows }))
      .catch(() => activeScope() && setAgentsFeed({ generation: loadedFor, rows: [] }))
    setCaps(null)
    api
      .capabilities()
      .then((c) => activeScope() && setCaps(c ? c.capabilities : null))
      .catch(() => activeScope() && setCaps(null))
    void refresh("all")
    const fast = window.setInterval(() => {
      if (document.visibilityState === "visible" || prefsRef.current.notifyApprovals) {
        void loadApprovals()
        void loadAssignments()
      }
    }, 20_000)
    const slow = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadActivity()
    }, 45_000)
    // Kept up while Gravitre is in the background too: that is when a notification matters.
    const news = window.setInterval(() => void loadInbox(), 60_000)
    const totalsTimer = window.setInterval(() => void loadTotals(), 5 * 60_000)
    const onFocus = () => {
      const target = takeNativeTarget(nativeTarget.current, sessionRef.current.orgId, Date.now())
      nativeTarget.current = null
      if (target) go(target)
      void refresh("all")
    }
    window.addEventListener("focus", onFocus)
    return () => {
      window.clearInterval(fast)
      window.clearInterval(slow)
      window.clearInterval(news)
      window.clearInterval(totalsTimer)
      window.removeEventListener("focus", onFocus)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, generation])

  const web = useCallback((path = "/") => {
    const { appBase, orgId, environment } = sessionRef.current
    void openWeb(appBase, path, { orgId, environment }).then((opened) => {
      if (!opened) toast("That link can't be opened safely, so Gravitre didn't open it.", "error")
    })
  }, [toast])

  const recoveryKeyNow = useCallback(() => scopeKey(sessionRef.current.orgId, sessionRef.current.environment), [])
  const decisionUnconfirmed = useCallback((a: Approval) => markUnconfirmed(recoveryKeyNow(), { id: a.id, title: askedFor(a) }), [recoveryKeyNow])
  const jobKeyNow = useCallback(() => jobScopeKey(sessionRef.current.orgId, sessionRef.current.environment), [])
  const jobDecisionUnconfirmed = useCallback(
    (a: { id: string; title: string }) => markUnconfirmed(jobKeyNow(), { id: a.id, title: a.title }),
    [jobKeyNow],
  )
  const jobUnconfirmed = useCallback((id: string) => isUnconfirmed(jobKeyNow(), id), [jobKeyNow])

  useEffect(() => {
    const on = () => {
      setOffline(false)
      void refresh("all")
    }
    const off = () => setOffline(true)
    window.addEventListener("online", on)
    window.addEventListener("offline", off)
    return () => {
      window.removeEventListener("online", on)
      window.removeEventListener("offline", off)
    }
  }, [refresh])

  const approveWithUndo = useCallback(
    (a: Approval) => {
      const id = Date.now() + Math.random()
      const generation = scopeGeneration.current
      const activeScope = () => mounted.current && !signedOut.current && generation === scopeGeneration.current
      if (!activeScope()) return
      const release = () => setHolding((h) => {
        const next = new Set(h)
        next.delete(a.id)
        return next
      })
      const hideToast = () => setToasts((t) => t.filter((x) => x.id !== id))
      const cancelTimer = approvalWindow.schedule(a.id, async () => {
        if (!activeScope()) return
        hideToast()
        if (typeof navigator !== "undefined" && navigator.onLine === false) {
          // Not sent at all, so it is safe to say so; it goes back in the queue (and the tray count).
          release()
          toast(`You're offline, so the approval for ${askedFor(a)} wasn't sent. It's still waiting.`, "error")
          return
        }
        try {
          const result = await api.approve(a.id, activeScope)
          if (!activeScope()) return
          // Only Core's answer decides what this says (the same rules as the web queue).
          const receipt = approvalReceipt(askedFor(a), result)
          toast(receipt.text, receipt.tone)
        } catch (err) {
          if (activeScope() && !(err instanceof SignedOutError)) {
            if (approvalOutcomeUnknown(err)) markUnconfirmed(recoveryKeyNow(), { id: a.id, title: askedFor(a) })
            const receipt = approvalFailure(err)
            toast(receipt.text, receipt.tone)
          }
        } finally {
          if (activeScope()) {
            await loadApprovals()
            if (activeScope()) release()
          }
        }
      })
      if (!cancelTimer) return
      setHolding((h) => new Set(h).add(a.id))
      const cancel = () => {
        if (!cancelTimer() || !activeScope()) return
        release()
        hideToast()
      }
      setToasts((t) => [...t.slice(-2), { id, text: `Approving: ${askedFor(a)}`, tone: "ok", undo: { until: Date.now() + APPROVAL_UNDO_MS, cancel } }])
    },
    [api, approvalWindow, loadApprovals, recoveryKeyNow, toast],
  )

  // Keep the tray menu's live rows in step with the app.
  const waitingN = approvals.data.filter((a) => !holding.has(a.id)).length
  const runningJob = assignments.data.find((a) => a.status === "running") || null
  useEffect(() => {
    void import("@tauri-apps/api/core")
      .then(({ invoke }) =>
        invoke("set_tray_status", {
          approvals: waitingN,
          running: runningJob ? runningJob.title.slice(0, 48) : null,
          progress: runningJob?.progress ?? null,
          visible: prefs.tray,
        }),
      )
      .catch(() => {})
  }, [waitingN, runningJob?.title, runningJob?.progress, prefs.tray, runningJob])

  // gravitre://open links: views only, and another workspace only after the person agrees.
  const [linkPrompt, setLinkPrompt] = useState<LinkPrompt | null>(null)
  const pendingLinks = useRef<string[]>([])

  const switchWorkspace = useCallback(
    (orgId: string, then?: Nav) => {
      if (signedOut.current || sessionRef.current.orgId === orgId) return
      const next = { ...sessionRef.current, orgId }
      scopeGeneration.current++
      approvalWindow.cancelAll()
      sessionRef.current = next
      saveSession(next)
      onSession(next)
      // Nothing from the old workspace may act in the new one: its targets and prompts go too.
      nativeTarget.current = null
      setLinkPrompt(null)
      setNav(then ?? { view: "home" })
      setOverlay(null)
    },
    [approvalWindow, onSession],
  )

  const handleLinks = useCallback(
    (urls: string[]) => {
      if ("error" in BUILD_PROFILE) return
      for (const url of urls) {
        const link = parseOpenLink(url, BUILD_PROFILE)
        if (!link) continue
        const decision = decideOpenLink(link, sessionRef.current.orgId, meRef.current?.organizations ?? null)
        if (decision.kind === "wait") pendingLinks.current.push(url)
        else if (decision.kind === "go") go(decision.nav)
        else if (decision.kind === "confirm-switch") setLinkPrompt({ orgId: decision.orgId, name: decision.name, nav: decision.nav })
        else toast(decision.reason, "error")
      }
    },
    [go, toast],
  )
  useEffect(() => {
    if (!me || !pendingLinks.current.length) return
    const urls = pendingLinks.current
    pendingLinks.current = []
    handleLinks(urls)
  }, [me, handleLinks])
  useEffect(() => {
    let off: (() => void) | null = null
    let alive = true
    void import("@tauri-apps/plugin-deep-link")
      .then(async ({ onOpenUrl, getCurrent }) => {
        const started = await getCurrent().catch(() => null)
        if (alive && started?.length) handleLinks(started)
        const un = await onOpenUrl((urls) => handleLinks(urls))
        if (alive) off = un
        else un()
      })
      .catch(() => {})
    return () => {
      alive = false
      off?.()
    }
  }, [handleLinks])
  const answerLinkPrompt = useCallback(
    (switchTo: boolean) => {
      const prompt = linkPrompt
      setLinkPrompt(null)
      if (switchTo && prompt) switchWorkspace(prompt.orgId, prompt.nav)
    },
    [linkPrompt, switchWorkspace],
  )

  const signOut = useCallback(() => {
    // The session this computer held at the moment of sign-out: Core is asked to revoke it below.
    const ending = signedOut.current ? null : sessionRef.current
    signedOut.current = true
    scopeGeneration.current++
    approvalWindow.cancelAll()
    clearAllAgentChoices()
    // Nothing from this account stays on the computer for the next person who signs in:
    // the tray stops showing this workspace's counts, and unconfirmed decisions are forgotten.
    clearAllUnconfirmed()
    void import("@tauri-apps/api/core")
      .then(({ invoke }) => invoke("set_tray_status", { approvals: 0, running: null, progress: null, visible: prefsRef.current.tray }))
      .catch(() => {})
    clearSession()
    onSession(null)
    // Local sign-out is already complete; revoking on Core is best effort, once.
    if (ending) void revokeOnCore(ending)
  }, [approvalWindow, onSession])

  // Read for the scope as it is now, so a switch never shows or sends the previous workspace's choice.
  const agentsNow = agentsFeed && agentsFeed.generation === generation ? agentsFeed.rows : null
  const agentKey = agentChoiceKey(sessionRef.current.orgId, sessionRef.current.environment)
  const [, setAgentChoiceVersion] = useState(0)
  const agentId = effectiveAgentChoice(readAgentChoice(agentKey), agentsNow)
  const setAgentId = useCallback((id: string) => {
    if (signedOut.current) return
    saveAgentChoice(agentChoiceKey(sessionRef.current.orgId, sessionRef.current.environment), id)
    setAgentChoiceVersion((v) => v + 1)
  }, [])

  const value: Store = {
    api,
    session,
    me,
    prefs,
    setPrefs,
    dark,
    nav,
    go,
    overlay,
    setOverlay,
    // Approvals inside their undo window are already decided as far as the screens are concerned.
    approvals: holding.size ? { ...approvals, data: approvals.data.filter((a) => !holding.has(a.id)) } : approvals,
    history,
    assignments,
    activity,
    inbox,
    readInbox,
    totals,
    agents: agentsNow ?? [],
    agentId,
    setAgentId,
    refresh,
    toast,
    toasts,
    approveWithUndo,
    notices,
    dismissNotice,
    holding,
    caps,
    canApprove: caps == null || caps.includes("approve_writes"),
    synced: { at: approvals.at, offline },
    web,
    decisionUnconfirmed,
    jobDecisionUnconfirmed,
    jobUnconfirmed,
    switchWorkspace,
    linkPrompt,
    answerLinkPrompt,
    signOut,
    scopeCheck,
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
