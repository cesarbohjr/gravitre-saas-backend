import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react"
import { createApi, type Me } from "@companion/api"
import { scopeKey, jobScopeKey, clearAllUnconfirmed } from "@companion/recovery"
import { clearPendingSignIn, revokeOnCore } from "@companion/session"
import { Approvals } from "./screens/Approvals"
import { Assignments } from "./screens/Assignments"
import { Activity } from "./screens/Activity"
import { Ask } from "./screens/Ask"
import { Voice } from "./screens/Voice"
import { WorkspacePicker } from "./screens/WorkspacePicker"
import { switchWorkspace, workspaceChoices } from "./lib/workspaces"
import { SignIn } from "./screens/SignIn"
import { completeSignIn } from "./lib/sign-in"
import { createVerifierVault, type VerifierVault } from "./lib/handoff"
import { memorySecureStore } from "./lib/secure-store"
import { NOT_REMEMBERED, SESSION_ENDED, type SessionKeeper } from "./lib/session-keeper"
import { PRODUCTION_PROFILE, type PhoneProfile } from "./lib/profile"
import { Icon, Mark, type IconName } from "./ui/icons"
import { AccountSheet, type AccountPage } from "./ui/AccountSheet"
import { Agents } from "./screens/Agents"
import { Settings } from "./screens/Settings"
import { Briefing } from "./screens/Briefing"
import { Today } from "./screens/Today"
import { Inbox } from "./screens/Inbox"
import { onResume } from "./lib/lifecycle"
import pkg from "../package.json"
import { confirmWithLock, NO_DEVICE_LOCK, readLockPreference, writeLockPreference, type ConfirmApprove, type DeviceLock, type LockStatus } from "./lib/approval-lock"
import { readTheme, saveTheme, type ThemeChoice } from "./lib/theme"
import { currentPlatform } from "./lib/platform"
import { safeLink } from "@companion/links"
import { initials } from "@companion/model"
import { decidePhoneOpenLink, parsePhoneOpenLink, type PhoneOpenLink, type PhoneTarget } from "./lib/open-link"

type HeldLink = PhoneOpenLink & { owner: string | null }

type Tab = "approvals" | "assignments" | "activity" | "ask"
/** Today is a page over the tabs, and shows as one of them. The briefing sits under it. */
const TABS: { id: Tab; label: string; icon: IconName }[] = [
  { id: "approvals", label: "Approvals", icon: "shield" },
  { id: "assignments", label: "Assignments", icon: "list" },
  { id: "activity", label: "Activity", icon: "pulse" },
  { id: "ask", label: "Ask", icon: "bubble" },
]

