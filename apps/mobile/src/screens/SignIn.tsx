import { useEffect, useRef, useState } from "react"
import { clearPendingSignIn, formatCode, loadPendingSignIn, newSignInCode, savePendingSignIn, type PendingSignIn } from "@companion/session"
import { connectPath } from "../lib/sign-in"
import { challengeFor, newVerifier, type VerifierVault } from "../lib/handoff"

export function SignIn(props: { appBase: string; notice: string | null; openWeb: (url: string) => Promise<boolean>; vault: VerifierVault }) {
  const [pending, setPending] = useState<PendingSignIn | null>(() => loadPendingSignIn())
  const [openFailed, setOpenFailed] = useState(false)
  const [connectUrl, setConnectUrl] = useState<string | null>(null)
  const status = useRef<HTMLParagraphElement>(null)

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

  return (
    <main className="screen">
      <h1>Sign in to Gravitre</h1>
      {props.notice ? (
        <p ref={status} tabIndex={-1} role="status" className="note">{props.notice}</p>
      ) : null}
      {pending && !pending.expired ? (
        <>
          <p>Check that your browser shows this code, then authorize this phone there.</p>
          <p className="code" aria-label={`Sign-in code ${pending.code.split("").join(" ")}`}>{formatCode(pending.code)}</p>
          {openFailed && connectUrl ? <p role="status" className="note">Your browser didn't open. Go to {connectUrl} on this phone.</p> : null}
          <button className="btn secondary" onClick={() => { clearPendingSignIn(); void props.vault.clear(); setPending(null) }}>Cancel</button>
        </>
      ) : (
        <>
          {pending?.expired ? <p role="status" className="note">That sign-in timed out after 5 minutes.</p> : null}
          <p>You'll finish signing in on gravitre.app in your browser.</p>
          <button className="btn primary" onClick={() => void start()}>Sign in with your browser</button>
        </>
      )}
    </main>
  )
}
