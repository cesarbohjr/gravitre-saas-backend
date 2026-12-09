import { useEffect, useMemo, useState, useSyncExternalStore } from "react"
import { createApi } from "@companion/api"
import { scopeKey, jobScopeKey, clearAllUnconfirmed } from "@companion/recovery"
import { Approvals } from "./screens/Approvals"
import { Assignments } from "./screens/Assignments"
import { SignIn } from "./screens/SignIn"
import { acceptAuthLink } from "./lib/sign-in"
import { NOT_REMEMBERED, type SessionKeeper } from "./lib/session-keeper"

const APP_BASE = "https://gravitre.app"

export function App(props: {
  keeper: SessionKeeper
  openWeb: (url: string) => Promise<boolean>
  listenForLinks: (handle: (url: string) => void) => () => void
}) {
  const { keeper } = props
  const session = useSyncExternalStore(keeper.subscribe, keeper.get)
  const [ready, setReady] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [tab, setTab] = useState<"approvals" | "assignments">("approvals")
  const api = useMemo(() => createApi(keeper), [keeper])

  useEffect(() => { void keeper.restore().finally(() => setReady(true)) }, [keeper])

  const { listenForLinks } = props
  useEffect(() => listenForLinks((url) => {
    const outcome = acceptAuthLink(url)
    if (outcome.kind !== "signed_in") {
      setNotice(outcome.message)
      return
    }
    void keeper.save(outcome.session).then((p) => setNotice(p === "secure" ? null : NOT_REMEMBERED))
  }), [keeper, listenForLinks])

  if (!ready) return <main className="screen"><p>Opening Gravitre…</p></main>
  if (!session) return <SignIn appBase={APP_BASE} notice={notice} openWeb={props.openWeb} />

  const pinned = session
  const scope = scopeKey(pinned.orgId, pinned.environment)
  const jobScope = jobScopeKey(pinned.orgId, pinned.environment)
  // Every read and write is pinned to the workspace this screen was opened for.
  const stillCurrent = () => keeper.get()?.orgId === pinned.orgId && keeper.get()?.environment === pinned.environment
  const openWeb = (path: string) => void props.openWeb(`${pinned.appBase}${path}`)
  return (
    <>
      {notice ? <p role="status" className="note banner">{notice}</p> : null}
      {tab === "approvals" ? (
        <Approvals key={scope} api={api} scope={scope} environment={pinned.environment} openWeb={openWeb} stillCurrent={stillCurrent} />
      ) : (
        <Assignments key={jobScope} api={api} jobScope={jobScope} openWeb={openWeb} stillCurrent={stillCurrent} />
      )}
      <nav className="tabs" aria-label="Sections">
        <button className={tab === "approvals" ? "on" : ""} aria-current={tab === "approvals" ? "page" : undefined} onClick={() => setTab("approvals")}>Approvals</button>
        <button className={tab === "assignments" ? "on" : ""} aria-current={tab === "assignments" ? "page" : undefined} onClick={() => setTab("assignments")}>Assignments</button>
      </nav>
      <footer className="bar">
        <button className="btn secondary" onClick={() => { clearAllUnconfirmed(); void keeper.clear() }}>Sign out</button>
      </footer>
    </>
  )
}