export function App(props: {
  keeper: SessionKeeper
  openWeb: (url: string) => Promise<boolean>
  listenForLinks: (handle: (url: string) => void) => () => void
  /** The phone's Face ID / screen lock. Without one, approvals that need it are refused. */
  deviceLock?: DeviceLock
  /** This build's profile: which Gravitre it signs in to. Production unless this is the QA app. */
  profile?: PhoneProfile
  /** Where the sign-in verifier waits while the browser is open. Memory for this launch if not given. */
  vault?: VerifierVault
}) {
  const { keeper } = props
  const profile = props.profile ?? PRODUCTION_PROFILE
  const session = useSyncExternalStore(keeper.subscribe, keeper.get)
  const [ready, setReady] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>("approvals")
  // How many approvals wait in this workspace, for the tab's badge. Reported by the Approvals screen.
  const [waiting, setWaiting] = useState<{ scope: string; count: number } | null>(null)
  const [me, setMe] = useState<Me | null>(null)
  const [talk, setTalk] = useState(false)
  // The Ask conversation Talk continues, when opened from one, and the workspace it belongs to.
  // Choosing Type or Talk starts over, and it is never carried into another workspace.
  const [talkFrom, setTalkFrom] = useState<{ id: string; title: string; scope: string } | null>(null)
  // The conversation Ask opens on when coming back from Talk, and the workspace it belongs to.
  const [account, setAccount] = useState(false)
  // How many agents this workspace has, read when the account sheet opens; dropped on a switch.
  const [agentCount, setAgentCount] = useState<{ scope: string; count: number } | null>(null)
  // Agents or Settings, opened from the account sheet over the current tab, for this workspace only.
  const [page, setPage] = useState<{ id: AccountPage; scope: string } | null>(null)
  const [askAt, setAskAt] = useState<{ id: string | null; title: string; scope: string; ask?: string } | null>(null)
  const api = useMemo(() => createApi(keeper), [keeper])
  const lock = props.deviceLock ?? NO_DEVICE_LOCK
  // Face ID / screen lock before approvals: on unless turned off on this phone.
  const [lockOn, setLockOn] = useState(readLockPreference)
  const [lockStatus, setLockStatus] = useState<LockStatus | null>(null)
  const [theme, setTheme] = useState<ThemeChoice>(readTheme)
  // Links into an approval or assignment (lib/open-link.ts): waiting ones, the item to open, and the
  // question asked before a link may move the phone to another workspace. Each is tied to a scope.
  // A link that waits after Core ended the session (not a sign-out) remembers whose session that was:
  // it opens only for that same person signing back in, never for another account on this phone.
  const [links, setLinks] = useState<HeldLink[]>([])
  const lastAccount = useRef<string | null>(null)
  const [openTarget, setOpenTarget] = useState<(PhoneTarget & { scope: string }) | null>(null)
  const [linkPrompt, setLinkPrompt] = useState<{ orgId: string; name: string; target: PhoneTarget; scope: string } | null>(null)
  useEffect(() => {
    let live = true
    void lock.status().then((s) => { if (live) setLockStatus(s) }).catch(() => {})
    return () => { live = false }
  }, [lock])
  const confirmApprove = useCallback<ConfirmApprove>(
    (risk, title) => confirmWithLock({ lock, on: lockOn, risk, title, android: currentPlatform() === "android" }),
    [lock, lockOn],
  )
  /** Turning the lock off needs the lock itself, so whoever holds the unlocked phone can't skip it. */
  const changeLock = useCallback(async (on: boolean): Promise<string | null> => {
    if (!on && lockStatus?.available) {
      const r = await lock.verify("Turn off the unlock check for approvals")
      if (r !== "verified") return r === "cancelled" ? "Still on: the unlock was cancelled." : "Still on: the phone couldn't confirm it was you."
    }
    writeLockPreference(on)
    setLockOn(on)
    return null
  }, [lock, lockStatus])
  const fallbackVault = useMemo(() => createVerifierVault(memorySecureStore()), [])
  const vault = props.vault ?? fallbackVault
  // Every read and write is pinned to the workspace a screen was opened for. One function per
  // workspace, so a screen re-reads when the workspace changes, not on every render of the app.
  const pinOrg = session?.orgId ?? null
  const pinEnv = session?.environment ?? null
  const stillCurrent = useMemo(
    () => () => keeper.get()?.orgId === pinOrg && keeper.get()?.environment === pinEnv,
    [keeper, pinOrg, pinEnv],
  )

  useEffect(() => { void keeper.restore().finally(() => setReady(true)) }, [keeper])

  const { listenForLinks } = props
  useEffect(() => listenForLinks((url) => {
    const open = parsePhoneOpenLink(url, profile)
    if (open) {
      const owner = !keeper.get() && keeper.ended() ? lastAccount.current : null
      setLinks((q) => [...q, { ...open, owner }])
      return
    }
    void completeSignIn(url, vault, profile).then((outcome) => {
      if (outcome.kind !== "signed_in") {
        setNotice(outcome.message)
        return
      }
      void keeper.save(outcome.session).then((p) => setNotice(p === "secure" ? null : NOT_REMEMBERED))
    })
  }), [keeper, listenForLinks, profile, vault])

  const showTarget = useCallback((target: PhoneTarget, scope: string) => {
    setPage(null); setAskAt(null); setTalk(false); setAccount(false)
    setTab(target.tab)
    setOpenTarget({ ...target, scope })
  }, [])

  // A link waits until the phone is signed in and, for another workspace, until Core has said which
  // workspaces this person is in. It then opens, asks first, or is refused; it never acts by itself.
  const linkOrg = session?.orgId ?? null
  const linkEnv = session?.environment ?? null
  useEffect(() => {
    if (!links.length || !linkOrg || !linkEnv) return
    const here = scopeKey(linkOrg, linkEnv)
    const waiting: HeldLink[] = []
    for (const open of links) {
      if (open.owner) {
        if (!me) { waiting.push(open); continue }
        if (me.userId !== open.owner) continue // held for another account's session: dropped, nothing opens
      }
      const d = decidePhoneOpenLink(open, linkOrg, me ? workspaceChoices(me) : null)
      if (d.kind === "wait") waiting.push(open)
      else if (d.kind === "go") showTarget(d.target, here)
      else if (d.kind === "confirm-switch") setLinkPrompt({ orgId: d.orgId, name: d.name, target: d.target, scope: here })
      else setNotice(d.reason)
    }
    if (waiting.length !== links.length) setLinks(waiting)
  }, [links, linkOrg, linkEnv, me, showTarget])
  // The question takes focus so it's heard and answered before anything else.
  useEffect(() => {
    if (linkPrompt) (document.querySelector(".link-prompt button") as HTMLButtonElement | null)?.focus()
  }, [linkPrompt])

  // Core's account answer decides which workspaces can be offered. It is read again after every
  // sign-in and workspace switch; a different account always passes through sign-out (null) first.
  const userKey = session ? `${session.apiBase}|${session.orgId}` : null
  useEffect(() => {
    setMe(null)
    if (!userKey) return
    let live = true
    void api.me().then((m) => { if (live) { setMe(m); lastAccount.current = m.userId || null } }).catch(() => {})
    return () => { live = false }
  }, [api, userKey])
  // Links still waiting when Core ends the session belong to that session's account too.
  useEffect(() => {
    if (!session && keeper.ended()) setLinks((q) => (q.some((l) => !l.owner) ? q.map((l) => (l.owner ? l : { ...l, owner: lastAccount.current })) : q))
  }, [session, keeper])

  // Unread notifications in this workspace: read on opening it, on coming back to the app and with the account sheet.
  const [unread, setUnread] = useState<{ scope: string; count: number } | null>(null)
  const loadUnread = useCallback(() => {
    if (!pinOrg || !pinEnv) return setUnread(null)
    void api.notifications(1).then((n) => { if (stillCurrent()) setUnread({ scope: scopeKey(pinOrg, pinEnv), count: n.unread }) }).catch(() => {})
  }, [api, pinOrg, pinEnv, stillCurrent])
  useEffect(() => { loadUnread() }, [loadUnread, account])
  useEffect(() => onResume(loadUnread), [loadUnread])

  const sheetScope = session ? scopeKey(session.orgId, session.environment) : null
  useEffect(() => {
    if (!account || !sheetScope) return
    let live = true
    void api.agents().then((a) => { if (live && stillCurrent()) setAgentCount({ scope: sheetScope, count: a.length }) }).catch(() => {})
    return () => { live = false }
  }, [account, api, sheetScope, stillCurrent])

  if (!ready) {
    return (
      <main className="opening">
        <span className="app-tile" aria-hidden="true"><Mark size={52} /></span>
        <p className="sr-only" role="status">Opening Gravitre…</p>
      </main>
    )
  }
  // When Core ends the session the person is told why, instead of silently landing on sign-in.
  if (!session) return <SignIn appBase={profile.appBase} notice={notice ?? (keeper.ended() ? SESSION_ENDED : null)} openWeb={props.openWeb} vault={vault} />

  const pinned = session
  const scope = scopeKey(pinned.orgId, pinned.environment)
  // A switch drops it for good, so coming back to the first workspace doesn't pick it up again.
  if (talkFrom && talkFrom.scope !== scope) setTalkFrom(null)
  const talkConv = talkFrom && talkFrom.scope === scope ? { id: talkFrom.id, title: talkFrom.title } : null
  if (askAt && askAt.scope !== scope) setAskAt(null)
  const askOpen = askAt && askAt.scope === scope ? { id: askAt.id, title: askAt.title, ask: askAt.ask } : null
  if (page && page.scope !== scope) setPage(null)
  const shown = page && page.scope === scope ? page.id : null
  const jobScope = jobScopeKey(pinned.orgId, pinned.environment)
  // A link's item or question belongs to the workspace it was decided in, never the next one.
  if (openTarget && openTarget.scope !== scope) setOpenTarget(null)
  if (linkPrompt && linkPrompt.scope !== scope) setLinkPrompt(null)
  const linked = openTarget && openTarget.scope === scope ? openTarget : null
  const prompt = linkPrompt && linkPrompt.scope === scope ? linkPrompt : null
  const switchForLink = (p: NonNullable<typeof prompt>) => {
    setLinkPrompt(null)
    void switchWorkspace(keeper, me, p.orgId).then((r) => {
      if (r.kind === "refused") return setNotice(r.message)
      if (r.kind === "switched") setNotice(`Now in ${r.name}.${r.persistence === "secure" ? "" : ` ${NOT_REMEMBERED}`}`)
      const now = keeper.get()
      if (now?.orgId === p.orgId) showTarget(p.target, scopeKey(now.orgId, now.environment))
    })
  }
  const news = unread?.scope === scope ? unread.count : 0
  const role = workspaceChoices(me).find((o) => o.id === pinned.orgId)?.role
  const boss = role === "owner" || role === "admin"
  /** A page of the website, or a record in the app it came from. Anything else isn't opened. */
  const openPage = (to: string) => {
    const link = safeLink(pinned.appBase, to, { orgId: pinned.orgId, environment: pinned.environment })
    return link ? props.openWeb(link.url) : false
  }
  const openWeb = (path: string) => void props.openWeb(`${pinned.appBase}${path}`)
  return (
    <>
      <header className="top">
        <button className="avatar-btn" aria-haspopup="dialog" onClick={() => setAccount(true)}>
          <span aria-hidden="true">{me ? initials(me.name) : <Icon name="person" size={22} />}</span>
          <span className="sr-only">Account{news ? `, ${news} new` : ""}</span>
          {news ? <i className="avatar-dot" aria-hidden="true" /> : null}
        </button>
        <h1 className="lt">{shown === "briefing" ? "Briefing" : shown === "today" ? "Today" : shown === "inbox" ? "Notifications" : shown ? "Account" : TABS.find((t) => t.id === tab)?.label}</h1>
        <WorkspacePicker
          choices={workspaceChoices(me)}
          current={pinned.orgId}
          environment={pinned.environment}
          onSwitch={(orgId) => void switchWorkspace(keeper, me, orgId).then((r) => {
            if (r.kind === "refused") setNotice(r.message)
            else if (r.kind === "switched") setNotice(`Now in ${r.name}.${r.persistence === "secure" ? "" : ` ${NOT_REMEMBERED}`}`)
          })}
        />
      </header>
      {notice ? <p role="status" className="note banner">{notice}</p> : null}
      {prompt ? (
        <div className="note banner link-prompt" role="alertdialog" aria-labelledby="link-prompt-text">
          <p id="link-prompt-text">This link opens an item in {prompt.name}, not the workspace you're in. Nothing changes unless you switch.</p>
          <button className="btn" onClick={() => switchForLink(prompt)}>Switch to {prompt.name}</button>
          <button className="btn secondary" onClick={() => setLinkPrompt(null)}>Stay here</button>
        </div>
      ) : null}
      {shown === "today" ? (
        <Today key={scope} api={api} name={me?.name ?? null} stillCurrent={stillCurrent} onTab={(t) => (setPage(null), setAskAt(null), setTab(t))} onBriefing={boss ? () => setPage({ id: "briefing", scope }) : undefined} />
      ) : shown === "briefing" ? (
        <Briefing
          key={scope}
          api={api}
          appBase={pinned.appBase}
          stillCurrent={stillCurrent}
          onBack={() => setPage({ id: "today", scope })}
          onTalk={(ask) => (setPage(null), setTalk(false), setTalkFrom(null), setTab("ask"), setAskAt({ id: null, title: "Business briefing", scope, ask }))}
          openPage={(path) => void openPage(path)}
        />
      ) : shown === "inbox" ? (
        <Inbox
          key={scope}
          api={api}
          stillCurrent={stillCurrent}
          onBack={() => setPage(null)}
          onUnread={(count) => setUnread({ scope, count })}
          onOpen={(to) => {
            if (to.kind === "web") return void openPage(to.path)
            if (to.kind === "briefing") return setPage({ id: "briefing", scope })
            showTarget({ tab: to.kind, select: to.select }, scope)
          }}
        />
      ) : shown === "agents" ? (
        <Agents
          key={scope}
          api={api}
          workspace={workspaceChoices(me).find((o) => o.id === pinned.orgId)?.name ?? null}
          stillCurrent={stillCurrent}
          openWeb={openWeb}
          onReview={() => (setPage(null), setAskAt(null), setTab("assignments"))}
          onBack={() => setPage(null)}
        />
      ) : shown === "settings" ? (
        <Settings
          version={pkg.version}
          profile={profile.name}
          persistence={keeper.persistence()}
          lock={{ status: lockStatus, on: lockOn, onChange: changeLock }}
          theme={{ choice: theme, onChange: (t) => { saveTheme(t); setTheme(t) } }}
          openWeb={openWeb}
          onBack={() => setPage(null)}
        />
      ) : tab === "approvals" ? (
        <Approvals key={scope} api={api} scope={scope} environment={pinned.environment} viewerId={me?.userId ?? null} openWeb={openWeb} stillCurrent={stillCurrent} confirmApprove={confirmApprove} onCount={(count) => setWaiting({ scope, count })} openFirst={linked?.tab === "approvals" ? linked.select : null} onOpened={() => setOpenTarget(null)} />
      ) : tab === "assignments" ? (
        <Assignments key={jobScope} api={api} jobScope={jobScope} openWeb={openWeb} stillCurrent={stillCurrent} confirmApprove={confirmApprove} openFirst={linked?.tab === "assignments" ? linked.select : null} onOpened={() => setOpenTarget(null)} />
      ) : tab === "ask" ? (
        talk ? (
          <Voice
            key={`${scope}:${talkConv?.id ?? "new"}`}
            api={api}
            stillCurrent={stillCurrent}
            openApprovals={() => (setTalk(false), setTab("approvals"))}
            continuing={talkConv ?? undefined}
            workspace={workspaceChoices(me).find((o) => o.id === pinned.orgId)?.name ?? null}
            onEnd={() => (setTalk(false), setAskAt(talkConv ? { ...talkConv, scope } : null), setTalkFrom(null))}
            onType={(c) => (setTalk(false), setAskAt({ id: c?.id ?? talkConv?.id ?? null, title: c?.title ?? talkConv?.title ?? "New conversation", scope }), setTalkFrom(null))}
          />
        ) : (
          <Ask
            key={`${scope}:${askOpen ? `${askOpen.id ?? "new"}` : "list"}`}
            api={api}
            stillCurrent={stillCurrent}
            openApprovals={() => setTab("approvals")}
            openPage={(url) => void openPage(url)}
            waiting={waiting?.scope === scope ? waiting.count : null}
            appBase={pinned.appBase}
            openAt={askOpen?.ask ? null : askOpen}
            askFirst={askOpen?.ask ?? null}
            onAsked={() => setAskAt((at) => at && { ...at, ask: undefined })}
            onTalk={(c) => (setTalkFrom(c ? { ...c, scope } : null), setAskAt(null), setTalk(true))}
          />
        )
      ) : (
        <Activity
          key={scope}
          api={api}
          appBase={pinned.appBase}
          orgId={pinned.orgId}
          environment={pinned.environment}
          stillCurrent={stillCurrent}
          openUrl={(url) => void props.openWeb(url)}
        />
      )}
      <nav className="tabs" aria-label="Sections">
        <button className={shown === "today" || shown === "briefing" ? "on" : ""} aria-current={shown === "today" || shown === "briefing" ? "page" : undefined} onClick={() => (setAskAt(null), setPage({ id: "today", scope }))}>
          <span className="ind"><Icon name="today" size={24} /></span>
          Today
        </button>
        {TABS.map((t) => {
          const badge = t.id === "approvals" && waiting?.scope === scope && waiting.count > 0 ? waiting.count : 0
          return (
            <button key={t.id} className={!shown && tab === t.id ? "on" : ""} aria-current={!shown && tab === t.id ? "page" : undefined} onClick={() => (setTab(t.id), setAskAt(null), setPage(null))}>
              <span className="ind">
                <Icon name={t.icon} size={24} />
                {badge ? <span className="badge" aria-hidden="true">{badge > 99 ? "99+" : badge}</span> : null}
              </span>
              {t.label}
              {badge ? <span className="sr-only">, {badge} waiting</span> : null}
            </button>
          )
        })}
      </nav>
      {account ? (
        <AccountSheet
          me={me}
          workspace={workspaceChoices(me).find((o) => o.id === pinned.orgId)?.name ?? null}
          role={workspaceChoices(me).find((o) => o.id === pinned.orgId)?.role ?? null}
          counts={{
            waiting: waiting?.scope === scope ? waiting.count : null,
            agents: agentCount?.scope === scope ? agentCount.count : null,
            unread: news,
          }}
          onClose={() => { setAccount(false); (document.querySelector(".avatar-btn") as HTMLButtonElement | null)?.focus() }}
          onOpen={(id) => { setAccount(false); setAskAt((at) => (at?.id ? at : null)); setPage({ id, scope }) }}
          onDeleteAccount={() => { setAccount(false); openWeb("/delete-account") }}
          onSignOut={() => {
            // The session this phone held at the moment of sign-out: Core is asked to revoke it once
            // the phone has already forgotten it. Signing out never waits for Core.
            const ending = keeper.get()
            setAccount(false)
            clearAllUnconfirmed(); clearPendingSignIn(); void vault.clear(); setNotice(null)
            setLinks([]); setOpenTarget(null); setLinkPrompt(null); lastAccount.current = null
            void keeper.clear().then(() => { if (ending) void revokeOnCore(ending) })
          }}
        />
      ) : null}
    </>
  )
}
