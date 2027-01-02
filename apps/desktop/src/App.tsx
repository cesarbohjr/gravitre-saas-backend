import { useCallback, useEffect, useRef, useState } from "react"
import { StoreProvider, useStore, type Toast, type View } from "./store"
import { clearPendingSignIn, loadPendingSignIn, restoreSession, saveSession, type DesktopSession } from "./lib/session"
import { HANDOFF_LOST, parseHandoffLink, redeemHandoff, redemptionMessage, takeVerifier } from "./lib/handoff"
import { desktopRelease, type DesktopRelease } from "./lib/api"
import { BUILD_PROFILE } from "./lib/profile"
import { updatePlan } from "./lib/update"
import { Icon } from "./ui"
import { Rail } from "./components/Rail"
import { CommandBar, LinkPromptCard, Notices, QuickAsk, UserMenu, VIEW_KEYS, WorkspaceMenu } from "./Overlays"
import { SignIn, SignedIn, Unsupported } from "./views/SignIn"
import { Home } from "./views/Home"
import { Briefing } from "./views/Briefing"
import { Ask } from "./views/Ask"
import { Voice } from "./views/Voice"
import { Assignments } from "./views/Assignments"
import { Approvals } from "./views/Approvals"
import { Activity } from "./views/Activity"
import { Inbox } from "./views/Inbox"
import { Settings, useAppVersion } from "./views/Settings"
import { viewKey } from "./lib/view-key"

/** Links inside answers and pages open in the default browser, never inside the app window. */
function useExternalLinks(appBase: string) {
  const { web } = useStore()
  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      const a = (e.target as HTMLElement | null)?.closest?.("a")
      const href = a?.getAttribute("href")
      if (!a || !href || href.startsWith("#")) return
      // Never let a link navigate the app window; `web` opens it only if it is safe.
      e.preventDefault()
      web(href)
    }
    document.addEventListener("click", onClick)
    return () => document.removeEventListener("click", onClick)
  }, [appBase, web])
}

/** Release info from gravitre.app/desktop/latest.json, the file /download reads. */
function useRelease(): { version: string | null; release: DesktopRelease | null } {
  const version = useAppVersion()
  const [release, setRelease] = useState<DesktopRelease | null>(null)
  useEffect(() => {
    let alive = true
    const load = () => void desktopRelease().then((r) => alive && r && setRelease(r))
    load()
    const t = window.setInterval(load, 6 * 3600_000)
    return () => {
      alive = false
      window.clearInterval(t)
    }
  }, [])
  return { version, release }
}

function UpdateBanner({ latest, notes }: { latest: string; notes: string | null }) {
  const { web } = useStore()
  const [dismissed, setDismissed] = useState(false)
  if (dismissed) return null
  return (
    <div className="banner" role="status">
      <Icon name="download" style={{ color: "var(--sig)" }} />
      <span style={{ fontSize: 13, flex: 1 }}>
        <b>Gravitre {latest} is ready.</b> Download it to update. It takes a few seconds and your work stays put.
      </span>
      {notes ? (
        <button className="btn btn-q btn-sm" onClick={() => web(notes)}>
          What's new ↗
        </button>
      ) : null}
      <button className="btn btn-k btn-sm" onClick={() => web("/download")}>
        Download update
      </button>
      <button className="ib" aria-label="Dismiss" onClick={() => setDismissed(true)}>
        <Icon name="x" />
      </button>
    </div>
  )
}

function ToastView({ t, i }: { t: Toast; i: number }) {
  const [, tick] = useState(0)
  useEffect(() => {
    if (!t.undo) return
    const id = window.setInterval(() => tick((n) => n + 1), 250)
    return () => window.clearInterval(id)
  }, [t.undo])
  const left = t.undo ? Math.max(0, Math.ceil((t.undo.until - Date.now()) / 1000)) : 0
  return (
    <div className="toast fade" role="status" style={{ bottom: 76 + i * 50 }}>
      <Icon name={t.tone === "error" ? "alert" : "check"} style={{ color: t.tone === "error" ? "#ec9a9a" : "#19c37d" }} />
      <span>{t.text}</span>
      {t.undo ? (
        <button className="tbtn" onClick={t.undo.cancel}>
          Undo · {left}s
        </button>
      ) : (
        <span style={{ width: 8 }} />
      )}
    </div>
  )
}

