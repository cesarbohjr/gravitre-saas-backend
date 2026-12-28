import { useEffect, useRef, useState } from "react"
import { clearPendingSignIn, formatCode, loadPendingSignIn, newSignInCode, savePendingSignIn, type PendingSignIn } from "@companion/session"
import { connectPath } from "../lib/sign-in"
import { challengeFor, newVerifier, type VerifierVault } from "../lib/handoff"
import { Icon, Mark, type IconName } from "../ui/icons"

/** How long a sign-in waits for the browser: the same 5 minutes the pending sign-in keeps. */
const WAIT_MS = 5 * 60_000
const FEATURES: { icon: IconName; title: string; body: string }[] = [
  { icon: "shield", title: "Approve with the full picture", body: "What will happen, and why it's waiting." },
  { icon: "list", title: "Follow assignments", body: "Step by step, from any device." },
  { icon: "wave", title: "Ask or talk", body: "Type, or tap to talk." },
]

/** Minutes and seconds left, as m:ss. */
export function timeLeft(startedAt: number, now = Date.now()): string {
  const s = Math.max(0, Math.ceil((startedAt + WAIT_MS - now) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`
}

export function SignIn(props: { appBase: string; notice: string | null; openWeb: (url: string) => Promise<boolean>; vault: VerifierVault }) {
  const [pending, setPending] = useState<PendingSignIn | null>(() => loadPendingSignIn())
  const [openFailed, setOpenFailed] = useState(false)
  const [connectUrl, setConnectUrl] = useState<string | null>(null)
  const status = useRef<HTMLParagraphElement>(null)
  const [, tick] = useState(0)
  const waiting = !!pending && !pending.expired
  useEffect(() => {
    if (!waiting) return
    const t = setInterval(() => {
      // Past the 5 minutes the stored sign-in reads as expired, and the screen says so.
      const now = loadPendingSignIn()
      if (now?.expired) setPending(now)
      tick((n) => n + 1)
    }, 1000)
    return () => clearInterval(t)
  }, [waiting])

  useEffect(() => {
    if (!props.notice) return
    // A link was answered (refused, expired or failed): show whether a sign-in is still waiting.
    setPending(loadPendingSignIn())
    status.current?.focus()
  }, [props.notice])

  const start = async () => {
    const code = newSignInCode()
    // The verifier stays on this phone; only its challenge goes out through the browser.
    const verifier = newVerifier()
    await props.vault.put(verifier)
    const url = `${props.appBase}${connectPath(code, await challengeFor(verifier))}`
    savePendingSignIn(code)
    setPending(loadPendingSignIn())
    setConnectUrl(url)
    setOpenFailed(!(await props.openWeb(url)))
  }

  const notice = props.notice ? (
    <p ref={status} tabIndex={-1} role="status" className="note">{props.notice}</p>
  ) : null

  if (pending && !pending.expired) {
    const code = formatCode(pending.code).replace(" ", "·")
    return (
      <main className="screen signin code-page">
        <h1 className="sr-only">Sign in to Gravitre</h1>
        <h2 className="code-t">Check the code</h2>
        <p className="code-sub">Your browser shows a code too. If it matches, approve this phone there.</p>
        {notice}
        <div className="code-card">
          <p className="code" aria-label={`Sign-in code ${pending.code.split("").join(" ")}`}>{code}</p>
          <p className="code-exp">Expires in {timeLeft(pending.startedAt)}</p>
        </div>
        {openFailed && connectUrl ? <p role="status" className="note">Your browser didn't open. Go to {connectUrl} on this phone.</p> : null}
        <ol className="code-steps">
          <li className={openFailed ? "" : "done"}>
            <span className="dot" aria-hidden="true">{openFailed ? "1" : <Icon name="check" size={16} />}</span>
            {openFailed ? "Open gravitre.app in your browser" : "gravitre.app opened in your browser"}
          </li>
          <li><span className="dot" aria-hidden="true">2</span>Match the code and tap Approve</li>
          <li><span className="dot" aria-hidden="true">3</span>Come back here. We finish on our own.</li>
        </ol>
        <p className="code-wait"><span className="spin" aria-hidden="true" />Waiting for your browser…</p>
        <div className="code-bar">
          <button className="btn secondary" onClick={() => { clearPendingSignIn(); void props.vault.clear(); setPending(null) }}>Cancel</button>
        </div>
      </main>
    )
  }

  return (
    <main className="screen signin">
      <span className="app-tile sm" aria-hidden="true"><Mark size={40} /></span>
      <h1 className="sr-only">Sign in to Gravitre</h1>
      <p className="hero-t">Your agents,<br />in your pocket</p>
      <p className="hero-s">Approve what they propose, follow their work and ask anything, wherever you are.</p>
      {notice}
      {pending?.expired ? <p role="status" className="note">That sign-in timed out after 5 minutes.</p> : null}
      <ul className="feats">
        {FEATURES.map((f) => (
          <li key={f.title}>
            <Icon name={f.icon} size={26} />
            <span><span className="feat-t">{f.title}</span><span className="feat-b">{f.body}</span></span>
          </li>
        ))}
      </ul>
      <div className="signin-bar">
        <button className="btn primary ink" onClick={() => void start()}>Continue with your browser</button>
        <p className="signin-foot">Opens gravitre.app in your browser. Your password never touches this app.</p>
      </div>
    </main>
  )
}
