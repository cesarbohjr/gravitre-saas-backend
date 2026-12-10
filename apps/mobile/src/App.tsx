import { useEffect, useMemo, useState, useSyncExternalStore } from "react"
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

export function App(props: {
  keeper: SessionKeeper
  openWeb: (url: string) => Promise<boolean>
  listenForLinks: (handle: (url: string) => void) => () => void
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
  const [tab, setTab] = useState<"approvals" | "assignments" | "activity" | "ask">("approvals")
  const [me, setMe] = useState<Me | null>(null)
  const [talk, setTalk] = useState(false)
  // The Ask conversation Talk continues, when opened from one, and the workspace it belongs to.
  // Choosing Type or Talk starts over, and it is never carried into another workspace.
  const [talkFrom, setTalkFrom] = useState<{ id: string; title: string; scope: string } | null>(null)
  const api = useMemo(() => createApi(keeper), [keeper])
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
    void completeSignIn(url, vault, profile).then((outcome) => {
      if (outcome.kind !== "signed_in") {
        setNotice(outcome.message)
        return
      }
      void keeper.save(outcome.session).then((p) => setNotice(p === "secure" ? null : NOT_REMEMBERED))
    })
  }), [keeper, listenForLinks, profile, vault])

  // Core's account answer decides which workspaces can be offered. It is read again after every
  // sign-in and workspace switch; a different account always passes through sign-out (null) first.
  const userKey = session ? `${session.apiBase}|${session.orgId}` : null
  useEffect(() => {
    setMe(null)
    if (!userKey) return
    let live = true
    void api.me().then((m) => { if (live) setMe(m) }).catch(() => {})
    return () => { live = false }
  }, [api, userKey])

  if (!ready) return <main className="screen"><p>Opening Gravitre…</p></main>
  // When Core ends the session the person is told why, instead of silently landing on sign-in.
  if (!session) return <SignIn appBase={profile.appBase} notice={notice ?? (keeper.ended() ? SESSION_ENDED : null)} openWeb={props.openWeb} vault={vault} />

  const pinned = session
  const scope = scopeKey(pinned.orgId, pinned.environment)
  // A switch drops it for good, so coming back to the first workspace doesn't pick it up again.
  if (talkFrom && talkFrom.scope !== scope) setTalkFrom(null)
  const talkConv = talkFrom && talkFrom.scope === scope ? { id: talkFrom.id, title: talkFrom.title } : null
  const jobScope = jobScopeKey(pinned.orgId, pinned.environment)
  const openWeb = (path: string) => void props.openWeb(`${pinned.appBase}${path}`)
  return (
    <>
      <header className="top">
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
      {tab === "approvals" ? (
        <Approvals key={scope} api={api} scope={scope} environment={pinned.environment} openWeb={openWeb} stillCurrent={stillCurrent} />
      ) : tab === "assignments" ? (
        <Assignments key={jobScope} api={api} jobScope={jobScope} openWeb={openWeb} stillCurrent={stillCurrent} />
      ) : tab === "ask" ? (
        <>
          <div className="mode" role="group" aria-label="Ask by">
            <button className={talk ? "" : "on"} aria-pressed={!talk} onClick={() => (setTalk(false), setTalkFrom(null))}>Type</button>
            <button className={talk ? "on" : ""} aria-pressed={talk} onClick={() => (setTalk(true), setTalkFrom(null))}>Talk</button>
          </div>
          {talk ? (
            <Voice
              key={`${scope}:${talkConv?.id ?? "new"}`}
              api={api}
              stillCurrent={stillCurrent}
              openApprovals={() => setTab("approvals")}
              continuing={talkConv ?? undefined}
            />
          ) : (
            <Ask
              key={scope}
              api={api}
              stillCurrent={stillCurrent}
              openApprovals={() => setTab("approvals")}
              onTalk={(c) => (setTalkFrom({ ...c, scope }), setTalk(true))}
            />
          )}
        </>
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
        <button className={tab === "approvals" ? "on" : ""} aria-current={tab === "approvals" ? "page" : undefined} onClick={() => setTab("approvals")}>Approvals</button>
        <button className={tab === "assignments" ? "on" : ""} aria-current={tab === "assignments" ? "page" : undefined} onClick={() => setTab("assignments")}>Assignments</button>
        <button className={tab === "activity" ? "on" : ""} aria-current={tab === "activity" ? "page" : undefined} onClick={() => setTab("activity")}>Activity</button>
        <button className={tab === "ask" ? "on" : ""} aria-current={tab === "ask" ? "page" : undefined} onClick={() => setTab("ask")}>Ask</button>
      </nav>
      <footer className="bar">
        <button className="btn secondary" onClick={() => {
          // The session this phone held at the moment of sign-out: Core is asked to revoke it once
          // the phone has already forgotten it. Signing out never waits for Core.
          const ending = keeper.get()
          clearAllUnconfirmed(); clearPendingSignIn(); void vault.clear(); setNotice(null)
          void keeper.clear().then(() => { if (ending) void revokeOnCore(ending) })
        }}>Sign out</button>
      </footer>
    </>
  )
}