function Shell({ welcome, onWelcomeDone }: { welcome: boolean; onWelcomeDone: () => void }) {
  const store = useStore()
  const { nav, go, overlay, setOverlay, setPrefs, session, toasts } = store
  useExternalLinks(session.appBase)
  const { version, release } = useRelease()

  // Shortcuts and tray items from the operating system arrive as Tauri events.
  useEffect(() => {
    const off: (() => void)[] = []
    let alive = true
    void import("@tauri-apps/api/event")
      .then(async ({ listen }) => {
        const add = async (name: string, fn: (payload: unknown) => void) => {
          const un = await listen(name, (e) => fn(e.payload))
          if (alive) off.push(un)
          else un()
        }
        await add("quick-ask", () => setOverlay("quick"))
        await add("push-to-talk", () => {
          if (store.nav.view === "voice") window.dispatchEvent(new Event("gravitre:ptt"))
          else go({ view: "voice", listen: true })
        })
        await add("open-view", (payload) => {
          const v = String(payload) as View
          if (["home", "ask", "voice", "assign", "appr", "act", "settings"].includes(v)) go(v)
        })
        await add("pause-notifications", () => {
          setPrefs({ pausedUntil: Date.now() + 3600_000 })
          store.toast("Notifications paused for 1 hour. Failures still show.")
        })
      })
      .catch(() => {})
    return () => {
      alive = false
      off.forEach((f) => f())
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [store.nav.view])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey
      if (e.key === "Escape" && overlay) {
        setOverlay(null)
        return
      }
      if (!mod) return
      const k = e.key.toLowerCase()
      if (k === "k") (e.preventDefault(), setOverlay(overlay === "cmd" ? null : "cmd"))
      else if (k === ",") (e.preventDefault(), go("settings"))
      else if (k === "n") (e.preventDefault(), go({ view: "ask", select: null }))
      else if (e.shiftKey && e.code === "Space") (e.preventDefault(), setOverlay("quick"))
      else {
        const hit = VIEW_KEYS.find(([, , , n]) => n === e.key)
        if (hit) (e.preventDefault(), go(hit[0]))
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [go, overlay, setOverlay])

  const update = updatePlan(version, release, session.appBase)
  if (update.kind === "required" && release) {
    return <Unsupported release={release} />
  }
  if (welcome) return <SignedIn onDone={onWelcomeDone} />

  const view = nav.view
  return (
    <div className="shell">
      <div className="body">
        {/* Chat has one sidebar of its own, with its conversations in it. */}
        {nav.view === "ask" ? null : <Rail />}
        <main className="main">
          {update.kind === "available" ? <UpdateBanner latest={update.version} notes={update.notesUrl} /> : null}
          <div className="view" key={viewKey(view, session)}>
            {view === "home" ? <Home /> : null}
            {view === "brief" ? <Briefing /> : null}
            {view === "ask" ? <Ask /> : null}
            {view === "voice" ? <Voice /> : null}
            {view === "assign" ? <Assignments /> : null}
            {view === "appr" ? <Approvals /> : null}
            {view === "act" ? <Activity /> : null}
            {view === "inbox" ? <Inbox /> : null}
            {view === "settings" ? <Settings release={release} /> : null}
          </div>
        </main>
      </div>
      {toasts.map((t, i) => (
        <ToastView key={t.id} t={t} i={i} />
      ))}
      <LinkPromptCard />
      <Notices />
      {overlay === "ws" ? <WorkspaceMenu /> : null}
      {overlay === "user" ? <UserMenu /> : null}
      {overlay === "cmd" ? <CommandBar /> : null}
      {overlay === "quick" ? <QuickAsk /> : null}
    </div>
  )
}

function useSystemDark(): boolean {
  const [dark, setDark] = useState(() => window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false)
  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)")
    if (!mq) return
    const on = (e: MediaQueryListEvent) => setDark(e.matches)
    mq.addEventListener("change", on)
    return () => mq.removeEventListener("change", on)
  }, [])
  return dark
}

