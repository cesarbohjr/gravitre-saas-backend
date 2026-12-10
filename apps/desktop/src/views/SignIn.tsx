import { useEffect, useState, type ReactNode } from "react"
import { openWeb, type DesktopRelease } from "../lib/api"
import { clearPendingSignIn, formatCode, loadPendingSignIn, newSignInCode, PENDING_TTL_MS, savePendingSignIn, type PendingSignIn } from "../lib/session"
import { BUILD_PROFILE } from "../lib/profile"
import { connectQuery, dropVerifier, heldChallenge, holdVerifier } from "../lib/handoff"
import { useStore } from "../store"
import { Icon, MarkTile, WorkspaceTile, type IconName } from "../ui"

// This build's own web origin: a QA build signs in on its QA origin, never on gravitre.app.
const APP_BASE = "error" in BUILD_PROFILE ? null : BUILD_PROFILE.appBase
const APP_HOST = APP_BASE ? new URL(APP_BASE).host : "gravitre.app"
// Only the challenge goes to the browser; the verifier stays in this app's memory.
const linkFor = (code: string, challenge: string) => `${APP_BASE}/desktop/connect?${connectQuery(code, challenge)}`

/** A sign-in waiting in storage is only resumable while this app still holds its verifier. */
function resumablePending(): PendingSignIn | null {
  const p = loadPendingSignIn()
  if (p && !p.expired && !heldChallenge(p.code)) {
    clearPendingSignIn()
    return null
  }
  return p
}

function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="shell" style={{ alignItems: "center", justifyContent: "center", background: "var(--cv)" }}>
      <div className="fade" style={{ width: 380, display: "flex", flexDirection: "column", alignItems: "center", gap: 14, textAlign: "center" }}>
        {children}
      </div>
    </div>
  )
}

function Badge({ icon, tone }: { icon: IconName; tone: "ok" | "wait" | "fail" }) {
  const colors = { ok: ["var(--brs)", "var(--brk)"], wait: ["var(--aps)", "var(--apk)"], fail: ["var(--dgs)", "var(--dgk)"] }[tone]
  return (
    <span style={{ width: 40, height: 40, borderRadius: "50%", background: colors[0], color: colors[1], display: "inline-flex", alignItems: "center", justifyContent: "center" }}>
      <Icon name={icon} size={18} />
    </span>
  )
}

const H = ({ children }: { children: ReactNode }) => <h1 style={{ margin: 0, fontSize: 22, fontWeight: 600, lineHeight: 1.2 }}>{children}</h1>
const P = ({ children }: { children: ReactNode }) => <p style={{ margin: 0, fontSize: 14, color: "var(--t2)" }}>{children}</p>

function Actions({ children }: { children: ReactNode }) {
  return <div style={{ display: "flex", flexDirection: "column", gap: 8, width: "100%", marginTop: 18 }}>{children}</div>
}

export function SignIn({ notice }: { notice: string | null }) {
  if ("error" in BUILD_PROFILE) {
    return (
      <Frame>
        <Badge icon="alert" tone="fail" />
        <H>This build can't sign in</H>
        <P>{BUILD_PROFILE.error}</P>
      </Frame>
    )
  }
  return <SignInFlow notice={notice} />
}