function Themed({ children }: { children: React.ReactNode }) {
  const { dark } = useStore()
  return <div className={`g ${dark ? "dark" : ""}`}>{children}</div>
}

function isAuthLink(url: string, scheme: string): boolean {
  try {
    const u = new URL(url)
    return u.protocol === `${scheme}:` && (u.hostname || u.pathname.replace(/^\/*/, "").split("/")[0]) === "auth"
  } catch {
    return false
  }
}

export default function App() {
  const [session, setSession] = useState<DesktopSession | null>(null)
  // Tokens come from the OS credential store, which answers asynchronously.
  const [restoring, setRestoring] = useState(true)
  // A sign-in link handled while restoring wins over whatever was stored before it.
  const linked = useRef(false)
  useEffect(() => {
    let alive = true
    void restoreSession()
      .then((stored) => {
        if (alive && !linked.current) setSession(stored)
      })
      .catch(() => {})
      .finally(() => alive && setRestoring(false))
    return () => {
      alive = false
    }
  }, [])
  const [notice, setNotice] = useState<string | null>(null)
  const [welcome, setWelcome] = useState(false)
  const systemDark = useSystemDark()

  const onSession = useCallback((next: DesktopSession | null) => {
    setSession((prev) => {
      if (!next && prev) setNotice("You're signed out of this computer.")
      return next
    })
  }, [])

  // gravitre://auth links come from /desktop/connect and carry only Core's single-use handoff id;
  // only the sign-in started here is redeemed, with the verifier this app kept in memory.
  useEffect(() => {
    const finish = async (url: string) => {
      if ("error" in BUILD_PROFILE) return
      const link = parseHandoffLink(url, BUILD_PROFILE)
      if (!link) {
        if (isAuthLink(url, BUILD_PROFILE.scheme)) setNotice("That sign-in link wasn't complete or came from an older Gravitre page. Start again from here.")
        return
      }
      const expected = loadPendingSignIn()
      if (!expected || expected.expired || link.code !== expected.code) {
        setNotice("That sign-in link doesn't match this computer's code. Start again from here.")
        return
      }
      // Claimed before anything is awaited, so a second copy of the link finds no sign-in to finish.
      clearPendingSignIn()
      const verifier = takeVerifier(link.code)
      if (!verifier) {
        setNotice(HANDOFF_LOST)
        return
      }
      const result = await redeemHandoff(link, verifier, "desktop", BUILD_PROFILE)
      if (result.kind !== "ok") {
        setNotice(redemptionMessage(result))
        return
      }
      linked.current = true
      saveSession(result.session)
      setNotice(null)
      setWelcome(true)
      setSession(result.session)
    }
    const handle = (urls: string[]) => {
      for (const url of urls) void finish(url)
    }
    let off: (() => void) | null = null
    let alive = true
    void import("@tauri-apps/plugin-deep-link")
      .then(async ({ onOpenUrl, getCurrent }) => {
        const started = await getCurrent().catch(() => null)
        if (started?.length) handle(started)
        const un = await onOpenUrl(handle)
        if (alive) off = un
        else un()
      })
      .catch(() => {})
    return () => {
      alive = false
      off?.()
    }
  }, [])

  if (restoring && !session) {
    return <div className={`g ${systemDark ? "dark" : ""}`} aria-busy="true" />
  }
  if (!session) {
    return (
      <div className={`g ${systemDark ? "dark" : ""}`}>
        <SignIn notice={notice} />
      </div>
    )
  }
  return (
    <StoreProvider session={session} onSession={onSession}>
      <Themed>
        <Shell welcome={welcome} onWelcomeDone={() => setWelcome(false)} />
      </Themed>
    </StoreProvider>
  )
}