function SignInFlow({ notice }: { notice: string | null }) {
  const [pending, setPending] = useState<PendingSignIn | null>(resumablePending)
  const [copied, setCopied] = useState(false)

  // A link was answered (refused, expired or failed): show whether a sign-in is still waiting.
  useEffect(() => {
    if (notice) setPending(resumablePending())
  }, [notice])

  // The browser has five minutes to answer; after that the screen says so.
  useEffect(() => {
    if (!pending || pending.expired) return
    const left = pending.startedAt + PENDING_TTL_MS - Date.now()
    const t = window.setTimeout(() => setPending(loadPendingSignIn()), Math.max(0, left) + 50)
    return () => window.clearTimeout(t)
  }, [pending])

  const begin = async (): Promise<string> => {
    const code = newSignInCode()
    const challenge = await holdVerifier(code)
    savePendingSignIn(code)
    setPending(loadPendingSignIn())
    return linkFor(code, challenge)
  }

  const start = async () => {
    setCopied(false)
    const url = await begin()
    if (APP_BASE) void openWeb(APP_BASE, url)
  }

  const cancel = () => {
    clearPendingSignIn()
    dropVerifier()
    setPending(null)
  }

  if (pending?.expired) {
    return (
      <Frame>
        <Badge icon="clock" tone="wait" />
        <H>Sign-in timed out</H>
        <P>We didn't hear back from your browser within 5 minutes.</P>
        <Actions>
          <button className="btn btn-p btn-lg" onClick={() => void start()}>
            Try again
          </button>
          <button
            className="btn btn-q"
            onClick={() => {
              void begin()
                .then((url) => navigator.clipboard.writeText(url))
                .then(() => setCopied(true))
                .catch(() => setCopied(false))
            }}
          >
            Copy sign-in link
          </button>
        </Actions>
      </Frame>
    )
  }

  if (pending) {
    return (
      <Frame>
        <MarkTile size={40} />
        <H>Finish signing in in your browser</H>
        <P>We opened {APP_HOST}. Check that it shows this code, then confirm there.</P>
        <span className="mono" style={{ fontSize: 26, fontWeight: 600, letterSpacing: ".12em", padding: "8px 14px", borderRadius: 10, border: "1px solid var(--bd)", background: "var(--s1)" }}>
          {formatCode(pending.code)}
        </span>
        {copied ? <span className="sub">Sign-in link copied. Paste it into the browser where you're signed in.</span> : null}
        {notice ? (
          <p role="alert" style={{ margin: 0, fontSize: 13, color: "var(--dgk)" }}>
            {notice}
          </p>
        ) : null}
        <Actions>
          <button
            className="btn btn-p btn-lg"
            onClick={() => {
              const challenge = heldChallenge(pending.code)
              if (APP_BASE && challenge) void openWeb(APP_BASE, linkFor(pending.code, challenge))
            }}
          >
            Open browser again
          </button>
          <button className="btn btn-q" onClick={cancel}>
            Cancel
          </button>
        </Actions>
      </Frame>
    )
  }

  return (
    <Frame>
      <MarkTile size={40} />
      <H>Sign in to Gravitre</H>
      <P>Sign-in happens on {APP_HOST}, so your company's single sign-on works as usual.</P>
      {notice ? (
        <p role="status" style={{ margin: 0, fontSize: 13, color: "var(--t2)" }}>
          {notice}
        </p>
      ) : null}
      <Actions>
        <button className="btn btn-p btn-lg" onClick={() => void start()}>
          Sign in with your browser
        </button>
      </Actions>
    </Frame>
  )
}

/** Shown once, right after the browser hands the session back. */
export function SignedIn({ onDone }: { onDone: () => void }) {
  const { me, session } = useStore()
  const ws = me?.organizations.find((o) => o.id === session.orgId)
  return (
    <Frame>
      <Badge icon="check" tone="ok" />
      <H>You're signed in</H>
      <P>Gravitre will open at login and keep your approvals one click away.</P>
      {me ? (
        <span className="chip" style={{ height: 34, padding: "0 10px 0 6px", borderRadius: 10, fontSize: 13 }}>
          <WorkspaceTile name={ws?.name || "Workspace"} size={22} />
          {[ws?.name, me.email].filter(Boolean).join(" · ")}
        </span>
      ) : null}
      <Actions>
        <button className="btn btn-p btn-lg" autoFocus onClick={onDone}>
          Get started
        </button>
      </Actions>
    </Frame>
  )
}

/** This build is older than the oldest version gravitre.app still supports. */
export function Unsupported({ release }: { release: DesktopRelease }) {
  const { web } = useStore()
  return (
    <Frame>
      <Badge icon="alert" tone="fail" />
      <H>This version is no longer supported</H>
      <P>Update to keep using Gravitre. Your conversations and approvals are safe on the server.</P>
      <Actions>
        <button className="btn btn-p btn-lg" onClick={() => web("/download")}>
          Update now
        </button>
        {release.notes ? (
          <button className="btn btn-q" onClick={() => web(release.notes!)}>
            What's new
          </button>
        ) : null}
      </Actions>
    </Frame>
  )
}
